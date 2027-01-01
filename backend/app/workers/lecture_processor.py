import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
import signal
from threading import Event
import time
from typing import TypeAlias
from uuid import UUID

from sqlalchemy import and_, case, or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.readiness import verify_worker_dependencies
from app.database import SessionLocal
from app.models import Lecture, Note, Subject, Transcript
from app.models.types import utc_now
from app.services.ai_service import AIError, TextGenerationProvider, get_ai_provider
from app.services.ai_usage_service import AiUsageService
from app.services.file_service import AudioStorage, AudioStorageError, get_audio_storage
from app.services.storage_cleanup import cleanup_orphaned_audio_files
from app.services.notes_service import (
    NOTES_QUEUE_NO_DEFINITIONS_STAGE,
    NOTES_QUEUE_STAGE,
    NotePersistenceError,
    generate_notes_with_provider,
    store_generated_note,
)
from app.services.transcription import (
    TranscriptionAudioMetadata,
    TranscriptionError,
    TranscriptionProvider,
    TranscriptionResult,
    transcribe_with_timeout,
    validate_transcription_result,
)
from app.services.provider_manager import TranscriptionRequestContext

_LOGGER = logging.getLogger(__name__)
SessionFactory: TypeAlias = Callable[[], Session]
_ALLOWED_MANAGED_PROVIDERS = frozenset({"groq", "cloudflare"})
_DISPLAY_NAMES_BY_CONTENT_TYPE = {
    "audio/mpeg": "lecture-audio.mp3",
    "audio/wav": "lecture-audio.wav",
    "audio/x-wav": "lecture-audio.wav",
    "audio/mp4": "lecture-audio.m4a",
    "audio/x-m4a": "lecture-audio.m4a",
    "audio/webm": "lecture-audio.webm",
}


class LectureProcessingError(Exception):
    pass


class LecturePersistenceError(LectureProcessingError):
    pass


def recover_stale_jobs(
    db: Session,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> int:
    current_time = now or utc_now()
    stale_before = current_time - timedelta(
        seconds=settings.worker_stale_job_seconds,
    )
    shared_conditions = (
        Lecture.processing_status.in_(("transcribing", "generating_notes")),
        Lecture.processing_updated_at.is_not(None),
        Lecture.processing_updated_at < stale_before,
    )
    try:
        uncertain = db.execute(
            update(Lecture)
            .where(
                *shared_conditions,
                Lecture.processing_status == "transcribing",
                Lecture.processing_error_code == "provider_submission_started",
            )
            .values(
                processing_status="failed",
                processing_stage="failed",
                processing_error_code="provider_outcome_uncertain",
                processing_updated_at=current_time,
                updated_at=current_time,
            )
        )
        retried = db.execute(
            update(Lecture)
            .where(
                *shared_conditions,
                or_(
                    Lecture.processing_status == "generating_notes",
                    and_(
                        Lecture.processing_status == "transcribing",
                        or_(
                            Lecture.processing_error_code.is_(None),
                            Lecture.processing_error_code != "provider_submission_started",
                        ),
                    ),
                ),
                Lecture.processing_attempt <= settings.transcription_max_retries,
            )
            .values(
                processing_status="queued",
                processing_stage="queued",
                processing_error_code="worker_interrupted",
                processing_updated_at=current_time,
                updated_at=current_time,
            )
        )
        failed = db.execute(
            update(Lecture)
            .where(
                *shared_conditions,
                Lecture.processing_attempt > settings.transcription_max_retries,
            )
            .values(
                processing_status="failed",
                processing_stage="failed",
                processing_error_code="worker_interrupted",
                processing_updated_at=current_time,
                updated_at=current_time,
            )
        )
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None
    return (
        (uncertain.rowcount or 0)
        + (retried.rowcount or 0)
        + (failed.rowcount or 0)
    )


def claim_queued_lecture(
    db: Session,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> UUID | None:
    current_time = now or utc_now()
    try:
        recover_stale_jobs(db, settings, now=current_time)
        retry_ready_at = current_time - timedelta(
            seconds=settings.transcription_retry_delay_seconds,
        )
        candidate = db.execute(
            select(
                Lecture.id,
                Lecture.processing_attempt,
                Lecture.processing_updated_at,
                Lecture.processing_version,
            )
            .where(
                Lecture.processing_status == "queued",
                (
                    (Lecture.processing_attempt == 0)
                    | Lecture.processing_updated_at.is_(None)
                    | (Lecture.processing_updated_at <= retry_ready_at)
                ),
            )
            .order_by(Lecture.processing_updated_at, Lecture.created_at, Lecture.id)
            .limit(1)
        ).first()
        if candidate is None:
            db.rollback()
            return None

        claim = db.execute(
            update(Lecture)
            .where(
                Lecture.id == candidate.id,
                Lecture.processing_status == "queued",
                Lecture.processing_attempt == candidate.processing_attempt,
                Lecture.processing_version == candidate.processing_version,
                Lecture.processing_updated_at == candidate.processing_updated_at
                if candidate.processing_updated_at is not None
                else Lecture.processing_updated_at.is_(None),
            )
            .values(
                processing_status="transcribing",
                processing_stage=case(
                    (
                        Lecture.processing_stage.in_(
                            (NOTES_QUEUE_STAGE, NOTES_QUEUE_NO_DEFINITIONS_STAGE)
                        ),
                        Lecture.processing_stage,
                    ),
                    else_="transcribing",
                ),
                processing_attempt=Lecture.processing_attempt + 1,
                processing_error_code=None,
                processing_updated_at=current_time,
                updated_at=current_time,
            )
        )
        if claim.rowcount != 1:
            db.rollback()
            return None
        db.commit()
        return candidate.id
    except LecturePersistenceError:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None


def claim_lecture(
    db: Session,
    lecture_id: UUID,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> bool:
    current_time = now or utc_now()
    retry_ready_at = current_time - timedelta(
        seconds=settings.transcription_retry_delay_seconds,
    )
    try:
        claim = db.execute(
            update(Lecture)
            .where(
                Lecture.id == lecture_id,
                Lecture.processing_status == "queued",
                (
                    (Lecture.processing_attempt == 0)
                    | Lecture.processing_updated_at.is_(None)
                    | (Lecture.processing_updated_at <= retry_ready_at)
                ),
            )
            .values(
                processing_status="transcribing",
                processing_stage=case(
                    (
                        Lecture.processing_stage.in_(
                            (NOTES_QUEUE_STAGE, NOTES_QUEUE_NO_DEFINITIONS_STAGE)
                        ),
                        Lecture.processing_stage,
                    ),
                    else_="transcribing",
                ),
                processing_attempt=Lecture.processing_attempt + 1,
                processing_error_code=None,
                processing_updated_at=current_time,
                updated_at=current_time,
            )
        )
        if claim.rowcount != 1:
            db.rollback()
            return False
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None
    return True


def process_lecture(
    db: Session,
    lecture_id: UUID,
    settings: Settings,
    storage: AudioStorage,
    provider: TranscriptionProvider | None = None,
    *,
    ai_provider: TextGenerationProvider | None = None,
    now: datetime | None = None,
) -> bool:
    if not claim_lecture(db, lecture_id, settings, now=now):
        return False
    return process_claimed_lecture(
        db,
        lecture_id,
        settings,
        storage,
        provider,
        ai_provider=ai_provider,
        now=now,
    )


def process_claimed_lecture(
    db: Session,
    lecture_id: UUID,
    settings: Settings,
    storage: AudioStorage,
    provider: TranscriptionProvider | None = None,
    *,
    ai_provider: TextGenerationProvider | None = None,
    now: datetime | None = None,
) -> bool:
    current_time = now or utc_now()
    try:
        row = db.execute(
            select(Lecture, Subject.user_id)
            .join(Subject, Lecture.subject_id == Subject.id)
            .where(
                Lecture.id == lecture_id,
                Lecture.processing_status == "transcribing",
            )
        ).first()
        if row is None:
            db.rollback()
            return False
        lecture, owner_id = row
        processing_version = lecture.processing_version
        processing_attempt = lecture.processing_attempt
        processing_language = lecture.processing_language
        processing_stage = lecture.processing_stage
        object_key = lecture.audio_object_key
        content_type = lecture.audio_content_type
        size_bytes = lecture.audio_size_bytes
        duration_seconds = lecture.audio_duration_seconds
        existing_transcript = db.scalar(
            select(Transcript.id).where(
                Transcript.lecture_id == lecture_id,
                Transcript.processing_version == processing_version,
            )
        )
        db.rollback()
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None

    if existing_transcript is not None:
        if processing_stage == NOTES_QUEUE_NO_DEFINITIONS_STAGE:
            _set_transcript_include_definitions(
                db,
                lecture_id,
                processing_version,
                include_definitions=False,
            )
        if not _start_notes_stage(
            db,
            lecture_id,
            processing_version,
            current_time,
        ):
            return False
        return _generate_notes_stage(
            db,
            lecture_id,
            processing_version,
            settings,
            ai_provider,
            current_time,
        )

    if (
        object_key is None
        or content_type not in _DISPLAY_NAMES_BY_CONTENT_TYPE
        or size_bytes is None
        or size_bytes <= 0
        or size_bytes > settings.max_audio_upload_bytes
        or (duration_seconds is not None and duration_seconds <= 0)
    ):
        _record_failure(
            db,
            lecture_id,
            processing_version,
            error_code="audio_metadata_invalid",
            retryable=False,
            settings=settings,
            now=current_time,
        )
        return True

    try:
        if not storage.exists(
            object_key,
            owner_id=owner_id,
            lecture_id=lecture_id,
        ):
            _record_failure(
                db,
                lecture_id,
                processing_version,
                error_code="audio_missing",
                retryable=False,
                settings=settings,
                now=current_time,
            )
            return True
        audio_file = storage.get_authorized_file_reference(
            object_key,
            owner_id=owner_id,
            lecture_id=lecture_id,
        )
    except AudioStorageError:
        _record_failure(
            db,
            lecture_id,
            processing_version,
            error_code="audio_reference_invalid",
            retryable=False,
            settings=settings,
            now=current_time,
        )
        return True

    selected_provider = provider
    if selected_provider is None:
        from app.services.transcription import get_transcription_provider

        try:
            selected_provider = get_transcription_provider(
                settings,
                db=db,
                request_context=TranscriptionRequestContext(
                    user_id=owner_id,
                    lecture_id=lecture_id,
                    processing_version=processing_version,
                    attempt_number=processing_attempt,
                ),
            )
        except TranscriptionError as exc:
            _record_failure(
                db,
                lecture_id,
                processing_version,
                error_code=exc.code,
                retryable=exc.retryable,
                settings=settings,
                now=current_time,
            )
            return True

    metadata = TranscriptionAudioMetadata(
        display_name=_DISPLAY_NAMES_BY_CONTENT_TYPE[content_type],
        content_type=content_type,
        size_bytes=size_bytes,
        duration_seconds=duration_seconds,
    )
    try:
        result = asyncio.run(
            transcribe_with_timeout(
                selected_provider,
                audio_file,
                audio=metadata,
                language_hint=processing_language,
                timeout_seconds=settings.transcription_timeout_seconds,
            )
        )
        expected_provider = (
            result.provider
            if selected_provider.provider_name == "provider-manager"
            and result.provider in _ALLOWED_MANAGED_PROVIDERS
            else selected_provider.provider_name
        )
        validated_result = validate_transcription_result(
            result,
            provider_name=expected_provider,
            audio_duration_seconds=duration_seconds,
        )
    except TranscriptionError as exc:
        _record_failure(
            db,
            lecture_id,
            processing_version,
            error_code=exc.code,
            retryable=exc.retryable,
            settings=settings,
            now=current_time,
            retry_after_seconds=exc.retry_after_seconds,
        )
        return True
    except Exception:
        _LOGGER.error(
            "transcription provider outcome could not be confirmed",
            extra={"lecture_id": str(lecture_id)},
        )
        _record_failure(
            db,
            lecture_id,
            processing_version,
            error_code="provider_outcome_uncertain",
            retryable=False,
            settings=settings,
            now=current_time,
        )
        return True

    if not _persist_transcript(
        db,
        lecture_id,
        processing_version,
        validated_result,
        current_time,
    ):
        return True
    return _generate_notes_stage(
        db,
        lecture_id,
        processing_version,
        settings,
        ai_provider,
        current_time,
    )


def _set_transcript_include_definitions(
    db: Session,
    lecture_id: UUID,
    processing_version: int,
    *,
    include_definitions: bool,
) -> None:
    try:
        db.execute(
            update(Transcript)
            .where(
                Transcript.lecture_id == lecture_id,
                Transcript.processing_version == processing_version,
            )
            .values(include_definitions=include_definitions)
        )
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None


def _start_notes_stage(
    db: Session,
    lecture_id: UUID,
    processing_version: int,
    now: datetime,
) -> bool:
    try:
        result = db.execute(
            update(Lecture)
            .where(
                Lecture.id == lecture_id,
                Lecture.processing_status == "transcribing",
                Lecture.processing_version == processing_version,
            )
            .values(
                processing_status="generating_notes",
                processing_stage="generating_notes",
                processing_error_code=None,
                processing_updated_at=now,
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            return False
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None
    return True


def _persist_transcript(
    db: Session,
    lecture_id: UUID,
    processing_version: int,
    result: TranscriptionResult,
    now: datetime,
) -> bool:
    try:
        lecture = db.scalar(
            select(Lecture)
            .join(Subject, Lecture.subject_id == Subject.id)
            .where(
                Lecture.id == lecture_id,
                Lecture.processing_status == "transcribing",
                Lecture.processing_version == processing_version,
            )
            .with_for_update()
        )
        if lecture is None:
            db.rollback()
            return False
        existing = db.scalar(
            select(Transcript.id).where(
                Transcript.lecture_id == lecture_id,
                Transcript.processing_version == processing_version,
            )
        )
        if existing is not None:
            lecture.processing_status = "generating_notes"
            lecture.processing_stage = "generating_notes"
            lecture.processing_error_code = None
            lecture.processing_updated_at = now
            lecture.updated_at = now
            db.commit()
            return True

        transcript = Transcript(
            lecture_id=lecture_id,
            processing_version=processing_version,
            text=result.text,
            language=result.language,
            segments=[
                {
                    "start_seconds": segment.start_seconds,
                    "end_seconds": segment.end_seconds,
                    "text": segment.text,
                }
                for segment in result.segments
            ],
            provider=result.provider,
            include_definitions=True,
        )
        db.add(transcript)
        lecture.processing_status = "generating_notes"
        lecture.processing_stage = "generating_notes"
        lecture.processing_error_code = None
        lecture.processing_updated_at = now
        lecture.updated_at = now
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        try:
            existing = db.scalar(
                select(Transcript.id).where(
                    Transcript.lecture_id == lecture_id,
                    Transcript.processing_version == processing_version,
                )
            )
            if existing is not None:
                return False
        except SQLAlchemyError:
            db.rollback()
            raise LecturePersistenceError from None
        raise LecturePersistenceError from None
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None


def _generate_notes_stage(
    db: Session,
    lecture_id: UUID,
    processing_version: int,
    settings: Settings,
    ai_provider: TextGenerationProvider | None,
    now: datetime,
) -> bool:
    try:
        row = db.execute(
            select(Lecture.title, Lecture.processing_attempt, Subject.user_id)
            .join(Subject, Lecture.subject_id == Subject.id)
            .where(
                Lecture.id == lecture_id,
                Lecture.processing_status == "generating_notes",
                Lecture.processing_version == processing_version,
            )
        ).first()
        if row is None:
            db.rollback()
            return False
        lecture_title, processing_attempt, owner_id = row
        transcript = db.scalar(
            select(Transcript).where(
                Transcript.lecture_id == lecture_id,
                Transcript.processing_version == processing_version,
            )
        )
        if transcript is None:
            db.rollback()
            _record_failure(
                db,
                lecture_id,
                processing_version,
                error_code="transcript_missing",
                retryable=False,
                settings=settings,
                now=now,
                expected_status="generating_notes",
            )
            return True
        existing_note = db.scalar(
            select(Note.id).where(
                Note.lecture_id == lecture_id,
                Note.processing_version == processing_version,
            )
        )
        if existing_note is not None:
            db.rollback()
            _mark_notes_ready(db, lecture_id, processing_version, now)
            return True
        transcript_id = transcript.id
        transcript_text = transcript.text
        transcript_segments = [dict(segment) for segment in transcript.segments]
        include_definitions = bool(transcript.include_definitions)
        db.rollback()
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None

    selected_provider = ai_provider
    try:
        if selected_provider is None:
            selected_provider = get_ai_provider(settings)
        generated = asyncio.run(
            generate_notes_with_provider(
                lecture_title=lecture_title,
                transcript_text=transcript_text,
                transcript_segments=transcript_segments,
                settings=settings,
                provider=selected_provider,
                include_definitions=include_definitions,
                usage_service=AiUsageService(db, settings),
                user_id=owner_id,
                idempotency_key=(
                    f"{lecture_id}:{processing_version}:{processing_attempt}"
                ),
            )
        )
    except AIError as exc:
        _record_failure(
            db,
            lecture_id,
            processing_version,
            error_code=exc.code,
            retryable=exc.retryable,
            settings=settings,
            now=now,
            retry_after_seconds=exc.retry_after_seconds,
            expected_status="generating_notes",
            diagnostic=getattr(exc, "diagnostic", None),
        )
        return True
    except Exception as exc:
        _LOGGER.error(
            "notes generation outcome could not be confirmed: %s",
            repr(exc),
            extra={"lecture_id": str(lecture_id)},
        )
        _record_failure(
            db,
            lecture_id,
            processing_version,
            error_code="notes_generation_failed",
            retryable=False,
            settings=settings,
            now=now,
            expected_status="generating_notes",
        )
        return True

    try:
        store_generated_note(
            db,
            lecture_id=lecture_id,
            processing_version=processing_version,
            transcript_id=transcript_id,
            generated=generated,
            now=now,
            expected_status="generating_notes",
        )
    except NotePersistenceError:
        raise LecturePersistenceError from None
    return True


def _mark_notes_ready(
    db: Session,
    lecture_id: UUID,
    processing_version: int,
    now: datetime,
) -> None:
    try:
        result = db.execute(
            update(Lecture)
            .where(
                Lecture.id == lecture_id,
                Lecture.processing_status == "generating_notes",
                Lecture.processing_version == processing_version,
            )
            .values(
                processing_status="ready",
                processing_stage="notes_complete",
                processing_error_code=None,
                processing_updated_at=now,
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            return
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None


def _record_failure(
    db: Session,
    lecture_id: UUID,
    processing_version: int,
    *,
    error_code: str,
    retryable: bool,
    settings: Settings,
    now: datetime,
    retry_after_seconds: float | None = None,
    expected_status: str = "transcribing",
    diagnostic: str | None = None,
) -> None:
    should_retry = retryable
    try:
        attempt = db.scalar(
            select(Lecture.processing_attempt).where(
                Lecture.id == lecture_id,
                Lecture.processing_status == expected_status,
                Lecture.processing_version == processing_version,
            )
        )
        if attempt is None:
            db.rollback()
            return
        should_retry = should_retry and attempt <= settings.transcription_max_retries
        retry_timestamp = now
        if should_retry and retry_after_seconds is not None:
            retry_timestamp += timedelta(
                seconds=max(
                    0.0,
                    retry_after_seconds - settings.transcription_retry_delay_seconds,
                ),
            )
        result = db.execute(
            update(Lecture)
            .where(
                Lecture.id == lecture_id,
                Lecture.processing_status == expected_status,
                Lecture.processing_version == processing_version,
            )
            .values(
                processing_status="queued" if should_retry else "failed",
                processing_stage="queued" if should_retry else "failed",
                processing_error_code=error_code,
                processing_updated_at=retry_timestamp,
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            return
        db.commit()
        extra: dict[str, object] = {
            "lecture_id": str(lecture_id),
            "error_code": error_code,
            "retry_scheduled": should_retry,
        }
        if diagnostic:
            extra["diagnostic"] = diagnostic
        log_message = "lecture processing attempt did not complete"
        if diagnostic:
            log_message = (
                f"lecture processing attempt did not complete "
                f"(diagnostic={diagnostic})"
            )
        _LOGGER.warning(
            log_message,
            extra=extra,
        )
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None


def _run_storage_maintenance(
    settings: Settings,
    storage: AudioStorage,
    *,
    session_factory: SessionFactory,
) -> None:
    """Run one best-effort, bounded cleanup in a fresh closed session."""
    try:
        with session_factory() as db:
            result = cleanup_orphaned_audio_files(
                db,
                settings,
                storage=storage,
            )
    except Exception as error:
        _LOGGER.warning(
            "audio storage maintenance failed; retrying later",
            extra={"error_type": type(error).__name__},
        )
        return
    _LOGGER.info(
        "audio storage maintenance completed",
        extra={
            "deleted_files": result.deleted_files,
            "deleted_manifests": result.deleted_manifests,
            "failed_items": result.failed,
            "limited": result.limited,
        },
    )


def run_worker(
    settings: Settings | None = None,
    *,
    stop_event: Event | None = None,
    session_factory: SessionFactory = SessionLocal,
    storage: AudioStorage | None = None,
    provider: TranscriptionProvider | None = None,
    ai_provider: TextGenerationProvider | None = None,
    verify_dependencies: bool = True,
) -> None:
    active_settings = settings or get_settings()
    shutdown_event = stop_event or Event()
    if verify_dependencies:
        try:
            verify_worker_dependencies(active_settings)
        except RuntimeError as exc:
            _LOGGER.error(
                "worker startup dependency check failed",
                extra={"reason": str(exc)},
            )
            return
    active_storage = storage or get_audio_storage(active_settings)
    cleanup_interval = active_settings.storage_cleanup_interval_seconds
    next_maintenance_at: float | None = None
    while not shutdown_event.is_set():
        if next_maintenance_at is None or time.monotonic() >= next_maintenance_at:
            _run_storage_maintenance(
                active_settings,
                active_storage,
                session_factory=session_factory,
            )
            next_maintenance_at = time.monotonic() + cleanup_interval
            if shutdown_event.is_set():
                break
        try:
            with session_factory() as db:
                lecture_id = claim_queued_lecture(db, active_settings)
            if lecture_id is None:
                shutdown_event.wait(active_settings.worker_poll_interval_seconds)
                continue
            with session_factory() as db:
                process_claimed_lecture(
                    db,
                    lecture_id,
                    active_settings,
                    active_storage,
                    provider,
                    ai_provider=ai_provider,
                )
        except LecturePersistenceError:
            _LOGGER.error("lecture worker database operation failed")
            shutdown_event.wait(active_settings.worker_poll_interval_seconds)


def main() -> None:
    settings = get_settings()
    try:
        verify_worker_dependencies(settings)
    except RuntimeError as exc:
        _LOGGER.error(
            "worker startup dependency check failed",
            extra={"reason": str(exc)},
        )
        return
    shutdown_event = Event()

    def request_shutdown(_signum: int, _frame: object) -> None:
        del _signum, _frame
        shutdown_event.set()

    signal.signal(signal.SIGINT, request_shutdown)
    signal.signal(signal.SIGTERM, request_shutdown)
    run_worker(settings, stop_event=shutdown_event, verify_dependencies=False)


if __name__ == "__main__":
    main()