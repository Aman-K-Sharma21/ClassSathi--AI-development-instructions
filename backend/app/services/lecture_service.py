from datetime import datetime, timedelta
import logging
from typing import BinaryIO
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import Lecture, Subject, Transcript
from app.models.types import utc_now
from app.services.file_service import (
    AudioStorage,
    AudioStorageError,
    StoredAudioFile,
)
from app.services.file_service import (
    finalize_deleted_objects,
    stage_object_deletions,
)

_ACTIVE_PROCESSING_STATUSES = {
    "queued",
    "transcribing",
    "generating_notes",
    "indexing",
}
_LOGGER = logging.getLogger(__name__)


class LectureNotFound(Exception):
    pass


class LectureProcessingConflict(Exception):
    pass


class LectureStorageUnavailable(Exception):
    pass


class LecturePersistenceError(Exception):
    pass


class LectureRetryConflict(Exception):
    pass


class LectureTranscriptNotFound(Exception):
    pass


class LectureTranscriptNotReady(Exception):
    pass


_UNCERTAIN_PROCESSING_ERRORS = {
    "provider_timeout",
    "provider_outcome_uncertain",
}


def create_lecture(
    db: Session,
    user_id: UUID,
    subject_id: UUID,
    *,
    title: str,
    description: str | None,
    recorded_at: datetime | None,
) -> Lecture:
    try:
        subject = db.scalar(
            select(Subject)
            .where(Subject.id == subject_id, Subject.user_id == user_id)
            .with_for_update()
        )
        if subject is None:
            raise LectureNotFound

        lecture = Lecture(
            subject_id=subject.id,
            title=title,
            description=description,
            recorded_at=recorded_at,
            processing_status="awaiting_upload",
        )
        db.add(lecture)
        db.commit()
        db.refresh(lecture)
    except LectureNotFound:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None
    return lecture


def list_lectures(
    db: Session,
    user_id: UUID,
    subject_id: UUID,
    *,
    limit: int,
    offset: int,
) -> tuple[list[Lecture], int]:
    owned_subject = select(Subject.id).where(
        Subject.id == subject_id,
        Subject.user_id == user_id,
    )
    try:
        if db.scalar(owned_subject) is None:
            raise LectureNotFound

        owner_scope = (
            Lecture.subject_id == subject_id,
            Subject.user_id == user_id,
        )
        total = db.scalar(
            select(func.count())
            .select_from(Lecture)
            .join(Subject, Lecture.subject_id == Subject.id)
            .where(*owner_scope)
        ) or 0
        lectures = list(
            db.scalars(
                select(Lecture)
                .join(Subject, Lecture.subject_id == Subject.id)
                .where(*owner_scope)
                .order_by(
                    Lecture.created_at.desc(),
                    Lecture.id,
                )
                .offset(offset)
                .limit(limit)
            )
        )
    except LectureNotFound:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None
    return lectures, total


def get_lecture(db: Session, user_id: UUID, lecture_id: UUID) -> Lecture:
    try:
        lecture = _get_owned_lecture(db, user_id, lecture_id)
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None
    if lecture is None:
        raise LectureNotFound
    return lecture


def get_lecture_transcript(
    db: Session,
    user_id: UUID,
    lecture_id: UUID,
) -> Transcript:
    try:
        lecture = db.scalar(
            select(Lecture)
            .join(Subject, Lecture.subject_id == Subject.id)
            .where(
                Lecture.id == lecture_id,
                Subject.user_id == user_id,
            )
        )
        if lecture is None:
            raise LectureTranscriptNotFound
        transcript = db.scalar(
            select(Transcript)
            .where(Transcript.lecture_id == lecture_id)
            .order_by(
                Transcript.processing_version.desc(),
                Transcript.created_at.desc(),
                Transcript.id.desc(),
            )
            .limit(1)
        )
        processing_status = lecture.processing_status
    except LectureTranscriptNotFound:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None
    if transcript is None:
        if processing_status in _ACTIVE_PROCESSING_STATUSES:
            raise LectureTranscriptNotReady
        raise LectureTranscriptNotFound
    return transcript


def update_lecture(
    db: Session,
    user_id: UUID,
    lecture_id: UUID,
    changes: dict[str, str | datetime | None],
) -> Lecture:
    if not changes or not set(changes).issubset(
        {"title", "description", "recorded_at"}
    ):
        raise ValueError("changes must contain lecture metadata fields only")

    try:
        lecture = _get_owned_lecture(db, user_id, lecture_id, for_update=True)
        if lecture is None:
            raise LectureNotFound
        if lecture.processing_status in _ACTIVE_PROCESSING_STATUSES:
            raise LectureProcessingConflict

        for field_name, value in changes.items():
            setattr(lecture, field_name, value)
        db.commit()
        db.refresh(lecture)
    except (LectureNotFound, LectureProcessingConflict):
        raise
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None
    return lecture


def delete_lecture(
    db: Session,
    user_id: UUID,
    lecture_id: UUID,
    *,
    storage: AudioStorage,
) -> None:
    try:
        lecture = _get_owned_lecture(db, user_id, lecture_id, for_update=True)
        if lecture is None:
            raise LectureNotFound

        # Stage deletion intents before the database commit.
        try:
            stage_object_deletions(db, user_id, lecture_id, storage)
        except AudioStorageError:
            db.rollback()
            raise LectureStorageUnavailable from None

        db.delete(lecture)
        db.commit()

        # Finalize physical deletion after the database commit succeeds.
        # If this fails, orphan recovery will retry on the next cleanup run.
        try:
            finalize_deleted_objects(storage)
        except AudioStorageError as exc:
            _LOGGER.warning(
                "finalizing deleted objects failed; orphan recovery will retry: %s",
                exc,
            )
    except (LectureNotFound, LectureStorageUnavailable):
        raise
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None


def upload_lecture_audio(
    db: Session,
    user_id: UUID,
    lecture_id: UUID,
    source: BinaryIO,
    *,
    filename: str,
    content_type: str,
    storage: AudioStorage,
    language: str | None = None,
) -> tuple[Lecture, StoredAudioFile]:
    lecture = get_lecture(db, user_id, lecture_id)
    if lecture.processing_status in _ACTIVE_PROCESSING_STATUSES:
        db.rollback()
        raise LectureProcessingConflict
    db.rollback()

    stored = storage.store_upload(
        source,
        filename=filename,
        content_type=content_type,
        owner_id=user_id,
        lecture_id=lecture_id,
    )
    committed = False
    previous_object_key: str | None = None
    try:
        lecture = _get_owned_lecture(db, user_id, lecture_id, for_update=True)
        if lecture is None:
            raise LectureNotFound
        if lecture.processing_status in _ACTIVE_PROCESSING_STATUSES:
            raise LectureProcessingConflict

        previous_object_key = lecture.audio_object_key
        expected_status = lecture.processing_status
        expected_version = lecture.processing_version
        now = utc_now()
        result = db.execute(
            update(Lecture)
            .where(
                Lecture.id == lecture_id,
                Lecture.subject_id == lecture.subject_id,
                Lecture.subject_id.in_(
                    select(Subject.id).where(Subject.user_id == user_id)
                ),
                Lecture.processing_status == expected_status,
                Lecture.processing_version == expected_version,
            )
            .values(
                audio_object_key=stored.object_key,
                audio_content_type=stored.content_type,
                audio_size_bytes=stored.size_bytes,
                audio_duration_seconds=stored.duration_seconds,
                processing_language=language,
                processing_status="queued",
                processing_stage="queued",
                processing_attempt=0,
                processing_version=expected_version + 1,
                processing_error_code=None,
                processing_updated_at=now,
                updated_at=now,
            )
            .execution_options(synchronize_session="fetch")
        )
        if result.rowcount != 1:
            db.rollback()
            current = _get_owned_lecture(db, user_id, lecture_id)
            if current is None:
                raise LectureNotFound
            raise LectureProcessingConflict
        db.commit()
        committed = True
    except (LectureNotFound, LectureProcessingConflict):
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None
    finally:
        if not committed:
            _delete_or_record_orphan(
                storage,
                stored.object_key,
                owner_id=user_id,
                lecture_id=lecture_id,
                reason="database_update_failed",
            )

    if previous_object_key is not None and previous_object_key != stored.object_key:
        _delete_or_record_orphan(
            storage,
            previous_object_key,
            owner_id=user_id,
            lecture_id=lecture_id,
            reason="replaced_audio_cleanup_failed",
        )
    return lecture, stored


def retry_failed_lecture(
    db: Session,
    user_id: UUID,
    lecture_id: UUID,
    *,
    storage: AudioStorage,
    retry_delay_seconds: int,
    now: datetime | None = None,
) -> Lecture:
    current_time = now or utc_now()
    try:
        lecture = _get_owned_lecture(db, user_id, lecture_id)
        if lecture is None:
            raise LectureNotFound

        object_key = lecture.audio_object_key
        audio_content_type = lecture.audio_content_type
        audio_size_bytes = lecture.audio_size_bytes
        processing_status = lecture.processing_status
        processing_error_code = lecture.processing_error_code
        processing_version = lecture.processing_version
        processing_updated_at = lecture.processing_updated_at
        failed_transcript = db.scalar(
            select(Transcript).where(
                Transcript.lecture_id == lecture_id,
                Transcript.processing_version == processing_version,
            )
        )
        transcript_snapshot = (
            {
                "text": failed_transcript.text,
                "language": failed_transcript.language,
                "segments": [dict(segment) for segment in failed_transcript.segments],
                "provider": failed_transcript.provider,
                "include_definitions": failed_transcript.include_definitions,
            }
            if failed_transcript is not None
            else None
        )
        db.rollback()

        if (
            processing_status != "failed"
            or processing_error_code in _UNCERTAIN_PROCESSING_ERRORS
            or object_key is None
            or audio_content_type is None
            or audio_size_bytes is None
        ):
            raise LectureRetryConflict
        if (
            processing_updated_at is not None
            and current_time - processing_updated_at
            < timedelta(seconds=retry_delay_seconds)
        ):
            raise LectureRetryConflict
        if not storage.exists(
            object_key,
            owner_id=user_id,
            lecture_id=lecture_id,
        ):
            raise LectureRetryConflict

        new_version = processing_version + 1
        result = db.execute(
            update(Lecture)
            .where(
                Lecture.id == lecture_id,
                Lecture.processing_status == "failed",
                Lecture.processing_version == processing_version,
                Lecture.subject_id.in_(
                    select(Subject.id).where(Subject.user_id == user_id)
                ),
            )
            .values(
                processing_status="queued",
                processing_stage="queued",
                processing_attempt=0,
                processing_version=new_version,
                processing_error_code=None,
                processing_updated_at=current_time,
                updated_at=current_time,
            )
            .execution_options(synchronize_session="fetch")
        )
        if result.rowcount != 1:
            db.rollback()
            raise LectureRetryConflict
        if transcript_snapshot is not None:
            db.add(
                Transcript(
                    lecture_id=lecture_id,
                    processing_version=new_version,
                    text=transcript_snapshot["text"],
                    language=transcript_snapshot["language"],
                    segments=transcript_snapshot["segments"],
                    provider=transcript_snapshot["provider"],
                    include_definitions=transcript_snapshot["include_definitions"],
                )
            )
        db.commit()
        retried_lecture = _get_owned_lecture(db, user_id, lecture_id)
        if retried_lecture is None:
            raise LectureNotFound
        return retried_lecture
    except (LectureNotFound, LectureRetryConflict):
        db.rollback()
        raise
    except AudioStorageError:
        db.rollback()
        raise LectureStorageUnavailable from None
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None


def _delete_or_record_orphan(
    storage: AudioStorage,
    object_key: str,
    *,
    owner_id: UUID,
    lecture_id: UUID,
    reason: str,
) -> None:
    try:
        storage.delete_object(
            object_key,
            owner_id=owner_id,
            lecture_id=lecture_id,
        )
    except AudioStorageError:
        try:
            storage.record_orphaned_object(
                object_key,
                owner_id=owner_id,
                lecture_id=lecture_id,
                reason=reason,
            )
        except AudioStorageError:
            _LOGGER.error(
                "audio cleanup and orphan recording failed",
                extra={
                    "owner_id": str(owner_id),
                    "lecture_id": str(lecture_id),
                },
            )


def _get_owned_lecture(
    db: Session,
    user_id: UUID,
    lecture_id: UUID,
    *,
    for_update: bool = False,
) -> Lecture | None:
    statement = (
        select(Lecture)
        .join(Subject, Lecture.subject_id == Subject.id)
        .where(
            Lecture.id == lecture_id,
            Subject.user_id == user_id,
        )
    )
    if for_update:
        statement = statement.with_for_update()
    return db.scalar(statement)
