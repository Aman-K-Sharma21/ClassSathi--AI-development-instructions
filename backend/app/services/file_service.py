from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import BinaryIO, Callable, Protocol
from uuid import UUID, uuid4

from app.config import Settings
from app.services.media_subprocess import MediaSubprocessError, run_media_subprocess

from sqlalchemy.orm import Session

_CHUNK_SIZE = 1024 * 1024
_ORPHAN_DIRECTORY = ".orphaned-audio"
_LOGGER = logging.getLogger(__name__)

_EXTENSION_CONTENT_TYPES = {
    ".mp3": {"audio/mpeg"},
    ".wav": {"audio/wav", "audio/x-wav"},
    ".m4a": {"audio/mp4", "audio/x-m4a"},
    ".webm": {"audio/webm"},
}
_CANONICAL_CONTENT_TYPES = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".webm": "audio/webm",
}
_FFPROBE_FORMATS = {
    ".mp3": {"mp3"},
    ".wav": {"wav"},
    ".m4a": {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"},
    ".webm": {"webm", "matroska"},
}


class AudioStorageError(Exception):
    pass


class AudioUploadValidationError(Exception):
    pass


class UnsupportedAudioFormat(AudioUploadValidationError):
    pass


class AudioExtensionContentTypeMismatch(AudioUploadValidationError):
    pass


class InvalidAudioFile(AudioUploadValidationError):
    pass


class AudioUploadTooLarge(AudioUploadValidationError):
    pass


class AudioDurationLimitExceeded(AudioUploadValidationError):
    pass


class AudioInspectionUnavailable(AudioStorageError):
    pass


@dataclass(frozen=True)
class StoredAudioFile:
    object_key: str
    display_name: str
    content_type: str
    size_bytes: int
    duration_seconds: int | None


@dataclass(frozen=True)
class AudioMediaInspection:
    duration_seconds: float | None


class AudioStorage(Protocol):
    def store_upload(
        self,
        source: BinaryIO,
        *,
        filename: str,
        content_type: str,
        owner_id: UUID,
        lecture_id: UUID,
    ) -> StoredAudioFile: ...

    def get_authorized_file_reference(
        self,
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
    ) -> Path: ...

    def delete_object(
        self,
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
    ) -> None: ...

    def exists(
        self,
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
    ) -> bool: ...

    def record_orphaned_object(
        self,
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
        reason: str,
    ) -> None: ...

@dataclass(frozen=True)

class AudioCleanupResult:
    deleted_files: int = 0
    deleted_manifests: int = 0
    skipped_referenced: int = 0
    failed: int = 0
    limited: bool = False







class LocalAudioStorage:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root = settings.audio_upload_dir.resolve()

    def store_upload(
        self,
        source: BinaryIO,
        *,
        filename: str,
        content_type: str,
        owner_id: UUID,
        lecture_id: UUID,
    ) -> StoredAudioFile:
        extension, canonical_content_type = _validate_upload_metadata(
            filename,
            content_type,
            self.settings,
        )
        directory = self._owner_lecture_directory(owner_id, lecture_id)
        temporary_name = f".{uuid4().hex}.uploading"
        temporary_path = directory / temporary_name
        temporary_key = self._object_key(owner_id, lecture_id, temporary_name)
        size_bytes = 0
        temporary_created = False

        try:
            source.seek(0)
            descriptor = os.open(
                temporary_path,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
            temporary_created = True
            with os.fdopen(descriptor, "wb") as destination:
                while chunk := source.read(_CHUNK_SIZE):
                    size_bytes += len(chunk)
                    if size_bytes > self.settings.max_audio_upload_bytes:
                        raise AudioUploadTooLarge
                    destination.write(chunk)
                destination.flush()
                os.fsync(destination.fileno())

            if size_bytes == 0:
                raise InvalidAudioFile

            with temporary_path.open("rb") as stored_file:
                header = stored_file.read(64 * 1024)
            if not _has_audio_signature(extension, header, size_bytes):
                raise InvalidAudioFile

            inspection = inspect_audio_media(temporary_path, extension)
            duration_seconds = None
            if inspection is not None and inspection.duration_seconds is not None:
                exact_duration = inspection.duration_seconds
                if exact_duration > self.settings.max_audio_duration_seconds:
                    raise AudioDurationLimitExceeded
                duration_seconds = math.ceil(exact_duration)

            final_name = f"{uuid4().hex}{extension}"
            object_key = self._object_key(owner_id, lecture_id, final_name)
            final_path = self._path_for_object_key(
                object_key,
                owner_id=owner_id,
                lecture_id=lecture_id,
            )
            os.replace(temporary_path, final_path)
        except AudioUploadValidationError:
            if temporary_created:
                self._cleanup_temporary_file(
                    temporary_key,
                    owner_id=owner_id,
                    lecture_id=lecture_id,
                )
            raise
        except AudioStorageError:
            if temporary_created:
                self._cleanup_temporary_file(
                    temporary_key,
                    owner_id=owner_id,
                    lecture_id=lecture_id,
                )
            raise
        except (OSError, RuntimeError, TypeError, ValueError):
            if temporary_created:
                self._cleanup_temporary_file(
                    temporary_key,
                    owner_id=owner_id,
                    lecture_id=lecture_id,
                )
            raise AudioStorageError from None

        return StoredAudioFile(
            object_key=object_key,
            display_name=f"lecture-audio{extension}",
            content_type=canonical_content_type,
            size_bytes=size_bytes,
            duration_seconds=duration_seconds,
        )

    def get_authorized_file_reference(
        self,
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
    ) -> Path:
        path = self._path_for_object_key(
            object_key,
            owner_id=owner_id,
            lecture_id=lecture_id,
        )
        try:
            if path.is_symlink() or not path.is_file():
                raise AudioStorageError
        except OSError:
            raise AudioStorageError from None
        return path

    def delete_object(
        self,
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
    ) -> None:
        path = self._path_for_object_key(
            object_key,
            owner_id=owner_id,
            lecture_id=lecture_id,
        )
        try:
            if path.is_symlink():
                raise AudioStorageError
            path.unlink(missing_ok=True)
        except OSError:
            raise AudioStorageError from None

    def exists(
        self,
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
    ) -> bool:
        path = self._path_for_object_key(
            object_key,
            owner_id=owner_id,
            lecture_id=lecture_id,
        )
        try:
            if path.is_symlink():
                raise AudioStorageError
            path.stat()
        except FileNotFoundError:
            return False
        except OSError:
            raise AudioStorageError from None
        return path.is_file()

    def record_orphaned_object(
        self,
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
        reason: str,
    ) -> None:
        try:
            self._validate_object_key(
                object_key,
                owner_id=owner_id,
                lecture_id=lecture_id,
                allow_temporary=False,
            )
            self._ensure_private_directory(self.root)
            manifest_directory = self.root / _ORPHAN_DIRECTORY
            self._ensure_private_directory(manifest_directory)
            manifest = {
                "object_key": object_key,
                "owner_id": str(owner_id),
                "lecture_id": str(lecture_id),
                "recorded_at": datetime.now(timezone.utc).isoformat(),
                "reason": reason,
            }
            final_path = manifest_directory / f"{uuid4().hex}.json"
            temporary_path = manifest_directory / f".{uuid4().hex}.tmp"
            descriptor = os.open(
                temporary_path,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(manifest, output, separators=(",", ":"))
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary_path, final_path)
        except (AudioStorageError, OSError, RuntimeError, ValueError):
            _LOGGER.error(
                "audio orphan reference could not be recorded",
                extra={
                    "owner_id": str(owner_id),
                    "lecture_id": str(lecture_id),
                },
            )
            return

        _LOGGER.warning(
            "audio object cleanup failed; orphan reference recorded",
            extra={
                "owner_id": str(owner_id),
                "lecture_id": str(lecture_id),
            },
        )

    def _owner_lecture_directory(self, owner_id: UUID, lecture_id: UUID) -> Path:
        try:
            self._ensure_private_directory(self.root)
            directory = self.root
            for part in ("users", owner_id.hex, "lectures", lecture_id.hex):
                directory = directory / part
                self._ensure_private_directory(directory)
                directory = directory.resolve()
                directory.relative_to(self.root)
        except (OSError, RuntimeError, ValueError):
            raise AudioStorageError from None
        return directory

    def _path_for_object_key(
        self,
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
    ) -> Path:
        self._validate_object_key(
            object_key,
            owner_id=owner_id,
            lecture_id=lecture_id,
            allow_temporary=True,
        )
        try:
            root = self.root.resolve()
            candidate = root.joinpath(*object_key.split("/"))
            current = root
            for part in object_key.split("/")[:-1]:
                current = current / part
                if current.is_symlink():
                    raise AudioStorageError
            if candidate.is_symlink():
                raise AudioStorageError
            candidate.parent.resolve().relative_to(root)
            resolved = candidate.resolve()
            resolved.relative_to(root)
        except AudioStorageError:
            raise
        except (OSError, RuntimeError, ValueError):
            raise AudioStorageError from None
        return resolved

    @staticmethod
    def _object_key(owner_id: UUID, lecture_id: UUID, filename: str) -> str:
        return (
            f"users/{owner_id.hex}/lectures/{lecture_id.hex}/{filename}"
        )

    @staticmethod
    def _validate_object_key(
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
        allow_temporary: bool,
    ) -> None:
        parts = object_key.split("/")
        if (
            len(parts) != 5
            or parts[:4]
            != ["users", owner_id.hex, "lectures", lecture_id.hex]
            or "\\" in object_key
            or ":" in object_key
            or any(part in {"", ".", ".."} for part in parts)
        ):
            raise AudioStorageError

        filename = parts[-1]
        final_file = re.fullmatch(
            r"[0-9a-f]{32}\.(?:mp3|wav|m4a|webm)",
            filename,
        )
        temporary_file = re.fullmatch(r"\.[0-9a-f]{32}\.uploading", filename)
        if final_file is None and not (allow_temporary and temporary_file):
            raise AudioStorageError

    @staticmethod
    def _ensure_private_directory(path: Path) -> None:
        if path.is_symlink():
            raise AudioStorageError
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        if path.is_symlink():
            raise AudioStorageError
        path.chmod(0o700)

    def _cleanup_temporary_file(
        self,
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
    ) -> None:
        try:
            safe_path = self._path_for_object_key(
                object_key,
                owner_id=owner_id,
                lecture_id=lecture_id,
            )
            safe_path.unlink(missing_ok=True)
        except AudioStorageError:
            self.record_orphaned_object(
                object_key,
                owner_id=owner_id,
                lecture_id=lecture_id,
                reason="partial_upload_cleanup_failed",
            )
        except OSError:
            self.record_orphaned_object(
                object_key,
                owner_id=owner_id,
                lecture_id=lecture_id,
                reason="partial_upload_cleanup_failed",
            )


    def record_deletion_intent(
        self,
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
        reason: str,
    ) -> str:
        """Record a durable deletion-intent manifest and return its id.

        Deletion intents must reference a finalized audio file, never a
        temporary upload. Temporary uploads are rejected here so that a
        deletion intent cannot be staged for a partial upload that may never
        complete.
        """
        self._validate_object_key(
            object_key,
            owner_id=owner_id,
            lecture_id=lecture_id,
            allow_temporary=False,
        )
        try:
            path = self._path_for_object_key(
                object_key,
                owner_id=owner_id,
                lecture_id=lecture_id,
            )
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise AudioStorageError
        except OSError:
            raise AudioStorageError from None
        self._ensure_private_directory(self.root)
        manifest_directory = self.root / _ORPHAN_DIRECTORY
        self._ensure_private_directory(manifest_directory)
        manifest = {
            "object_key": object_key,
            "owner_id": str(owner_id),
            "lecture_id": str(lecture_id),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "reason": reason,
        }
        final_name = f"{uuid4().hex}.json"
        final_path = manifest_directory / final_name
        temporary_path = manifest_directory / f".{uuid4().hex}.tmp"
        descriptor = os.open(
            temporary_path,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(manifest, output, separators=(",", ":"))
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary_path, final_path)
        except (OSError, RuntimeError, ValueError):
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise AudioStorageError from None
        return final_name


    def discard_deletion_intent(
        self,
        manifest_id: str,
    ) -> None:
        """Remove a deletion-intent manifest if present."""
        if not re.fullmatch(r"[0-9a-f]{32}\.json", manifest_id):
            raise AudioStorageError
        manifest_directory = self.root / _ORPHAN_DIRECTORY
        manifest_path = manifest_directory / manifest_id
        try:
            manifest_path.unlink(missing_ok=True)
        except OSError:
            raise AudioStorageError from None

    def stage_object_deletions(
        self,
        object_keys: list[tuple[str, UUID, UUID]],
        *,
        reason: str,
    ) -> list[str]:
        """Stage multiple object deletions and return their manifest IDs.

        Each element of ``object_keys`` is ``(object_key, owner_id, lecture_id)``.
        Intents that cannot be recorded are silently skipped; callers should
        verify the returned manifest count matches the input count.
        """
        manifest_ids: list[str] = []
        for object_key, owner_id, lecture_id in object_keys:
            try:
                manifest_id = self.record_deletion_intent(
                    object_key,
                    owner_id=owner_id,
                    lecture_id=lecture_id,
                    reason=reason,
                )
                manifest_ids.append(manifest_id)
            except AudioStorageError:
                pass
        return manifest_ids

    def finalize_deleted_objects(
        self,
        is_referenced: Callable[[str], bool] | None = None,
        *,
        now: datetime | None = None,
        grace_seconds: int = 0,
        batch_size: int = 200,
        max_batches: int = 10,
    ) -> AudioCleanupResult:
        """Finalize staged deletions: delete files whose intents are mature.

        This is the durable tail of the staged deletion lifecycle. Database
        deletions must be committed *before* calling this method. Any file that
        is still referenced by the database is preserved.
        """
        if is_referenced is None:

            def _never_referenced(_: str) -> bool:
                return False

            is_referenced = _never_referenced
        return self.cleanup_orphaned_files(
            is_referenced,
            now=now,
            grace_seconds=grace_seconds,
            batch_size=batch_size,
            max_batches=max_batches,
        )


    def cleanup_orphaned_files(
        self,
        is_referenced,
        *,
        now=None,
        grace_seconds=0,
        batch_size=10,
        max_batches=10,
    ) -> AudioCleanupResult:
        if now is None:
            now = datetime.now(timezone.utc)
        manifest_directory = self.root / _ORPHAN_DIRECTORY
        manifests: list[Path] = sorted(manifest_directory.glob("*.json")) if manifest_directory.is_dir() else []
        
        # Collect all orphan candidates: manifests + direct audio files not in manifests
        manifest_keys: set[str] = set()
        for manifest_path in manifests:
            try:
                payload = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(payload.get("object_key"), str):
                    manifest_keys.add(payload["object_key"])
            except Exception:
                pass
        
        # Walk storage tree for direct orphan files (.wav, .mp3, .m4a, .webm) not in manifests
        direct_orphans: list[tuple[Path, str]] = []  # (path, object_key)
        if self.root.is_dir():
            for root, dirs, files in os.walk(self.root, followlinks=False):
                root_path = Path(root)
                # Skip manifest directory and its subdirectories
                try:
                    root_path.relative_to(manifest_directory)
                    continue  # Inside manifest directory
                except ValueError:
                    pass
                for filename in files:
                    if filename.endswith((".wav", ".mp3", ".m4a", ".webm", ".uploading")):
                        filepath = Path(root) / filename
                        try:
                            object_key = filepath.relative_to(self.root).as_posix()
                        except ValueError:
                            continue  # Outside storage root
                        if object_key not in manifest_keys:
                            direct_orphans.append((filepath, object_key))
        
        deleted_files = 0
        deleted_manifests = 0
        skipped_referenced = 0
        failed = 0
        limited = False
        batches = 0
        _work_remaining = False  # True when queue still has unprocessed entries after a batch

        # Process manifests first. A manifest only consumes batch capacity
        # when it results in a file deletion. Parse failures, missing fields,
        # grace-period skips, referenced files, and other non-deletion outcomes
        # are counted but do not by themselves consume a batch slot, so a single
        # bad manifest cannot starve direct-orphan work.
        while batches < max_batches:
            if not manifests and not direct_orphans:
                break
            if not manifests:
                break
            deleted_in_manifest_batch = 0
            window = manifests[:batch_size]
            manifests = manifests[batch_size:]
            for manifest_path in window:
                try:
                    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError, TypeError):
                    failed += 1
                    continue
                object_key = payload.get("object_key")
                if not isinstance(object_key, str):
                    failed += 1
                    continue
                try:
                    recorded_at = datetime.fromisoformat(payload["recorded_at"])
                except (KeyError, TypeError, ValueError):
                    failed += 1
                    continue
                if recorded_at.tzinfo is None:
                    recorded_at = recorded_at.replace(tzinfo=timezone.utc)
                age = (now - recorded_at).total_seconds()
                if age < grace_seconds:
                    continue
                try:
                    referenced = is_referenced(object_key)
                except AudioStorageError:
                    # Database failure; propagate so the caller knows cleanup
                    # did not complete. Files and manifests are preserved because
                    # no deletion was attempted.
                    raise
                except OSError:
                    # Database session was invalidated by a concurrent rollback or
                    # connection error. Treat as a transient failure and retry later.
                    failed += 1
                    continue
                if referenced:
                    # File is still referenced by the database. Preserve the file.
                    skipped_referenced += 1  # count the preserved file
                    # Stale deletion intents (reason starts with "lecture_" or
                    # "subject_") are removed. Orphan records from previous
                    # cleanup failures are preserved so they can be retried.
                    reason = payload.get("reason", "")
                    if isinstance(reason, str) and (
                        reason.startswith("lecture_") or reason.startswith("subject_")
                    ):
                        try:
                            manifest_path.unlink(missing_ok=True)
                            deleted_manifests += 1
                        except OSError:
                            failed += 1
                    continue

                try:
                    path = self._path_for_object_key(
                        object_key,
                        owner_id=UUID(payload["owner_id"]),
                        lecture_id=UUID(payload["lecture_id"]),
                    )
                    if path.exists():
                        if path.is_symlink():
                            failed += 1
                            continue
                        try:
                            self.delete_object(
                                object_key,
                                owner_id=UUID(payload["owner_id"]),
                                lecture_id=UUID(payload["lecture_id"]),
                            )
                        except OSError:
                            failed += 1
                            continue
                        deleted_files += 1
                        deleted_in_manifest_batch += 1
                    # else: file already deleted by earlier processing; skip silently
                except (AudioStorageError, ValueError):
                    failed += 1
                    continue
                try:
                    manifest_path.unlink(missing_ok=True)
                    deleted_manifests += 1
                except OSError:
                    failed += 1
                    _LOGGER.debug(
                        "manifest removal failed: %s",
                        manifest_path,
                        extra={"object_key": object_key},
                    )
            if deleted_in_manifest_batch > 0:
                batches += 1
            else:
                # No deletions from this window; do not consume a batch slot.
                # Leave manifests for the next iteration if they still exist.
                if not manifests:
                    break  # Manifest queue exhausted; move to direct_orphans
                # Otherwise, re-queue remaining manifests for retry.
                manifests = window + manifests
                break  # Stop manifest processing; let direct_orphans use the batch

        # Process direct orphan files in remaining batches.
        # Only files that reach the physical deletion step consume batch capacity.
        # Referenced files, files inside the grace period, and already-deleted
        # files are skipped without counting against ``batch_size``, so the
        # bounded batch budget is spent on eligible deletion work rather than on
        # scanning. Failed deletion attempts do consume a batch slot so repeated
        # failures cannot cause unbounded retries.
        while batches < max_batches and direct_orphans:
            deleted_in_batch = 0
            while deleted_in_batch < batch_size and direct_orphans:
                filepath, object_key = direct_orphans.pop(0)
                # Skip files already deleted by earlier manifest processing.
                if not filepath.exists():
                    continue
                try:
                    recorded_at = datetime.fromtimestamp(
                        os.path.getmtime(filepath), tz=timezone.utc
                    )
                except (OSError, ValueError):
                    failed += 1
                    continue
                age = (now - recorded_at).total_seconds()
                if age < grace_seconds:
                    skipped_referenced += 1  # recent file; kept for future runs
                    continue  # Within grace period; keep for future runs
                try:
                    referenced = is_referenced(object_key)
                except AudioStorageError:
                    # Database failure; propagate so the caller knows cleanup
                    # did not complete. Files are preserved because no deletion
                    # was attempted.
                    raise
                except OSError:
                    # Database session was invalidated by a concurrent rollback or
                    # connection error. Treat as a transient failure and retry later.
                    failed += 1
                    continue
                if referenced:
                    skipped_referenced += 1
                    continue
                try:
                    if filepath.is_symlink():
                        failed += 1
                        continue
                    key_parts = object_key.split("/")
                    _owner_id = UUID(key_parts[1])
                    _lecture_id = UUID(key_parts[3])
                    self.delete_object(
                        object_key,
                        owner_id=_owner_id,
                        lecture_id=_lecture_id,
                    )
                except (OSError, AudioStorageError, ValueError):
                    failed += 1
                    continue
                deleted_files += 1
                deleted_in_batch += 1
            batches += 1
            if deleted_in_batch == batch_size:
                _work_remaining = True  # Deletion limit reached; more work may exist
            if deleted_in_batch == 0 and not direct_orphans:
                break  # No more eligible work remains
            if not direct_orphans:
                break  # Queue exhausted; all scanned files processed
            # Batch budget exhausted but queue still has entries.
            _work_remaining = True

        if manifests or direct_orphans or _work_remaining:
            limited = True
        return AudioCleanupResult(
            deleted_files=deleted_files,
            deleted_manifests=deleted_manifests,
            skipped_referenced=skipped_referenced,
            failed=failed,
            limited=limited,
        )




def get_audio_storage(settings: Settings) -> AudioStorage:
    return LocalAudioStorage(settings)


def stage_object_deletions(
    db: Session,
    owner_id: UUID,
    lecture_id: UUID,
    storage: AudioStorage,
) -> list[str]:
    """Stage deletion intents for a lecture's audio file.

    Returns the manifest IDs that were recorded. Callers must commit the
    database deletion before calling ``finalize_deleted_objects``.
    """
    if not isinstance(storage, LocalAudioStorage):
        return []

    from app.models import Lecture

    lecture = db.get(Lecture, lecture_id)
    if lecture is None or lecture.audio_object_key is None:
        return []

    object_key = lecture.audio_object_key
    return [storage.record_deletion_intent(
        object_key,
        owner_id=owner_id,
        lecture_id=lecture_id,
        reason="lecture_deleted",
    )]


def finalize_deleted_objects(storage: AudioStorage) -> AudioCleanupResult:
    """Finalize staged deletions: delete files whose intents are mature.

    Database deletions must be committed *before* calling this function.
    """
    if not isinstance(storage, LocalAudioStorage):
        return AudioCleanupResult()

    def _never_referenced(_: str) -> bool:
        return False

    return storage.cleanup_orphaned_files(
        _never_referenced,
        grace_seconds=0,
        batch_size=storage.settings.storage_cleanup_batch_size
        if hasattr(storage.settings, "storage_cleanup_batch_size")
        else 200,
        max_batches=storage.settings.storage_cleanup_max_batches
        if hasattr(storage.settings, "storage_cleanup_max_batches")
        else 10,
    )


def inspect_audio_media(
    path: Path,
    extension: str,
    *,
    timeout_seconds: float = 15.0,
) -> AudioMediaInspection:
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise AudioInspectionUnavailable

    try:
        result = run_media_subprocess(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=format_name,duration:stream=codec_type,duration",
                "-of",
                "json",
                str(path),
            ],
            timeout_seconds=timeout_seconds,
        )
    except MediaSubprocessError:
        raise AudioInspectionUnavailable from None

    if result.returncode != 0:
        raise InvalidAudioFile
    try:
        payload = json.loads(result.stdout)
        streams = payload.get("streams", [])
        format_names = set(
            payload.get("format", {}).get("format_name", "").split(",")
        )
    except (AttributeError, json.JSONDecodeError, TypeError):
        raise InvalidAudioFile from None

    if not isinstance(streams, list):
        raise InvalidAudioFile
    audio_streams = [
        stream
        for stream in streams
        if isinstance(stream, dict) and stream.get("codec_type") == "audio"
    ]
    if not audio_streams or any(
        isinstance(stream, dict) and stream.get("codec_type") == "video"
        for stream in streams
    ):
        raise InvalidAudioFile
    if not (format_names & _FFPROBE_FORMATS[extension]):
        raise InvalidAudioFile

    durations = [
        value
        for stream in audio_streams
        if (value := _parse_duration(stream.get("duration"))) is not None
    ]
    format_duration = _parse_duration(payload.get("format", {}).get("duration"))
    if format_duration is not None:
        durations.append(format_duration)
    if not durations:
        return AudioMediaInspection(duration_seconds=None)
    duration = max(durations)
    if duration <= 0:
        raise InvalidAudioFile
    return AudioMediaInspection(duration_seconds=duration)


def _validate_upload_metadata(
    filename: str,
    content_type: str,
    settings: Settings,
) -> tuple[str, str]:
    extension = Path(filename.replace("\\", "/")).suffix.lower()
    if extension not in settings.allowed_audio_extensions:
        raise UnsupportedAudioFormat
    supplied_type = content_type.split(";", 1)[0].strip().lower()
    if supplied_type not in settings.allowed_audio_content_types:
        raise UnsupportedAudioFormat
    if supplied_type not in _EXTENSION_CONTENT_TYPES[extension]:
        raise AudioExtensionContentTypeMismatch
    return extension, _CANONICAL_CONTENT_TYPES[extension]


def _has_audio_signature(extension: str, header: bytes, file_size: int) -> bool:
    if extension == ".mp3":
        if file_size <= 10:
            return False
        if header.startswith(b"ID3") and len(header) >= 10:
            tag_size_bytes = header[6:10]
            if any(byte & 0x80 for byte in tag_size_bytes):
                return False
            tag_size = (
                (tag_size_bytes[0] << 21)
                | (tag_size_bytes[1] << 14)
                | (tag_size_bytes[2] << 7)
                | tag_size_bytes[3]
            )
            if 10 + tag_size >= file_size:
                return False
            frame_offset = 10 + tag_size
            if frame_offset + 4 <= len(header):
                if _is_mpeg_audio_frame(header[frame_offset : frame_offset + 4]):
                    return True
                return any(
                    _is_mpeg_audio_frame(header[index : index + 4])
                    for index in range(frame_offset + 1, min(len(header) - 3, frame_offset + 4096))
                )
            return True
        return _is_mpeg_audio_frame(header[:4])

    if extension == ".wav":
        if len(header) < 44 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
            return False
        riff_size = int.from_bytes(header[4:8], "little")
        return riff_size >= 36 and riff_size + 8 <= file_size

    if extension == ".m4a":
        if len(header) < 16 or header[4:8] != b"ftyp":
            return False
        box_size = int.from_bytes(header[:4], "big")
        major_brand = header[8:12]
        return (
            16 <= box_size <= file_size
            and major_brand
            in {b"M4A ", b"M4B ", b"isom", b"iso2", b"mp41", b"mp42"}
        )

    if extension == ".webm":
        return file_size > 32 and header.startswith(b"\x1a\x45\xdf\xa3")

    return False


def _is_mpeg_audio_frame(header: bytes) -> bool:
    if len(header) < 4 or header[0] != 0xFF or header[1] & 0xE0 != 0xE0:
        return False
    version = (header[1] >> 3) & 0x03
    layer = (header[1] >> 1) & 0x03
    bitrate_index = (header[2] >> 4) & 0x0F
    sample_rate_index = (header[2] >> 2) & 0x03
    return (
        version != 0x01
        and layer != 0
        and bitrate_index not in {0, 0x0F}
        and sample_rate_index != 0x03
    )


def _parse_duration(value: object) -> float | None:
    if value is None:
        return None
    try:
        duration = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(duration):
        raise InvalidAudioFile
    return duration
