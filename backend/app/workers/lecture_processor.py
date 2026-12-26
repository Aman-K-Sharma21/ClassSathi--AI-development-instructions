import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
import signal
from threading import Event
from typing import TypeAlias
from uuid import UUID

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import SessionLocal
from app.models import Lecture, Subject, Transcript
from app.models.types import utc_now
from app.services.file_service import AudioStorage, AudioStorageError, get_audio_storage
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
        Lecture.processing_status == "transcribing",
        Lecture.processing_updated_at.is_not(None),
        Lecture.processing_updated_at < stale_before,
    )
    try:
        uncertain = db.execute(
            update(Lecture)
            .where(
                *shared_conditions,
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
                    Lecture.processing_error_code.is_(None),
                    Lecture.processing_error_code != "provider_submission_started",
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
                processing_stage="transcribing",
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
                processing_stage="transcribing",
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
        now=now,
    )


def process_claimed_lecture(
    db: Session,
    lecture_id: UUID,
    settings: Settings,
    storage: AudioStorage,
    provider: TranscriptionProvider | None = None,
    *,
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
        _complete_existing_transcript(
            db,
            lecture_id,
            processing_version,
            current_time,
        )
        return True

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

    _persist_transcript(
        db,
        lecture_id,
        processing_version,
        validated_result,
        current_time,
    )
    return True


def _complete_existing_transcript(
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
                Lecture.processing_status == "transcribing",
                Lecture.processing_version == processing_version,
            )
            .values(
                processing_status="ready",
                processing_stage="transcription_complete",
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


def _persist_transcript(
    db: Session,
    lecture_id: UUID,
    processing_version: int,
    result: TranscriptionResult,
    now: datetime,
) -> None:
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
            return
        existing = db.scalar(
            select(Transcript.id).where(
                Transcript.lecture_id == lecture_id,
                Transcript.processing_version == processing_version,
            )
        )
        if existing is not None:
            lecture.processing_status = "ready"
            lecture.processing_stage = "transcription_complete"
            lecture.processing_error_code = None
            lecture.processing_updated_at = now
            lecture.updated_at = now
            db.commit()
            return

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
        )
        db.add(transcript)
        lecture.processing_status = "ready"
        lecture.processing_stage = "transcription_complete"
        lecture.processing_error_code = None
        lecture.processing_updated_at = now
        lecture.updated_at = now
        db.commit()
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
                return
        except SQLAlchemyError:
            db.rollback()
            raise LecturePersistenceError from None
        raise LecturePersistenceError from None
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
) -> None:
    should_retry = retryable
    try:
        attempt = db.scalar(
            select(Lecture.processing_attempt).where(
                Lecture.id == lecture_id,
                Lecture.processing_status == "transcribing",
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
                Lecture.processing_status == "transcribing",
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
        _LOGGER.warning(
            "lecture transcription attempt did not complete",
            extra={
                "lecture_id": str(lecture_id),
                "error_code": error_code,
                "retry_scheduled": should_retry,
            },
        )
    except SQLAlchemyError:
        db.rollback()
        raise LecturePersistenceError from None


def run_worker(
    settings: Settings | None = None,
    *,
    stop_event: Event | None = None,
    session_factory: SessionFactory = SessionLocal,
    storage: AudioStorage | None = None,
    provider: TranscriptionProvider | None = None,
) -> None:
    active_settings = settings or get_settings()
    shutdown_event = stop_event or Event()
    active_storage = storage or get_audio_storage(active_settings)
    while not shutdown_event.is_set():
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
                )
        except LecturePersistenceError:
            _LOGGER.error("lecture worker database operation failed")
            shutdown_event.wait(active_settings.worker_poll_interval_seconds)


def main() -> None:
    settings = get_settings()
    shutdown_event = Event()

    def request_shutdown(_signum: int, _frame: object) -> None:
        del _signum, _frame
        shutdown_event.set()

    signal.signal(signal.SIGINT, request_shutdown)
    signal.signal(signal.SIGTERM, request_shutdown)
    run_worker(settings, stop_event=shutdown_event)


if __name__ == "__main__":
    main()