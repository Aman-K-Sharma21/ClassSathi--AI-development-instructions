from uuid import UUID

import logging
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import Lecture, Subject
from app.services.file_service import AudioStorage, AudioStorageError

_LOGGER = logging.getLogger(__name__)


class SubjectNotFound(Exception):
    pass


class SubjectNameConflict(Exception):
    pass


class SubjectStorageUnavailable(Exception):
    pass


class SubjectPersistenceError(Exception):
    pass


def create_subject(
    db: Session,
    user_id: UUID,
    *,
    name: str,
    description: str | None,
    color: str | None,
) -> Subject:
    subject = Subject(
        user_id=user_id,
        name=name.strip(),
        description=description,
        color=color,
    )
    db.add(subject)
    try:
        db.commit()
        db.refresh(subject)
    except IntegrityError as exc:
        db.rollback()
        if _is_subject_name_conflict(exc):
            raise SubjectNameConflict from None
        raise SubjectPersistenceError from None
    except SQLAlchemyError:
        db.rollback()
        raise SubjectPersistenceError from None
    return subject


def list_subjects(
    db: Session,
    user_id: UUID,
    *,
    limit: int,
    offset: int,
) -> tuple[list[Subject], int]:
    owner_filter = Subject.user_id == user_id
    try:
        total = db.scalar(
            select(func.count()).select_from(Subject).where(owner_filter)
        ) or 0
        subjects = list(
            db.scalars(
                select(Subject)
                .where(owner_filter)
                .order_by(
                    Subject.updated_at.desc(),
                    Subject.created_at.desc(),
                    Subject.id,
                )
                .offset(offset)
                .limit(limit)
            )
        )
    except SQLAlchemyError:
        db.rollback()
        raise SubjectPersistenceError from None
    return subjects, total


def get_subject(db: Session, user_id: UUID, subject_id: UUID) -> Subject:
    try:
        subject = db.scalar(
            select(Subject).where(
                Subject.id == subject_id,
                Subject.user_id == user_id,
            )
        )
    except SQLAlchemyError:
        db.rollback()
        raise SubjectPersistenceError from None
    if subject is None:
        raise SubjectNotFound
    return subject


def update_subject(
    db: Session,
    user_id: UUID,
    subject_id: UUID,
    changes: dict[str, str | None],
) -> Subject:
    if not changes or not set(changes).issubset({"name", "description", "color"}):
        raise ValueError("changes must contain subject fields only")

    try:
        subject = _get_owned_subject_for_update(db, user_id, subject_id)
        for field_name, value in changes.items():
            setattr(subject, field_name, value)
        db.commit()
        db.refresh(subject)
    except SubjectNotFound:
        raise
    except IntegrityError as exc:
        db.rollback()
        if _is_subject_name_conflict(exc):
            raise SubjectNameConflict from None
        raise SubjectPersistenceError from None
    except SQLAlchemyError:
        db.rollback()
        raise SubjectPersistenceError from None
    return subject


def delete_subject(
    db: Session,
    user_id: UUID,
    subject_id: UUID,
    *,
    storage: AudioStorage,
) -> None:
    try:
        subject = _get_owned_subject_for_update(db, user_id, subject_id)
        audio_entries = list(
            db.execute(
                select(Lecture.id, Lecture.audio_object_key).where(
                    Lecture.subject_id == subject_id,
                    Lecture.audio_object_key.is_not(None),
                )
            )
        )
        for lecture_id, audio_key in audio_entries:
            try:
                storage.record_deletion_intent(
                    audio_key,
                    owner_id=user_id,
                    lecture_id=lecture_id,
                    reason="subject_deleted",
                )
            except AudioStorageError:
                db.rollback()
                raise SubjectStorageUnavailable from None


        db.delete(subject)
        db.commit()

        # Finalize physical deletion after the database commit succeeds.
        # If this fails, orphan recovery will retry on the next cleanup run.
        try:
            storage.finalize_deleted_objects()
        except AudioStorageError as exc:
            _LOGGER.warning(
                "finalizing deleted objects failed; orphan recovery will retry: %s",
                exc,
            )
    except SubjectNotFound:
        raise
    except SubjectStorageUnavailable:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise SubjectPersistenceError from None


def _get_owned_subject_for_update(
    db: Session,
    user_id: UUID,
    subject_id: UUID,
) -> Subject:
    subject = db.scalar(
        select(Subject)
        .where(
            Subject.id == subject_id,
            Subject.user_id == user_id,
        )
        .with_for_update()
    )
    if subject is None:
        raise SubjectNotFound
    return subject


def _is_subject_name_conflict(error: IntegrityError) -> bool:
    message = str(error.orig).casefold()
    return (
        "uq_subjects_user_id_name" in message
        or "unique constraint failed: subjects.user_id, subjects.name" in message
    )
