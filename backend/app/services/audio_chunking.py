from contextlib import contextmanager
from dataclasses import dataclass
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Generator

from app.config import Settings
from app.services.media_subprocess import MediaSubprocessError, run_media_subprocess
from app.services.transcription import (
    TranscriptionAudioMetadata,
    TranscriptionEmptyResult,
    TranscriptionPreparationError,
    TranscriptionResult,
    TranscriptionSegment,
)

CHUNK_DURATION_SECONDS = 300.0
CHUNK_OVERLAP_SECONDS = 1.0
CHUNK_AUDIO_BITRATE = "48k"
CLOUDFLARE_MAX_AUDIO_BYTES = 5_500_000
_WORD_PATTERN = re.compile(r"\w+", re.UNICODE)


@dataclass(frozen=True)
class AudioChunk:
    path: Path
    index: int
    start_seconds: float
    duration_seconds: float
    size_bytes: int


@contextmanager
def prepare_audio_chunks(
    audio_file: Path,
    *,
    audio: TranscriptionAudioMetadata,
    settings: Settings,
    provider: str,
) -> Generator[tuple[AudioChunk, ...], None, None]:
    if provider == "groq":
        maximum_bytes = 25_000_000
    elif provider == "cloudflare":
        maximum_bytes = CLOUDFLARE_MAX_AUDIO_BYTES
    else:
        raise ValueError("unsupported transcription provider")

    try:
        file_size = audio_file.stat().st_size
    except OSError:
        raise TranscriptionPreparationError from None
    if file_size <= 0:
        raise TranscriptionPreparationError
    if file_size <= maximum_bytes:
        duration = audio.duration_seconds
        if duration is None or duration <= 0:
            duration = _probe_duration(
                audio_file,
                timeout_seconds=settings.media_probe_timeout_seconds,
            )
        yield (
            AudioChunk(
                path=audio_file,
                index=0,
                start_seconds=0.0,
                duration_seconds=duration,
                size_bytes=file_size,
            ),
        )
        return

    if not audio_file.is_file() or audio_file.is_symlink():
        raise TranscriptionPreparationError
    duration = _probe_duration(
        audio_file,
        timeout_seconds=settings.media_probe_timeout_seconds,
    )
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise TranscriptionPreparationError

    private_directory = _private_work_directory(settings.audio_upload_dir)
    try:
        with tempfile.TemporaryDirectory(
            prefix="transcription-",
            dir=private_directory,
        ) as temporary_directory:
            temporary_root = Path(temporary_directory)
            os.chmod(temporary_root, 0o700)
            chunks = _create_chunks(
                ffmpeg,
                audio_file,
                temporary_root,
                duration,
                maximum_bytes,
                timeout_seconds=settings.media_chunk_timeout_seconds,
            )
            yield chunks
    except TranscriptionPreparationError:
        raise
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError):
        raise TranscriptionPreparationError from None


def merge_chunk_results(
    results: list[tuple[AudioChunk, TranscriptionResult]],
    *,
    duration_seconds: float,
) -> TranscriptionResult:
    if not results:
        raise TranscriptionPreparationError
    if len(results) == 1:
        chunk_result = results[0][1]
        return TranscriptionResult(
            text=chunk_result.text,
            language=chunk_result.language,
            segments=chunk_result.segments,
            provider=chunk_result.provider,
            model=chunk_result.model,
            provider_request_id=chunk_result.provider_request_id,
            duration_seconds=duration_seconds,
            provider_metadata={
                **chunk_result.provider_metadata,
                "chunk_count": 1,
            },
        )

    combined_text = ""
    combined_segments: list[TranscriptionSegment] = []
    language: str | None = None
    provider: str | None = None
    model: str | None = None
    first_request_id: str | None = None
    for chunk, result in results:
        if language is None:
            language = result.language
        if provider is None:
            provider = result.provider
        if model is None:
            model = result.model
        if first_request_id is None:
            first_request_id = result.provider_request_id
        combined_text = _merge_text(combined_text, result.text)
        for segment in result.segments:
            if chunk.index > 0 and segment.start_seconds < CHUNK_OVERLAP_SECONDS:
                continue
            start = chunk.start_seconds + segment.start_seconds
            end = chunk.start_seconds + segment.end_seconds
            if start >= duration_seconds:
                continue
            combined_segments.append(
                TranscriptionSegment(
                    start_seconds=start,
                    end_seconds=min(end, duration_seconds),
                    text=segment.text,
                )
            )
    if provider is None or not combined_text.strip():
        raise TranscriptionEmptyResult
    return TranscriptionResult(
        text=combined_text,
        language=language,
        segments=tuple(combined_segments),
        provider=provider,
        model=model,
        provider_request_id=first_request_id,
        duration_seconds=duration_seconds,
        provider_metadata={"chunk_count": len(results)},
    )


def _create_chunks(
    ffmpeg: str,
    audio_file: Path,
    output_directory: Path,
    duration: float,
    maximum_bytes: int,
    *,
    timeout_seconds: float = 120.0,
) -> tuple[AudioChunk, ...]:
    chunks: list[AudioChunk] = []
    previous_end = 0.0
    index = 0
    while previous_end < duration:
        start = 0.0 if index == 0 else max(0.0, previous_end - CHUNK_OVERLAP_SECONDS)
        end = min(duration, start + CHUNK_DURATION_SECONDS)
        if end <= start:
            raise TranscriptionPreparationError
        destination = output_directory / f"{index:05d}.mp3"
        command = [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(audio_file),
            "-ss",
            f"{start:.3f}",
            "-t",
            f"{end - start:.3f}",
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "libmp3lame",
            "-b:a",
            CHUNK_AUDIO_BITRATE,
            "-f",
            "mp3",
            str(destination),
        ]
        try:
            result = run_media_subprocess(
                command,
                timeout_seconds=timeout_seconds,
            )
        except MediaSubprocessError:
            raise TranscriptionPreparationError from None
        if result.returncode != 0:
            raise TranscriptionPreparationError
        try:
            size_bytes = destination.stat().st_size
        except OSError:
            raise TranscriptionPreparationError from None
        if size_bytes <= 0 or size_bytes > maximum_bytes:
            raise TranscriptionPreparationError
        chunks.append(
            AudioChunk(
                path=destination,
                index=index,
                start_seconds=start,
                duration_seconds=end - start,
                size_bytes=size_bytes,
            )
        )
        previous_end = end
        index += 1
    return tuple(chunks)


def _probe_duration(
    audio_file: Path,
    *,
    timeout_seconds: float = 15.0,
) -> float:
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise TranscriptionPreparationError
    try:
        result = run_media_subprocess(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(audio_file),
            ],
            timeout_seconds=timeout_seconds,
        )
        duration = float(result.stdout.strip()) if result.returncode == 0 else 0.0
    except (MediaSubprocessError, ValueError):
        raise TranscriptionPreparationError from None
    if not math.isfinite(duration) or duration <= 0:
        raise TranscriptionPreparationError
    return duration


def _private_work_directory(storage_root: Path) -> Path:
    try:
        root = storage_root.resolve()
        if storage_root.is_symlink():
            raise TranscriptionPreparationError
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        work_directory = root / ".transcription-work"
        if work_directory.is_symlink():
            raise TranscriptionPreparationError
        work_directory.mkdir(mode=0o700, exist_ok=True)
        work_directory.chmod(0o700)
        work_directory.resolve().relative_to(root)
    except TranscriptionPreparationError:
        raise
    except (OSError, RuntimeError, ValueError):
        raise TranscriptionPreparationError from None
    return work_directory


def _merge_text(previous: str, current: str) -> str:
    if not previous:
        return current.strip()
    if not current:
        return previous
    previous_words = list(_WORD_PATTERN.finditer(previous))
    current_words = list(_WORD_PATTERN.finditer(current))
    maximum_overlap = min(40, len(previous_words), len(current_words))
    overlap = 0
    for candidate in range(maximum_overlap, 0, -1):
        previous_suffix = [
            word.group().casefold()
            for word in previous_words[-candidate:]
        ]
        current_prefix = [
            word.group().casefold()
            for word in current_words[:candidate]
        ]
        if previous_suffix == current_prefix:
            overlap = candidate
            break
    if overlap == 0:
        separator = "" if previous[-1:].isspace() or current[:1].isspace() else " "
        return previous.rstrip() + separator + current.lstrip()
    current_tail = current[current_words[overlap - 1].end():].lstrip()
    if not current_tail:
        return previous
    if (
        previous.rstrip()[-1:] == current_tail[:1]
        and current_tail[:1] in ".,!?;:"
    ):
        current_tail = current_tail[1:].lstrip()
        if not current_tail:
            return previous
    separator = "" if current_tail[0] in ",.!?;:)]}»”’" else " "
    return previous.rstrip() + separator + current_tail
