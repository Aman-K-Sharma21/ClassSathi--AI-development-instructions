from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import os
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4
import wave

from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import APP_DIRECTORY, Settings
from app.core.dependencies import get_audio_storage as api_audio_storage
from app.core.security import create_access_token
from app.database import Base
from app.models import Lecture, Subject, User
from app.services import file_service
from app.workers import lecture_processor
from app.services.file_service import (
    AudioStorageError,
    LocalAudioStorage,
    get_audio_storage,
)
from app.services.storage_cleanup import cleanup_orphaned_audio_files

TEST_JWT_SECRET = "auth-test-secret-that-is-long-enough-and-not-a-placeholder"
RATE_LIMIT_SECRET = "k" * 48


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "cors_allow_origins": ["http://localhost:5173"],
        "audio_upload_dir": tmp_path / "private-audio",
        "jwt_secret_key": TEST_JWT_SECRET,
        "jwt_issuer": "classsathi-test",
        "jwt_audience": "classsathi-test-api",
    }
    values.update(overrides)
    return Settings(**values)


def production_values(tmp_path: Path) -> dict[str, object]:
    return {
        "_env_file": None,
        "environment": "production",
        "cookie_secure": True,
        "cors_allow_origins": ["https://classsathi.example"],
        "rate_limit_hmac_secret": RATE_LIMIT_SECRET,
        "jwt_secret_key": "auth-test-secret-that-is-long-enough-and-not-a-placeholder",
        "email_backend": "smtp",
        "email_smtp_host": "smtp.example.com",
        "email_smtp_starttls": True,
        "email_from_address": "no-reply@example.com",
        "password_reset_url_base": "https://classsathi.example/reset-password",
    }


def wav_bytes(seconds: float = 0.25) -> bytes:
    buffer = BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(8000)
        writer.writeframes(b"\x00\x00" * int(8000 * seconds))
    return buffer.getvalue()


def set_mtime(path: Path, when: datetime) -> None:
    timestamp = when.timestamp()
    os.utime(path, (timestamp, timestamp))


# ----------------------------------------------------------------------
# Storage root configuration and validation


def test_production_requires_explicit_audio_storage_outside_application_directory(
    tmp_path: Path,
) -> None:
    base = production_values(tmp_path)
    with pytest.raises(ValidationError, match="explicit audio storage directory"):
        Settings(**base)
    with pytest.raises(ValidationError, match="outside the application directory"):
        Settings(**base, audio_upload_dir="uploads")
    with pytest.raises(ValidationError, match="outside the application directory"):
        Settings(**base, audio_upload_dir=APP_DIRECTORY / "uploads")

    configured = tmp_path / "private-audio"
    production = Settings(**base, audio_upload_dir=configured)
    assert production.audio_upload_dir == configured.resolve()
    assert not production.audio_upload_dir.is_relative_to(APP_DIRECTORY)


def test_development_keeps_existing_local_upload_default() -> None:
    settings = Settings(_env_file=None)
    assert settings.audio_upload_dir == (APP_DIRECTORY / "uploads").resolve()
    assert settings.storage_orphan_grace_seconds == 86400
    assert settings.storage_cleanup_batch_size == 200
    assert settings.storage_cleanup_max_batches == 10


def test_api_and_worker_resolve_the_same_storage_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(tmp_path)
    expected_root = (tmp_path / "private-audio").resolve()

    api_storage = api_audio_storage(settings=settings)
    worker_storage = get_audio_storage(settings)
    assert isinstance(api_storage, LocalAudioStorage)
    assert isinstance(worker_storage, LocalAudioStorage)
    assert api_storage.root == expected_root
    assert worker_storage.root == expected_root

    captured: list[Settings] = []

    def capture_storage(active_settings: Settings) -> LocalAudioStorage:
        captured.append(active_settings)
        return LocalAudioStorage(active_settings)

    monkeypatch.setattr(lecture_processor, "get_audio_storage", capture_storage)
    stop_event = Event()
    stop_event.set()
    lecture_processor.run_worker(settings=settings, stop_event=stop_event, verify_dependencies=False)
    assert captured == [settings]
    assert LocalAudioStorage(captured[0]).root == expected_root


# ----------------------------------------------------------------------
# Safe filenames, traversal, symlinks and permissions


def test_storage_uses_server_generated_private_filenames(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    owner_id, lecture_id = uuid4(), uuid4()

    stored = storage.store_upload(
        BytesIO(wav_bytes()),
        filename="../../evil name.WAV",
        content_type="audio/wav",
        owner_id=owner_id,
        lecture_id=lecture_id,
    )

    prefix = f"users/{owner_id.hex}/lectures/{lecture_id.hex}/"
    assert stored.object_key.startswith(prefix)
    filename = stored.object_key[len(prefix):]
    assert len(filename) == 36 and filename.endswith(".wav")
    int(filename[:32], 16)
    assert "evil" not in stored.object_key
    assert ".." not in stored.object_key
    assert stored.display_name == "lecture-audio.wav"
    path = storage.get_authorized_file_reference(
        stored.object_key, owner_id=owner_id, lecture_id=lecture_id
    )
    assert path.is_relative_to(storage.root)


def test_path_traversal_and_foreign_object_keys_are_rejected(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    owner_id, lecture_id = uuid4(), uuid4()
    filename = f"{uuid4().hex}.wav"
    valid_key = f"users/{owner_id.hex}/lectures/{lecture_id.hex}/{filename}"
    target = storage.root.joinpath(*valid_key.split("/"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"data")

    assert storage.get_authorized_file_reference(
        valid_key, owner_id=owner_id, lecture_id=lecture_id
    ) == target.resolve()

    other_owner = uuid4()
    bad_keys = [
        f"users/{other_owner.hex}/lectures/{lecture_id.hex}/{filename}",
        f"users/{owner_id.hex}/lectures/{uuid4().hex}/{filename}",
        f"users/{owner_id.hex}/lectures/{lecture_id.hex}/../{filename}",
        f"users/{owner_id.hex}/lectures/{lecture_id.hex}/..\\{filename}",
        f"users/{owner_id.hex}/lectures/{lecture_id.hex}/C:{filename}",
        f"/users/{owner_id.hex}/lectures/{lecture_id.hex}/{filename}",
        f"users/{owner_id.hex}/lectures/{lecture_id.hex}/script.wav",
        f"users/{owner_id.hex}/lectures/{lecture_id.hex}/{uuid4().hex}.exe",
    ]
    for bad_key in bad_keys:
        with pytest.raises(AudioStorageError):
            storage.get_authorized_file_reference(
                bad_key, owner_id=owner_id, lecture_id=lecture_id
            )
        with pytest.raises(AudioStorageError):
            storage.delete_object(
                bad_key, owner_id=owner_id, lecture_id=lecture_id
            )
        with pytest.raises(AudioStorageError):
            storage.exists(bad_key, owner_id=owner_id, lecture_id=lecture_id)
        with pytest.raises(AudioStorageError):
            storage.record_deletion_intent(
                bad_key,
                owner_id=owner_id,
                lecture_id=lecture_id,
                reason="lecture_deleted",
            )

    temporary_key = (
        f"users/{owner_id.hex}/lectures/{lecture_id.hex}/"
        f".{uuid4().hex}.uploading"
    )
    with pytest.raises(AudioStorageError):
        storage.record_deletion_intent(
            temporary_key,
            owner_id=owner_id,
            lecture_id=lecture_id,
            reason="lecture_deleted",
        )
    assert not _manifest_files(settings)
    assert target.read_bytes() == b"data"


def test_mocked_symlink_checks_reject_escapes_on_every_platform(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    owner_id, lecture_id = uuid4(), uuid4()
    outside = _write_file(tmp_path / "outside.wav", b"outside-data")
    directory = storage.root / "users" / owner_id.hex / "lectures" / lecture_id.hex
    target = _write_file(directory / f"{uuid4().hex}.wav", b"inside-data")
    key = target.relative_to(storage.root).as_posix()
    manifest_directory = storage.root / ".orphaned-audio"

    original_is_symlink = Path.is_symlink
    links = {target.resolve(), manifest_directory.resolve()}

    def fake_is_symlink(self: Path) -> bool:
        return self.resolve() in links or original_is_symlink(self)

    monkeypatch.setattr(Path, "is_symlink", fake_is_symlink)

    with pytest.raises(AudioStorageError):
        storage.get_authorized_file_reference(
            key, owner_id=owner_id, lecture_id=lecture_id
        )
    with pytest.raises(AudioStorageError):
        storage.delete_object(key, owner_id=owner_id, lecture_id=lecture_id)
    with pytest.raises(AudioStorageError):
        storage.exists(key, owner_id=owner_id, lecture_id=lecture_id)
    with pytest.raises(AudioStorageError):
        storage.record_deletion_intent(
            key,
            owner_id=owner_id,
            lecture_id=lecture_id,
            reason="lecture_deleted",
        )
    assert target.read_bytes() == b"inside-data"
    assert outside.read_bytes() == b"outside-data"
    assert not _manifest_files(settings)

    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: self.resolve() == directory.resolve()
        or original_is_symlink(self),
    )
    with pytest.raises(AudioStorageError):
        storage.store_upload(
            BytesIO(wav_bytes()),
            filename="lesson.wav",
            content_type="audio/wav",
            owner_id=owner_id,
            lecture_id=lecture_id,
        )
    assert target.read_bytes() == b"inside-data"


def test_symlink_escapes_are_rejected(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    owner_id, lecture_id = uuid4(), uuid4()
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"outside-data")
    target = (
        storage.root
        / "users"
        / owner_id.hex
        / "lectures"
        / lecture_id.hex
        / f"{uuid4().hex}.wav"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(outside, target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not supported for this test user")

    key = target.relative_to(storage.root).as_posix()
    with pytest.raises(AudioStorageError):
        storage.get_authorized_file_reference(
            key, owner_id=owner_id, lecture_id=lecture_id
        )
    with pytest.raises(AudioStorageError):
        storage.delete_object(key, owner_id=owner_id, lecture_id=lecture_id)
    assert outside.exists()

    linked_lecture = tmp_path / "linked-lectures" / lecture_id.hex
    linked_lecture.mkdir(parents=True)
    linked_root = storage.root / "users" / uuid4().hex / "lectures"
    linked_root.mkdir(parents=True)
    try:
        os.symlink(linked_lecture, linked_root / lecture_id.hex)
    except OSError:
        pytest.skip("cannot create directory symlink for this test user")
    with pytest.raises(AudioStorageError):
        storage.store_upload(
            BytesIO(wav_bytes()),
            filename="lesson.wav",
            content_type="audio/wav",
            owner_id=UUID(hex=linked_root.parent.name),
            lecture_id=lecture_id,
        )
    assert linked_lecture.exists()
    assert not list(linked_lecture.iterdir())


@pytest.mark.skipif(os.name == "nt", reason="POSIX file permissions are not enforced on Windows")
def test_storage_directories_and_files_are_private(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    owner_id, lecture_id = uuid4(), uuid4()
    stored = storage.store_upload(
        BytesIO(wav_bytes()),
        filename="lesson.wav",
        content_type="audio/wav",
        owner_id=owner_id,
        lecture_id=lecture_id,
    )
    path = storage.get_authorized_file_reference(
        stored.object_key, owner_id=owner_id, lecture_id=lecture_id
    )
    assert storage.root.stat().st_mode & 0o777 == 0o700
    assert path.parent.stat().st_mode & 0o777 == 0o700
    assert path.stat().st_mode & 0o777 == 0o600


# ----------------------------------------------------------------------
# Atomic upload and incomplete upload cleanup


def test_failed_upload_leaves_no_partial_or_temporary_file(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    owner_id, lecture_id = uuid4(), uuid4()

    with pytest.raises(file_service.InvalidAudioFile):
        storage.store_upload(
            BytesIO(b"not audio data"),
            filename="lesson.wav",
            content_type="audio/wav",
            owner_id=owner_id,
            lecture_id=lecture_id,
        )

    lecture_directory = (
        storage.root / "users" / owner_id.hex / "lectures" / lecture_id.hex
    )
    assert not lecture_directory.exists() or not list(lecture_directory.iterdir())
    assert not list(storage.root.rglob("*.uploading"))


def test_stale_temporary_uploads_are_cleaned_only_after_grace(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    owner_id, lecture_id = uuid4(), uuid4()
    directory = storage.root / "users" / owner_id.hex / "lectures" / lecture_id.hex
    directory.mkdir(parents=True)
    now = datetime.now(timezone.utc)
    stale = directory / f".{uuid4().hex}.uploading"
    stale.write_bytes(b"partial")
    set_mtime(stale, now - timedelta(days=2))
    fresh = directory / f".{uuid4().hex}.uploading"
    fresh.write_bytes(b"partial")

    result = cleanup_orphaned_audio_files(
        _empty_session(), settings, now=now
    )

    assert result.deleted_files == 1
    assert not stale.exists()
    assert fresh.exists()


def _empty_session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def _referenced_session(lecture_id: UUID, object_key: str) -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    user = User(email="cleanup@example.edu", password_hash="x", display_name="C")
    session.add(user)
    session.flush()
    subject = Subject(user_id=user.id, name="Cleanup")
    session.add(subject)
    session.flush()
    session.add(
        Lecture(
            id=lecture_id,
            subject_id=subject.id,
            title="Referenced lecture",
            audio_object_key=object_key,
            processing_status="failed",
        )
    )
    session.commit()
    return session


# ----------------------------------------------------------------------
# Ownership and cross-user access through the API


def _create_user_and_lecture(
    client: TestClient,
    engine: Engine,
    settings: Settings,
    email: str | None = None,
) -> tuple[User, UUID, dict[str, str]]:
    user = User(
        email=email or f"storage-{uuid4()}@example.edu",
        password_hash="unused-test-password-hash",
        display_name="Storage test user",
    )
    with Session(engine) as db:
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.commit()
        db.refresh(user)
        db.refresh(subject)
    headers = {"Authorization": f"Bearer {create_access_token(user.id, settings)}"}
    response = client.post(
        f"/api/v1/subjects/{subject.id}/lectures",
        headers=headers,
        json={"title": "Private audio lecture"},
    )
    assert response.status_code == 201
    return user, UUID(response.json()["data"]["id"]), headers


def test_cross_user_cannot_access_delete_or_download_audio(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, owner_headers = _create_user_and_lecture(
        auth_client, auth_engine, auth_settings
    )
    _, _, other_headers = _create_user_and_lecture(
        auth_client, auth_engine, auth_settings
    )
    upload = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/audio",
        headers=owner_headers,
        files={"file": ("lesson.wav", wav_bytes(), "audio/wav")},
    )
    assert upload.status_code == 202
    assert "audio_object_key" not in upload.text
    assert str(auth_settings.audio_upload_dir) not in upload.text

    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None and lecture.audio_object_key is not None
        object_key = lecture.audio_object_key
    audio_path = auth_settings.audio_upload_dir.joinpath(*object_key.split("/"))
    assert audio_path.is_file()

    assert auth_client.get(
        f"/api/v1/lectures/{lecture_id}", headers=other_headers
    ).status_code == 404
    assert auth_client.post(
        f"/api/v1/lectures/{lecture_id}/audio",
        headers=other_headers,
        files={"file": ("lesson.wav", wav_bytes(), "audio/wav")},
    ).status_code == 404
    assert auth_client.delete(
        f"/api/v1/lectures/{lecture_id}", headers=other_headers
    ).status_code == 404
    assert audio_path.is_file()

    storage = get_audio_storage(auth_settings)
    other_owner = _create_user_and_lecture(
        auth_client, auth_engine, auth_settings
    )[0]
    with pytest.raises(AudioStorageError):
        storage.get_authorized_file_reference(
            object_key, owner_id=other_owner.id, lecture_id=lecture_id
        )

    assert auth_client.delete(
        f"/api/v1/lectures/{lecture_id}", headers=owner_headers
    ).status_code == 204
    assert not audio_path.exists()
    with Session(auth_engine) as db:
        assert db.get(Lecture, lecture_id) is None
    assert auth_client.delete(
        f"/api/v1/lectures/{lecture_id}", headers=owner_headers
    ).status_code == 404
    assert auth_client.post(
        f"/api/v1/lectures/{lecture_id}/processing/retry",
        headers=owner_headers,
    ).status_code == 404
    public_attempt = auth_client.get(f"/uploads/{object_key}")
    assert public_attempt.status_code == 404
    assert auth_client.get(
        f"/api/v1/lectures/{lecture_id}/audio", headers=owner_headers
    ).status_code in {404, 405}


# ----------------------------------------------------------------------
# Retention, orphan cleanup, grace period and repeated cleanup


def _write_file(path: Path, data: bytes = b"audio") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_orphan_cleanup_keeps_referenced_and_recent_files(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=2)
    owner_id, lecture_id = uuid4(), uuid4()
    directory = storage.root / "users" / owner_id.hex / "lectures" / lecture_id.hex

    referenced = _write_file(directory / f"{uuid4().hex}.wav")
    set_mtime(referenced, old)
    orphan = _write_file(directory / f"{uuid4().hex}.wav")
    set_mtime(orphan, old)
    fresh = _write_file(directory / f"{uuid4().hex}.wav")

    referenced_key = referenced.relative_to(storage.root).as_posix()
    orphan_key = orphan.relative_to(storage.root).as_posix()
    fresh_key = fresh.relative_to(storage.root).as_posix()

    manifest_directory = storage.root / ".orphaned-audio"
    manifest_directory.mkdir(parents=True)
    orphaned_manifest = manifest_directory / f"{uuid4().hex}.json"
    orphaned_manifest.write_text(
        json.dumps(
            {
                "object_key": orphan_key,
                "owner_id": str(owner_id),
                "lecture_id": str(lecture_id),
                "recorded_at": old.isoformat(),
                "reason": "replaced_audio_cleanup_failed",
            }
        ),
        encoding="utf-8",
    )
    set_mtime(orphaned_manifest, old)
    referenced_manifest = manifest_directory / f"{uuid4().hex}.json"
    referenced_manifest.write_text(
        json.dumps(
            {
                "object_key": referenced_key,
                "owner_id": str(owner_id),
                "lecture_id": str(lecture_id),
                "recorded_at": old.isoformat(),
                "reason": "replaced_audio_cleanup_failed",
            }
        ),
        encoding="utf-8",
    )
    set_mtime(referenced_manifest, old)

    with _referenced_session(lecture_id, referenced_key) as db:
        result = cleanup_orphaned_audio_files(
            db,
            settings,
            storage=storage,
            now=now,
        )

        assert result.deleted_files == 1
        assert result.deleted_manifests == 1
        assert result.skipped_referenced >= 2
        assert not orphan.exists()
        assert not orphaned_manifest.exists()
        assert referenced.exists()
        assert referenced_manifest.exists()
        assert fresh.exists()
        assert not fresh_key.endswith(".uploading")

        repeated = cleanup_orphaned_audio_files(
            db,
            settings,
            storage=storage,
            now=now,
        )
        assert repeated.deleted_files == 0
        assert repeated.deleted_manifests == 0
        assert referenced.exists()
        assert fresh.exists()


def test_orphan_cleanup_uses_database_references_and_grace(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=2)
    owner_id, lecture_id = uuid4(), uuid4()
    directory = storage.root / "users" / owner_id.hex / "lectures" / lecture_id.hex
    referenced = _write_file(directory / f"{uuid4().hex}.wav")
    set_mtime(referenced, old)
    orphan = _write_file(directory / f"{uuid4().hex}.wav")
    set_mtime(orphan, old)
    referenced_key = referenced.relative_to(storage.root).as_posix()
    orphan_key = orphan.relative_to(storage.root).as_posix()

    with Session(engine) as db:
        user = User(email="retention@example.edu", password_hash="x", display_name="R")
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name="Retention")
        db.add(subject)
        db.flush()
        db.add(
            Lecture(
                id=lecture_id,
                subject_id=subject.id,
                title="Referenced lecture",
                audio_object_key=referenced_key,
                processing_status="failed",
            )
        )
        db.commit()

        first = cleanup_orphaned_audio_files(db, settings, now=now)
        assert first.deleted_files == 1
        assert referenced.read_bytes() == b"audio"
        assert not orphan.exists()

        second = cleanup_orphaned_audio_files(db, settings, now=now)
        assert second.deleted_files == 0
        restored = db.scalar(select(Lecture.audio_object_key))
        assert restored == referenced_key
        assert referenced.read_bytes() == b"audio"
        assert not orphan.exists()
        assert orphan_key != referenced_key


def test_orphan_cleanup_is_bounded_and_reports_failures(
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        storage_cleanup_batch_size=2,
        storage_cleanup_max_batches=1,
    )
    storage = LocalAudioStorage(settings)
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=2)
    owner_id, lecture_id = uuid4(), uuid4()
    directory = storage.root / "users" / owner_id.hex / "lectures" / lecture_id.hex
    orphans = []
    for _ in range(5):
        candidate = _write_file(directory / f"{uuid4().hex}.wav")
        set_mtime(candidate, old)
        orphans.append(candidate)

    manifest_directory = storage.root / ".orphaned-audio"
    manifest_directory.mkdir(parents=True)
    bad_manifest = manifest_directory / f"{uuid4().hex}.json"
    bad_manifest.write_text("{not valid json", encoding="utf-8")
    set_mtime(bad_manifest, old)

    result = cleanup_orphaned_audio_files(
        _empty_session(), settings, storage=storage, now=now
    )

    assert result.deleted_files == 2
    assert result.limited is True
    assert result.failed == 1
    assert sum(path.exists() for path in orphans) == 3
    assert bad_manifest.exists()

    for _ in range(5):
        cleanup_orphaned_audio_files(
            _empty_session(), settings, storage=storage, now=now
        )
    assert not any(path.exists() for path in orphans)
    final = cleanup_orphaned_audio_files(
        _empty_session(), settings, storage=storage, now=now
    )
    assert final.deleted_files == 0
    assert final.failed == 1


# ----------------------------------------------------------------------
# Crash-safe deletion lifecycle


def _manifest_files(settings: Settings) -> list[Path]:
    directory = settings.audio_upload_dir / ".orphaned-audio"
    if not directory.is_dir():
        return []
    return sorted(directory.glob("*.json"))


def _write_audio_key(settings: Settings, owner_id: UUID, lecture_id: UUID) -> tuple[str, Path]:
    key = f"users/{owner_id.hex}/lectures/{lecture_id.hex}/{uuid4().hex}.wav"
    path = _write_file(
        settings.audio_upload_dir.joinpath(*key.split("/")), b"audio-data"
    )
    return key, path


def _create_lecture_rows(
    engine: Engine,
    count: int,
) -> tuple[UUID, UUID, list[tuple[UUID, str | None]]]:
    user_id = uuid4()
    subject_id = uuid4()
    lectures: list[tuple[UUID, str | None]] = []
    with Session(engine) as db:
        db.add(
            User(
                id=user_id,
                email=f"crash-{uuid4()}@example.edu",
                password_hash="x",
                display_name="Crash test user",
            )
        )
        db.flush()
        db.add(Subject(id=subject_id, user_id=user_id, name=f"Crash {uuid4()}"))
        db.flush()
        no_audio_id = uuid4()
        db.add(
            Lecture(
                id=no_audio_id,
                subject_id=subject_id,
                title="No audio lecture",
                processing_status="awaiting_upload",
            )
        )
        lectures.append((no_audio_id, None))
        for index in range(count):
            lecture_id = uuid4()
            status = "failed" if index == 0 else "awaiting_upload"
            db.add(
                Lecture(
                    id=lecture_id,
                    subject_id=subject_id,
                    title=f"Lecture {index}",
                    processing_status=status,
                )
            )
            lectures.append((lecture_id, None))
        db.commit()
    return user_id, subject_id, lectures


def _attach_audio(
    engine: Engine,
    settings: Settings,
    user_id: UUID,
    lecture_id: UUID,
) -> tuple[str, Path]:
    key, path = _write_audio_key(settings, user_id, lecture_id)
    with Session(engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.audio_object_key = key
        db.commit()
    return key, path


def test_lecture_delete_commit_failure_keeps_record_and_audio(
    auth_engine: Engine,
    auth_settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import lecture_service
    from app.services.file_service import stage_object_deletions

    engine = create_engine(
        f"sqlite+pysqlite:///{(tmp_path / 'commit-fail.sqlite').as_posix()}"
    )
    Base.metadata.create_all(engine)
    settings = make_settings(tmp_path)
    user_id, _, lectures = _create_lecture_rows(engine, 1)
    lecture_id = lectures[1][0]
    key, path = _attach_audio(engine, settings, user_id, lecture_id)
    storage = get_audio_storage(settings)

    def fail_commit(self: Session) -> None:
        raise SQLAlchemyError("simulated commit failure")

    monkeypatch.setattr(Session, "commit", fail_commit)
    with Session(engine) as db:
        with pytest.raises(lecture_service.LecturePersistenceError):
            lecture_service.delete_lecture(
                db, user_id, lecture_id, storage=storage
            )
    monkeypatch.undo()

    assert path.read_bytes() == b"audio-data"
    with Session(engine) as db:
        retained = db.get(Lecture, lecture_id)
        assert retained is not None
        assert retained.audio_object_key == key
    manifests = _manifest_files(settings)
    assert len(manifests) == 1
    assert key in manifests[0].read_text(encoding="utf-8")

    later = datetime.now(timezone.utc) + timedelta(days=2)
    with Session(engine) as cleanup_db:
        cleaned = cleanup_orphaned_audio_files(
            cleanup_db, settings, storage=storage, now=later
        )
    # The record still references the key, so the file stays and the stale
    # deletion intent is removed.
    assert cleaned.deleted_files == 0
    assert cleaned.deleted_manifests == 1
    assert path.read_bytes() == b"audio-data"
    assert not _manifest_files(settings)

    with Session(engine) as db:
        lecture_service.delete_lecture(
            db, user_id, lecture_id, storage=storage
        )
        assert db.get(Lecture, lecture_id) is None
    assert not path.exists()
    assert not _manifest_files(settings)


def test_crash_after_deletion_intent_before_commit_keeps_audio_recoverable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import lecture_service

    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    settings = make_settings(tmp_path)
    storage = get_audio_storage(settings)
    user_id, _, lectures = _create_lecture_rows(engine, 1)
    lecture_id = lectures[1][0]
    key, path = _attach_audio(engine, settings, user_id, lecture_id)
    real_stage = lecture_service.stage_object_deletions

    def stage_then_interrupt(*args: object, **kwargs: object) -> list[str]:
        real_stage(*args, **kwargs)
        raise RuntimeError("simulated interruption before commit")

    monkeypatch.setattr(
        lecture_service, "stage_object_deletions", stage_then_interrupt
    )
    with Session(engine) as db:
        with pytest.raises(RuntimeError):
            lecture_service.delete_lecture(
                db, user_id, lecture_id, storage=storage
            )
    monkeypatch.undo()

    assert path.read_bytes() == b"audio-data"
    assert len(_manifest_files(settings)) == 1
    with Session(engine) as db:
        retained = db.get(Lecture, lecture_id)
        assert retained is not None
        assert retained.audio_object_key == key

    later = datetime.now(timezone.utc) + timedelta(days=2)
    with Session(engine) as cleanup_db:
        cleaned = cleanup_orphaned_audio_files(
            cleanup_db, settings, storage=storage, now=later
        )
    assert cleaned.deleted_files == 0
    assert cleaned.skipped_referenced >= 1
    assert path.read_bytes() == b"audio-data"
    assert not _manifest_files(settings)
    with Session(engine) as db:
        retained = db.get(Lecture, lecture_id)
        assert retained is not None
        assert retained.audio_object_key == key

    with Session(engine) as db:
        lecture_service.delete_lecture(db, user_id, lecture_id, storage=storage)
        assert db.get(Lecture, lecture_id) is None
    assert not path.exists()
    assert not _manifest_files(settings)


def test_crash_after_commit_before_cleanup_is_recovered_by_cleanup(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import lecture_service as lecture_service_module

    owner, lecture_id, headers = _create_user_and_lecture(
        auth_client, auth_engine, auth_settings
    )
    upload = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/audio",
        headers=headers,
        files={"file": ("lesson.wav", wav_bytes(), "audio/wav")},
    )
    assert upload.status_code == 202
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None and lecture.audio_object_key is not None
        key = lecture.audio_object_key
    path = auth_settings.audio_upload_dir.joinpath(*key.split("/"))
    assert path.is_file()

    def interrupt_cleanup(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(
        lecture_service_module, "finalize_deleted_objects", interrupt_cleanup
    )
    response = auth_client.delete(
        f"/api/v1/lectures/{lecture_id}", headers=headers
    )
    assert response.status_code == 204
    assert path.is_file()
    assert path.read_bytes() == wav_bytes()
    assert len(_manifest_files(auth_settings)) == 1
    with Session(auth_engine) as db:
        assert db.get(Lecture, lecture_id) is None

    now = datetime.now(timezone.utc)
    too_early = cleanup_orphaned_audio_files(
        _empty_session(), auth_settings, now=now
    )
    assert too_early.deleted_files == 0
    assert path.is_file()

    cleaned = cleanup_orphaned_audio_files(
        _empty_session(),
        auth_settings,
        now=now + timedelta(days=2),
    )
    assert cleaned.deleted_files == 1
    assert cleaned.deleted_manifests == 1
    assert not path.exists()
    assert not _manifest_files(auth_settings)

    repeated = cleanup_orphaned_audio_files(
        _empty_session(),
        auth_settings,
        now=now + timedelta(days=2),
    )
    assert repeated.deleted_files == 0
    assert repeated.deleted_manifests == 0


def test_post_commit_cleanup_failure_returns_success_and_is_retryable(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, lecture_id, headers = _create_user_and_lecture(
        auth_client, auth_engine, auth_settings
    )
    upload = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/audio",
        headers=headers,
        files={"file": ("lesson.wav", wav_bytes(), "audio/wav")},
    )
    assert upload.status_code == 202
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None and lecture.audio_object_key is not None
        key = lecture.audio_object_key
    path = auth_settings.audio_upload_dir.joinpath(*key.split("/"))

    def fail_delete(self, object_key, *, owner_id, lecture_id):
        raise file_service.AudioStorageError

    monkeypatch.setattr(LocalAudioStorage, "delete_object", fail_delete)
    response = auth_client.delete(
        f"/api/v1/lectures/{lecture_id}", headers=headers
    )
    assert response.status_code == 204
    with Session(auth_engine) as db:
        assert db.get(Lecture, lecture_id) is None
    assert path.is_file()
    manifests = _manifest_files(auth_settings)
    assert len(manifests) == 1
    assert key in manifests[0].read_text(encoding="utf-8")

    monkeypatch.undo()
    later = datetime.now(timezone.utc) + timedelta(days=2)
    cleaned = cleanup_orphaned_audio_files(
        _empty_session(), auth_settings, now=later
    )
    assert cleaned.deleted_files == 1
    assert cleaned.deleted_manifests == 1
    assert not path.exists()
    assert not _manifest_files(auth_settings)
    repeated = cleanup_orphaned_audio_files(
        _empty_session(), auth_settings, now=later
    )
    assert repeated.deleted_files == 0


def test_subject_delete_multiple_lectures_is_crash_safe(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import subject_service

    user_id, subject_id, lectures = _create_lecture_rows(auth_engine, 3)
    audio_paths = [
        _attach_audio(auth_engine, auth_settings, user_id, lecture_id)[1]
        for lecture_id, _ in lectures[1:]
    ]
    storage = get_audio_storage(auth_settings)
    headers = {
        "Authorization": f"Bearer {create_access_token(user_id, auth_settings)}",
    }

    def fail_commit(self: Session) -> None:
        raise SQLAlchemyError("simulated commit failure")

    monkeypatch.setattr(Session, "commit", fail_commit)
    with Session(auth_engine) as db:
        with pytest.raises(subject_service.SubjectPersistenceError):
            subject_service.delete_subject(
                db, user_id, subject_id, storage=storage
            )
    monkeypatch.undo()

    assert all(path.read_bytes() == b"audio-data" for path in audio_paths)
    assert len(_manifest_files(auth_settings)) == 3
    with Session(auth_engine) as db:
        assert db.get(Subject, subject_id) is not None
        missing = [
            (index, str(lecture_id))
            for index, (lecture_id, _) in enumerate(lectures)
            if db.get(Lecture, lecture_id) is None
        ]
        assert not missing, missing

    later = datetime.now(timezone.utc) + timedelta(days=2)
    with Session(auth_engine) as cleanup_db:
        stale = cleanup_orphaned_audio_files(
            cleanup_db, auth_settings, storage=storage, now=later
        )
    assert stale.deleted_files == 0
    assert stale.deleted_manifests == 3
    assert all(path.is_file() for path in audio_paths)

    response = auth_client.delete(
        f"/api/v1/subjects/{subject_id}", headers=headers
    )
    assert response.status_code == 204
    assert not any(path.exists() for path in audio_paths)
    assert not _manifest_files(auth_settings)
    with Session(auth_engine) as db:
        assert db.get(Subject, subject_id) is None
        for lecture_id, _ in lectures:
            assert db.get(Lecture, lecture_id) is None
    assert auth_client.delete(
        f"/api/v1/subjects/{subject_id}", headers=headers
    ).status_code == 404


def test_subject_delete_post_commit_cleanup_failure_is_retryable(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = User(
        email=f"subject-retry-{uuid4()}@example.edu",
        password_hash="x",
        display_name="Subject retry user",
    )
    with Session(auth_engine) as db:
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Retry {uuid4()}")
        db.add(subject)
        db.flush()
        first_id, second_id = uuid4(), uuid4()
        for lecture_id in (first_id, second_id):
            db.add(
                Lecture(
                    id=lecture_id,
                    subject_id=subject.id,
                    title="Subject retry lecture",
                    processing_status="failed",
                )
            )
        db.commit()
        subject_id = subject.id
        user_id = user.id
    headers = {
        "Authorization": f"Bearer {create_access_token(user_id, auth_settings)}",
    }
    first_key, first_path = _attach_audio(
        auth_engine, auth_settings, user_id, first_id
    )
    _, second_path = _attach_audio(
        auth_engine, auth_settings, user_id, second_id
    )

    original_delete = LocalAudioStorage.delete_object

    def fail_one_delete(self, object_key, *, owner_id, lecture_id):
        if object_key == first_key:
            raise file_service.AudioStorageError
        original_delete(
            self, object_key, owner_id=owner_id, lecture_id=lecture_id
        )

    monkeypatch.setattr(LocalAudioStorage, "delete_object", fail_one_delete)
    response = auth_client.delete(
        f"/api/v1/subjects/{subject_id}", headers=headers
    )
    assert response.status_code == 204
    with Session(auth_engine) as db:
        assert db.get(Subject, subject_id) is None
        assert db.get(Lecture, first_id) is None
        assert db.get(Lecture, second_id) is None
    assert first_path.read_bytes() == b"audio-data"
    assert not second_path.exists()
    assert len(_manifest_files(auth_settings)) == 1

    monkeypatch.undo()
    later = datetime.now(timezone.utc) + timedelta(days=2)
    cleaned = cleanup_orphaned_audio_files(
        _empty_session(), auth_settings, now=later
    )
    assert cleaned.deleted_files == 1
    assert cleaned.deleted_manifests == 1
    assert not first_path.exists()
    assert not _manifest_files(auth_settings)


# ----------------------------------------------------------------------
# Manifest durability and cleanup failure handling


def test_deletion_intent_manifest_is_complete_and_discard_is_idempotent(
    tmp_path: Path,
) -> None:
    from datetime import datetime as datetime_type

    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    owner_id, lecture_id = uuid4(), uuid4()
    key, path = _write_audio_key(settings, owner_id, lecture_id)

    manifest_id = storage.record_deletion_intent(
        key,
        owner_id=owner_id,
        lecture_id=lecture_id,
        reason="lecture_deleted",
    )

    assert manifest_id.endswith(".json")
    int(manifest_id[:-5], 16)
    manifest_path = settings.audio_upload_dir / ".orphaned-audio" / manifest_id
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert payload["object_key"] == key
    assert payload["owner_id"] == str(owner_id)
    assert payload["lecture_id"] == str(lecture_id)
    assert payload["reason"] == "lecture_deleted"
    datetime_type.fromisoformat(payload["recorded_at"])
    assert not list(manifest_path.parent.glob("*.tmp"))
    assert path.is_file()

    for bad_manifest in ("../outside.json", "not-a-manifest", "a" * 32):
        with pytest.raises(AudioStorageError):
            storage.discard_deletion_intent(bad_manifest)
    assert manifest_path.exists()

    storage.discard_deletion_intent(manifest_id)
    assert not manifest_path.exists()
    storage.discard_deletion_intent(manifest_id)
    assert not manifest_path.exists()
    assert path.resolve().is_file()


def test_manifest_write_failure_leaves_no_partial_or_temporary_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    owner_id, lecture_id = uuid4(), uuid4()
    key, path = _write_audio_key(settings, owner_id, lecture_id)

    def fail_replace(source: object, destination: object) -> None:
        raise OSError("simulated replacement failure")

    monkeypatch.setattr(file_service.os, "replace", fail_replace)
    with pytest.raises(AudioStorageError):
        storage.record_deletion_intent(
            key,
            owner_id=owner_id,
            lecture_id=lecture_id,
            reason="lecture_deleted",
        )
    monkeypatch.undo()

    manifest_directory = settings.audio_upload_dir / ".orphaned-audio"
    leftovers = list(manifest_directory.iterdir()) if manifest_directory.is_dir() else []
    assert leftovers == []
    assert path.read_bytes() == b"audio-data"


def test_cleanup_retries_when_manifest_removal_fails_after_file_delete(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    owner_id, lecture_id = uuid4(), uuid4()
    key, path = _write_audio_key(settings, owner_id, lecture_id)
    manifest_id = storage.record_deletion_intent(
        key,
        owner_id=owner_id,
        lecture_id=lecture_id,
        reason="lecture_deleted",
    )
    manifest_path = settings.audio_upload_dir / ".orphaned-audio" / manifest_id
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=2)
    # Age the manifest's recorded_at authoritatively rather than relying on
    # filesystem mtime, so the grace period is evaluated against the recorded
    # creation timestamp.
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["recorded_at"] = old.isoformat()
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    set_mtime(path, old)

    original_unlink = Path.unlink

    def fail_manifest_unlink(self: Path, *args: object, **kwargs: object) -> None:
        if self.resolve() == manifest_path.resolve():
            raise PermissionError("simulated manifest removal failure")
        original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_manifest_unlink)
    failed = cleanup_orphaned_audio_files(
        _empty_session(), settings, storage=storage, now=now
    )
    monkeypatch.undo()

    assert failed.failed == 1
    assert not path.exists()
    assert manifest_path.exists()

    retried = cleanup_orphaned_audio_files(
        _empty_session(), settings, storage=storage, now=now
    )
    assert retried.failed == 0
    assert retried.deleted_files == 0
    assert retried.deleted_manifests == 1
    assert not manifest_path.exists()

    repeated = cleanup_orphaned_audio_files(
        _empty_session(), settings, storage=storage, now=now
    )
    assert repeated.deleted_files == 0
    assert repeated.deleted_manifests == 0


def test_cleanup_database_failure_preserves_files_and_manifests(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(tmp_path)
    storage = LocalAudioStorage(settings)
    owner_id, lecture_id = uuid4(), uuid4()
    key, path = _write_audio_key(settings, owner_id, lecture_id)
    manifest_id = storage.record_deletion_intent(
        key,
        owner_id=owner_id,
        lecture_id=lecture_id,
        reason="lecture_deleted",
    )
    manifest_path = settings.audio_upload_dir / ".orphaned-audio" / manifest_id
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=2)
    # Age the manifest's recorded_at so the cleanup attempted. The database
    # failure is then triggered during the reference check.
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["recorded_at"] = old.isoformat()
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    set_mtime(path, old)

    def fail_scalar(self: Session, *args: object, **kwargs: object) -> object:
        raise SQLAlchemyError("simulated database failure")

    monkeypatch.setattr(Session, "scalar", fail_scalar)
    with Session(create_engine("sqlite+pysqlite:///:memory:")) as db:
        with pytest.raises(AudioStorageError):
            cleanup_orphaned_audio_files(
                db, settings, storage=storage, now=now
            )
    monkeypatch.undo()

    assert path.read_bytes() == b"audio-data"
    assert manifest_path.exists()
    retried = cleanup_orphaned_audio_files(
        _empty_session(), settings, storage=storage, now=now
    )
    assert retried.deleted_files == 1
    assert retried.deleted_manifests == 1
    assert not path.exists()
    assert not manifest_path.exists()


def test_bounded_cleanup_skips_referenced_files_without_starving_orphans(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(
        tmp_path,
        storage_cleanup_batch_size=2,
        storage_cleanup_max_batches=1,
    )
    storage = LocalAudioStorage(settings)
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=2)
    owner_id, subject_id = uuid4(), uuid4()
    with Session(engine) as db:
        db.add(
            User(
                id=owner_id,
                email=f"bounded-{uuid4()}@example.edu",
                password_hash="x",
                display_name="Bounded user",
            )
        )
        db.flush()
        db.add(Subject(id=subject_id, user_id=owner_id, name="Bounded"))
        db.flush()
        referenced_paths: list[Path] = []
        for index in range(3):
            lecture_id = UUID(int=index + 1)
            key, path = _write_audio_key(settings, owner_id, lecture_id)
            set_mtime(path, old)
            db.add(
                Lecture(
                    id=lecture_id,
                    subject_id=subject_id,
                    title=f"Referenced {index}",
                    processing_status="failed",
                    audio_object_key=key,
                )
            )
            referenced_paths.append(path)
        db.commit()
        orphan_paths: list[Path] = []
        for index in range(2):
            lecture_id = UUID(int=0xFFFF0000 + index)
            _, path = _write_audio_key(settings, owner_id, lecture_id)
            set_mtime(path, old)
            orphan_paths.append(path)

        real_walk = os.walk
        users_directory = storage.root / "users"

        def sorted_walk(top: Path, *, followlinks: bool = False):
            entries = list(real_walk(top, followlinks=followlinks))
            entries.sort(key=lambda item: item[0])
            return iter(entries)

        monkeypatch.setattr(file_service.os, "walk", sorted_walk)
        result = cleanup_orphaned_audio_files(
            db, settings, storage=storage, now=now
        )

    assert result.deleted_files == 2
    assert result.limited is True
    assert result.skipped_referenced >= 3
    assert not any(path.exists() for path in orphan_paths)
    assert all(path.exists() for path in referenced_paths)
