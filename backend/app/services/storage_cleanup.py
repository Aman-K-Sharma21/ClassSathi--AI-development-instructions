from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Lecture
from app.models.types import utc_now
from app.services.file_service import (
    AudioCleanupResult,
    AudioStorage,
    AudioStorageError,
    LocalAudioStorage,
    get_audio_storage,
)


def cleanup_orphaned_audio_files(
    db: Session,
    settings: Settings,
    *,
    storage: AudioStorage | None = None,
    now: datetime | None = None,
) -> AudioCleanupResult:
    """Run one bounded, idempotent cleanup of unreferenced audio files.

    Files are kept when a lecture still references them or when they are newer
    than ``storage_orphan_grace_seconds``. Non-local storage backends return an
    empty result.
    """
    active_storage = storage or get_audio_storage(settings)
    if not isinstance(active_storage, LocalAudioStorage):
        return AudioCleanupResult()

    current_time = now or utc_now()

    def is_referenced(object_key: str) -> bool:
        try:
            return (
                db.scalar(
                    select(Lecture.id).where(
                        Lecture.audio_object_key == object_key
                    )
                )
                is not None
            )
        except SQLAlchemyError:
            db.rollback()
            raise AudioStorageError from None

    try:
        return active_storage.cleanup_orphaned_files(
            is_referenced,
            now=current_time,
            grace_seconds=settings.storage_orphan_grace_seconds,
            batch_size=settings.storage_cleanup_batch_size,
            max_batches=settings.storage_cleanup_max_batches,
        )
    except AudioStorageError:
        raise
