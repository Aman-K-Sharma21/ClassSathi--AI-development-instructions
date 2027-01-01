from pathlib import Path
from types import SimpleNamespace
import json
import os
import subprocess

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.services import audio_chunking, file_service
from app.services.media_subprocess import (
    MEDIA_SUBPROCESS_ENV_ALLOWLIST,
    MediaSubprocessError,
    MediaSubprocessTimeout,
    build_media_subprocess_env,
    run_media_subprocess,
)
from app.services.transcription import (
    TranscriptionAudioMetadata,
    TranscriptionPreparationError,
)

DUMMY_SECRETS = {
    "DATABASE_URL": "dummy-database-url-not-real",
    "DB_PASSWORD": "dummy-db-password-not-real",
    "JWT_SECRET_KEY": "dummy-jwt-secret-not-real",
    "GROQ_API_KEY": "dummy-groq-key-not-real",
    "CLOUDFLARE_API_TOKEN": "dummy-cloudflare-token-not-real",
    "SOME_UNRELATED_SETTING": "dummy-setting-not-real",
}


def set_dummy_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in DUMMY_SECRETS.items():
        monkeypatch.setenv(name, value)


def test_media_subprocess_environment_uses_strict_allowlist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_dummy_secrets(monkeypatch)
    parent_before = dict(
        (name, os.environ[name]) for name in DUMMY_SECRETS
    )

    restricted = build_media_subprocess_env()

    assert restricted
    assert set(restricted).issubset(MEDIA_SUBPROCESS_ENV_ALLOWLIST)
    assert all(secret not in restricted for secret in DUMMY_SECRETS)
    assert all(
        os.environ[name] == value for name, value in parent_before.items()
    )


def test_media_subprocess_environment_handles_windows_runtime_variables() -> None:
    source = {
        "Path": "C:\\ffmpeg\\bin;C:\\Windows\\System32",
        "SystemRoot": "C:\\Windows",
        "windir": "C:\\Windows",
        "SystemDrive": "C:",
        "PATHEXT": ".EXE;.CMD",
        "TEMP": "C:\\Temp",
        "TMP": "C:\\Temp",
        "DATABASE_URL": "dummy-windows-secret",
        "LD_PRELOAD": "dummy-preload",
    }

    restricted = build_media_subprocess_env(source)

    assert restricted["PATH"] == "C:\\ffmpeg\\bin;C:\\Windows\\System32"
    assert restricted["SYSTEMROOT"] == "C:\\Windows"
    assert restricted["WINDIR"] == "C:\\Windows"
    assert restricted["SYSTEMDRIVE"] == "C:"
    assert restricted["PATHEXT"] == ".EXE;.CMD"
    assert restricted["TEMP"] == "C:\\Temp"
    assert restricted["TMP"] == "C:\\Temp"
    assert "DATABASE_URL" not in restricted
    assert "LD_PRELOAD" not in restricted


def test_media_subprocess_environment_handles_linux_runtime_variables() -> None:
    source = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "TMPDIR": "/tmp",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "HOME": "/home/service",
        "DB_PASSWORD": "dummy-linux-db-secret",
        "JWT_SECRET_KEY": "dummy-linux-jwt-secret",
    }

    restricted = build_media_subprocess_env(source)

    assert restricted["PATH"] == "/usr/local/bin:/usr/bin:/bin"
    assert restricted["TMPDIR"] == "/tmp"
    assert restricted["LANG"] == "C.UTF-8"
    assert restricted["LC_ALL"] == "C.UTF-8"
    assert restricted["TZ"] == "UTC"
    assert "HOME" not in restricted
    assert "DB_PASSWORD" not in restricted
    assert "JWT_SECRET_KEY" not in restricted


def test_run_media_subprocess_uses_argument_list_and_disables_shell(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_dummy_secrets(monkeypatch)
    audio_path = tmp_path / "-sample.mp3"
    captured: dict[str, object] = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("app.services.media_subprocess.subprocess.run", fake_run)

    result = run_media_subprocess(
        ["ffprobe", "-v", "error", str(audio_path)],
        timeout_seconds=4.5,
    )

    assert result.returncode == 0
    assert captured["command"] == ["ffprobe", "-v", "error", str(audio_path)]
    assert captured["shell"] is False
    assert captured["timeout"] == 4.5
    environment = captured["env"]
    assert isinstance(environment, dict)
    assert set(environment).issubset(MEDIA_SUBPROCESS_ENV_ALLOWLIST)
    assert all(secret not in environment for secret in DUMMY_SECRETS)

    with pytest.raises(MediaSubprocessError):
        run_media_subprocess("ffprobe input.mp3", timeout_seconds=1)


def test_ffprobe_inspection_receives_restricted_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_dummy_secrets(monkeypatch)
    audio_path = tmp_path / "lecture.mp3"
    audio_path.write_bytes(b"dummy-audio")
    captured: dict[str, object] = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        kwargs["stdout"].write(
            json.dumps(
                {
                    "format": {"format_name": "mp3", "duration": "12.5"},
                    "streams": [{"codec_type": "audio", "duration": "12.5"}],
                }
            ).encode()
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(file_service.shutil, "which", lambda name: "ffprobe")
    monkeypatch.setattr("app.services.media_subprocess.subprocess.run", fake_run)

    inspection = file_service.inspect_audio_media(
        audio_path,
        ".mp3",
        timeout_seconds=7,
    )

    assert inspection.duration_seconds == 12.5
    assert captured["command"][0] == "ffprobe"
    assert captured["command"][-1] == str(audio_path)
    assert captured["shell"] is False
    assert captured["timeout"] == 7
    environment = captured["env"]
    assert isinstance(environment, dict)
    assert set(environment).issubset(MEDIA_SUBPROCESS_ENV_ALLOWLIST)
    assert all(secret not in environment for secret in DUMMY_SECRETS)


def test_audio_chunk_probe_receives_restricted_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_dummy_secrets(monkeypatch)
    audio_path = tmp_path / "large.wav"
    audio_path.write_bytes(b"dummy-audio")
    captured: dict[str, object] = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        kwargs["stdout"].write(b"602.5\n")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(audio_chunking.shutil, "which", lambda name: "ffprobe")
    monkeypatch.setattr("app.services.media_subprocess.subprocess.run", fake_run)

    duration = audio_chunking._probe_duration(audio_path, timeout_seconds=6)

    assert duration == 602.5
    assert captured["command"][0] == "ffprobe"
    assert captured["command"][-1] == str(audio_path)
    assert captured["shell"] is False
    assert captured["timeout"] == 6
    environment = captured["env"]
    assert isinstance(environment, dict)
    assert set(environment).issubset(MEDIA_SUBPROCESS_ENV_ALLOWLIST)
    assert all(secret not in environment for secret in DUMMY_SECRETS)


def test_ffmpeg_chunking_receives_restricted_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "large.wav"
    with source.open("wb") as audio:
        audio.truncate(25_000_001)
    settings = Settings(
        _env_file=None,
        environment="test",
        audio_upload_dir=tmp_path / "private-audio",
        media_probe_timeout_seconds=7,
        media_chunk_timeout_seconds=99,
    )
    set_dummy_secrets(monkeypatch)
    captured: list[tuple[list[str], dict[str, object]]] = []

    def fake_run(command, **kwargs):
        captured.append((command, kwargs))
        output = Path(command[-1])
        output.write_bytes(b"encoded chunk")
        return SimpleNamespace(returncode=0)

    def probe_duration(_path: Path, **_kwargs) -> float:
        del _path, _kwargs
        return 602.0

    monkeypatch.setattr(audio_chunking, "_probe_duration", probe_duration)
    monkeypatch.setattr(audio_chunking.shutil, "which", lambda name: "ffmpeg")
    monkeypatch.setattr("app.services.media_subprocess.subprocess.run", fake_run)

    with audio_chunking.prepare_audio_chunks(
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

    assert len(captured) == 3
    for command, kwargs in captured:
        assert isinstance(command, list)
        assert command[0] == "ffmpeg"
        assert str(source) in command
        assert kwargs["shell"] is False
        assert kwargs["timeout"] == 99
        environment = kwargs["env"]
        assert isinstance(environment, dict)
        assert set(environment).issubset(MEDIA_SUBPROCESS_ENV_ALLOWLIST)
        assert all(secret not in environment for secret in DUMMY_SECRETS)


def test_media_subprocess_timeouts_are_mapped_safely(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "large.wav"
    with source.open("wb") as audio:
        audio.truncate(25_000_001)
    settings = Settings(
        _env_file=None,
        environment="test",
        audio_upload_dir=tmp_path / "private-audio",
        media_chunk_timeout_seconds=1,
    )
    set_dummy_secrets(monkeypatch)

    def timeout_run(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs.get("timeout"))

    monkeypatch.setattr("app.services.media_subprocess.subprocess.run", timeout_run)

    with pytest.raises(MediaSubprocessTimeout) as helper_error:
        run_media_subprocess(["ffprobe", "lecture.mp3"], timeout_seconds=1)
    assert helper_error.value.__cause__ is None
    assert not any(secret in str(helper_error.value) for secret in DUMMY_SECRETS)

    monkeypatch.setattr(file_service.shutil, "which", lambda name: "ffprobe")
    with pytest.raises(file_service.AudioInspectionUnavailable):
        file_service.inspect_audio_media(tmp_path / "lecture.mp3", ".mp3")

    with pytest.raises(TranscriptionPreparationError):
        audio_chunking._probe_duration(source)

    def probe_duration(_path: Path, **_kwargs) -> float:
        del _path, _kwargs
        return 602.0

    monkeypatch.setattr(audio_chunking, "_probe_duration", probe_duration)
    monkeypatch.setattr(audio_chunking.shutil, "which", lambda name: "ffmpeg")
    with pytest.raises(TranscriptionPreparationError):
        with audio_chunking.prepare_audio_chunks(
            source,
            audio=TranscriptionAudioMetadata(
                display_name="lecture-audio.wav",
                content_type="audio/wav",
                size_bytes=25_000_001,
                duration_seconds=603,
            ),
            settings=settings,
            provider="groq",
        ):
            pass


def test_media_timeout_settings_have_bounded_defaults() -> None:
    settings = Settings(_env_file=None, environment="test")

    assert settings.media_probe_timeout_seconds == 15
    assert settings.media_chunk_timeout_seconds == 120
    with pytest.raises(ValidationError):
        Settings(_env_file=None, environment="test", media_probe_timeout_seconds=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, environment="test", media_chunk_timeout_seconds=0)
