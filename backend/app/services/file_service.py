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
from typing import BinaryIO, Protocol
from uuid import UUID, uuid4

from app.config import Settings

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
                allow_temporary=True,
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


def get_audio_storage(settings: Settings) -> AudioStorage:
    return LocalAudioStorage(settings)


def inspect_audio_media(
    path: Path,
    extension: str,
) -> AudioMediaInspection:
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise AudioInspectionUnavailable

    try:
        result = subprocess.run(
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
            capture_output=True,
            check=False,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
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
