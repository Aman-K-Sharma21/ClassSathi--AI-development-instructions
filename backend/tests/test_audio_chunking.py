from pathlib import Path
from types import SimpleNamespace

from app.config import Settings
from app.services.audio_chunking import (
    AudioChunk,
    CHUNK_OVERLAP_SECONDS,
    merge_chunk_results,
    prepare_audio_chunks,
)
from app.services.transcription import (
    TranscriptionAudioMetadata,
    TranscriptionResult,
    TranscriptionSegment,
)


def test_large_audio_is_chunked_in_private_storage_and_cleaned_up(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source = tmp_path / "large.wav"
    with source.open("wb") as audio:
        audio.truncate(25_000_001)
    settings = Settings(
        _env_file=None,
        environment="test",
        audio_upload_dir=tmp_path / "private-audio",
    )
    output_paths: list[Path] = []

    def run(command, **_kwargs):
        del _kwargs
        output = Path(command[-1])
        output.write_bytes(b"encoded chunk")
        output_paths.append(output)
        return SimpleNamespace(returncode=0)

    def probe_duration(_path: Path, **_kwargs: object) -> float:
        del _path
        return 602.0

    def find_executable(_name: str) -> str:
        del _name
        return "ffmpeg"

    monkeypatch.setattr("app.services.audio_chunking._probe_duration", probe_duration)
    monkeypatch.setattr("app.services.audio_chunking.shutil.which", find_executable)
    monkeypatch.setattr("app.services.audio_chunking.subprocess.run", run)

    with prepare_audio_chunks(
        source,
        audio=TranscriptionAudioMetadata(
            display_name="lecture-audio.wav",
            content_type="audio/wav",
            size_bytes=25_000_001,
            duration_seconds=603,
        ),
        settings=settings,
        provider="groq",
    ) as chunks:
        assert len(chunks) == 3
        assert chunks[0].start_seconds == 0
        assert chunks[1].start_seconds == 299
        assert chunks[2].start_seconds == 598
        assert all(chunk.size_bytes < 25_000_000 for chunk in chunks)
        assert all(chunk.path.parent != source.parent for chunk in chunks)
        assert all(chunk.path.is_file() for chunk in chunks)

    assert output_paths
    assert all(not output_path.exists() for output_path in output_paths)


def test_chunk_merge_removes_boundary_overlap_and_offsets_timestamps() -> None:
    first = TranscriptionResult(
        text="We learn hello world.",
        language="en",
        segments=(TranscriptionSegment(0, 300, "We learn hello world."),),
        provider="groq",
        model="whisper-large-v3-turbo",
    )
    second = TranscriptionResult(
        text="hello world. Again.",
        language="en",
        segments=(
            TranscriptionSegment(0.5, 1.0, "hello world."),
            TranscriptionSegment(1.2, 2.0, "Again."),
        ),
        provider="groq",
        model="whisper-large-v3-turbo",
    )
    results = merge_chunk_results(
        [
            (
                AudioChunk(Path("first.mp3"), 0, 0.0, 300.0, 1),
                first,
            ),
            (
                AudioChunk(
                    Path("second.mp3"),
                    1,
                    300 - CHUNK_OVERLAP_SECONDS,
                    6.0,
                    1,
                ),
                second,
            ),
        ],
        duration_seconds=305,
    )

    assert results.text == "We learn hello world. Again."
    assert results.provider == "groq"
    assert results.provider_metadata["chunk_count"] == 2
    assert len(results.segments) == 2
    assert results.segments[1].start_seconds == 300.2
