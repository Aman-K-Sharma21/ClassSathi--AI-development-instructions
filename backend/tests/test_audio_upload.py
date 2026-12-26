from io import BytesIO
from pathlib import Path
import shutil
import subprocess
from typing import BinaryIO
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import create_access_token
from app.models import Lecture, Subject, User
from app.services import file_service

AUDIO_URL = "/api/v1/lectures"
MIME_TYPES = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".webm": "audio/webm",
}
CODECS = {
    ".mp3": "libmp3lame",
    ".wav": "pcm_s16le",
    ".m4a": "aac",
    ".webm": "libopus",
}


def test_audio_settings_accept_subsets_and_reject_invalid_limits(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        audio_upload_dir=tmp_path / "private",
        allowed_audio_extensions=".mp3",
        allowed_audio_content_types="audio/mpeg",
    )

    assert settings.allowed_audio_extensions == [".mp3"]
    assert settings.allowed_audio_content_types == ["audio/mpeg"]
    with pytest.raises(ValidationError):
        Settings(_env_file=None, max_audio_upload_bytes=100_000_001)
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            allowed_audio_extensions=[".mp3"],
            allowed_audio_content_types=["audio/wav"],
        )


@pytest.fixture(scope="session")
def valid_audio_samples(tmp_path_factory: pytest.TempPathFactory) -> dict[str, bytes]:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg and ffprobe are required to create valid audio samples")

    sample_directory = tmp_path_factory.mktemp("classsathi-audio")
    samples = {}
    for extension, codec in CODECS.items():
        sample_path = sample_directory / f"sample{extension}"
        subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=880:duration=0.25",
                "-vn",
                "-c:a",
                codec,
                "-y",
                str(sample_path),
            ],
            check=True,
            capture_output=True,
            timeout=30,
        )
        samples[extension] = sample_path.read_bytes()
    return samples


def create_audio_context(
    client: TestClient,
    engine: Engine,
    settings: Settings,
    *,
    email: str | None = None,
) -> tuple[User, UUID, dict[str, str]]:
    user = User(
        email=email or f"audio-{uuid4()}@example.edu",
        password_hash="unused-test-password-hash",
        display_name="Audio upload test user",
    )
    with Session(engine) as db:
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.commit()
        db.refresh(user)
        db.refresh(subject)

    headers = {
        "Authorization": f"Bearer {create_access_token(user.id, settings)}",
    }
    response = client.post(
        f"/api/v1/subjects/{subject.id}/lectures",
        headers=headers,
        json={"title": "Audio upload lecture"},
    )
    assert response.status_code == 201
    return user, UUID(response.json()["data"]["id"]), headers


@pytest.mark.parametrize(
    ("extension", "content_type"),
    sorted(MIME_TYPES.items()),
)
def test_uploads_supported_audio_formats(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    valid_audio_samples: dict[str, bytes],
    extension: str,
    content_type: str,
) -> None:
    user, lecture_id, headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )
    filename = f"lesson{extension}"
    response = auth_client.post(
        f"{AUDIO_URL}/{lecture_id}/audio",
        headers=headers,
        files={"file": (filename, valid_audio_samples[extension], content_type)},
    )

    assert response.status_code == 202
    data = response.json()["data"]
    assert data["lecture_id"] == str(lecture_id)
    assert data["processing_status"] == "queued"
    assert data["processing_stage"] == "queued"
    assert data["processing_attempt"] == 0
    assert data["status_url"] == f"{AUDIO_URL}/{lecture_id}/processing"
    assert data["audio"]["display_name"] == f"lecture-audio{extension}"
    assert data["audio"]["content_type"] == content_type
    assert data["audio"]["size_bytes"] == len(valid_audio_samples[extension])
    assert data["audio"]["duration_seconds"] >= 1

    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.subject.user_id == user.id
        assert lecture.processing_status == "queued"
        assert lecture.audio_content_type == content_type
        assert lecture.audio_size_bytes == len(valid_audio_samples[extension])
        assert lecture.audio_object_key is not None
        object_key = lecture.audio_object_key

    assert object_key not in response.text
    assert str(auth_settings.audio_upload_dir) not in response.text
    assert object_key.startswith(
        f"users/{user.id.hex}/lectures/{lecture_id.hex}/"
    )
    stored_path = auth_settings.audio_upload_dir.joinpath(*object_key.split("/"))
    assert stored_path.is_file()
    assert stored_path.read_bytes() == valid_audio_samples[extension]


def test_audio_upload_requires_authentication(
    auth_client: TestClient,
    valid_audio_samples: dict[str, bytes],
) -> None:
    response = auth_client.post(
        f"{AUDIO_URL}/{uuid4()}/audio",
        files={"file": ("sample.mp3", valid_audio_samples[".mp3"], "audio/mpeg")},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


@pytest.mark.parametrize("language", ["en", "hi", "as", None])
def test_upload_accepts_and_persists_optional_transcription_language(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    valid_audio_samples: dict[str, bytes],
    language: str | None,
) -> None:
    _, lecture_id, headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )
    data = {} if language is None else {"language": language}
    response = auth_client.post(
        f"{AUDIO_URL}/{lecture_id}/audio",
        headers=headers,
        files={"file": ("lesson.wav", valid_audio_samples[".wav"], "audio/wav")},
        data=data,
    )

    assert response.status_code == 202
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.processing_language == language


def test_user_cannot_upload_to_another_users_lecture(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    valid_audio_samples: dict[str, bytes],
) -> None:
    _, lecture_id, _ = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )
    _, _, other_headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )

    response = auth_client.post(
        f"{AUDIO_URL}/{lecture_id}/audio",
        headers=other_headers,
        files={"file": ("sample.mp3", valid_audio_samples[".mp3"], "audio/mpeg")},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_missing_lecture_returns_not_found(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    valid_audio_samples: dict[str, bytes],
) -> None:
    _, _, headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )

    response = auth_client.post(
        f"{AUDIO_URL}/{uuid4()}/audio",
        headers=headers,
        files={"file": ("sample.mp3", valid_audio_samples[".mp3"], "audio/mpeg")},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert not auth_settings.audio_upload_dir.exists()


@pytest.mark.parametrize(
    ("filename", "content_type", "content", "status", "code"),
    [
        ("sample.ogg", "audio/ogg", b"not-audio", 415, "unsupported_media_type"),
        (
            "sample.mp3",
            "audio/wav",
            b"not-audio",
            422,
            "extension_content_type_mismatch",
        ),
        ("sample.mp3", "audio/mpeg", b"not-an-mp3", 422, "validation_error"),
        ("sample.mp3", "audio/mpeg", b"", 422, "validation_error"),
    ],
)
def test_rejects_invalid_upload_metadata_and_content(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    filename: str,
    content_type: str,
    content: bytes,
    status: int,
    code: str,
) -> None:
    _, lecture_id, headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )
    response = auth_client.post(
        f"{AUDIO_URL}/{lecture_id}/audio",
        headers=headers,
        files={"file": (filename, content, content_type)},
    )

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert not list(auth_settings.audio_upload_dir.rglob("*.uploading"))
    assert not list(auth_settings.audio_upload_dir.rglob("*.mp3"))


def test_upload_size_is_enforced_while_streaming(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    valid_audio_samples: dict[str, bytes],
) -> None:
    _, lecture_id, headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )
    auth_settings.max_audio_upload_bytes = 128
    response = auth_client.post(
        f"{AUDIO_URL}/{lecture_id}/audio",
        headers=headers,
        files={
            "file": (
                "sample.mp3",
                valid_audio_samples[".mp3"],
                "audio/mpeg",
            )
        },
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"
    assert not list(auth_settings.audio_upload_dir.rglob("*.uploading"))


def test_storage_enforces_size_without_content_length(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        audio_upload_dir=tmp_path / "private",
        max_audio_upload_bytes=32,
    )
    storage = file_service.get_audio_storage(settings)

    with pytest.raises(file_service.AudioUploadTooLarge):
        storage.store_upload(
            BytesIO(b"x" * 33),
            filename="sample.mp3",
            content_type="audio/mpeg",
            owner_id=uuid4(),
            lecture_id=uuid4(),
        )

    assert not list(settings.audio_upload_dir.rglob("*.uploading"))


def test_duration_limit_is_checked_when_media_metadata_exists(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    valid_audio_samples: dict[str, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, lecture_id, headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )
    auth_settings.max_audio_duration_seconds = 10
    def inspect_over_limit(path: Path, extension: str) -> file_service.AudioMediaInspection:
        assert path.is_file()
        assert extension == ".mp3"
        return file_service.AudioMediaInspection(10.5)

    monkeypatch.setattr(file_service, "inspect_audio_media", inspect_over_limit)

    response = auth_client.post(
        f"{AUDIO_URL}/{lecture_id}/audio",
        headers=headers,
        files={
            "file": (
                "sample.mp3",
                valid_audio_samples[".mp3"],
                "audio/mpeg",
            )
        },
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "audio_duration_limit_exceeded"
    assert not list(auth_settings.audio_upload_dir.rglob("*.uploading"))


def test_upload_filename_cannot_control_storage_path_and_retrieval_is_scoped(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    valid_audio_samples: dict[str, bytes],
) -> None:
    user, lecture_id, headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )
    response = auth_client.post(
        f"{AUDIO_URL}/{lecture_id}/audio",
        headers=headers,
        files={
            "file": (
                "../../outside.mp3",
                valid_audio_samples[".mp3"],
                "audio/mpeg",
            )
        },
    )
    assert response.status_code == 202
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        object_key = lecture.audio_object_key
    assert object_key is not None
    assert ".." not in object_key
    assert "\\" not in object_key

    storage = file_service.get_audio_storage(auth_settings)
    authorized_file = storage.get_authorized_file_reference(
        object_key,
        owner_id=user.id,
        lecture_id=lecture_id,
    )
    assert authorized_file.is_file()
    with pytest.raises(file_service.AudioStorageError):
        storage.get_authorized_file_reference(
            object_key,
            owner_id=uuid4(),
            lecture_id=lecture_id,
        )
    with pytest.raises(file_service.AudioStorageError):
        storage.delete_object(
            "../outside.mp3",
            owner_id=user.id,
            lecture_id=lecture_id,
        )

    storage.delete_object(
        object_key,
        owner_id=user.id,
        lecture_id=lecture_id,
    )
    storage.delete_object(
        object_key,
        owner_id=user.id,
        lecture_id=lecture_id,
    )
    assert not authorized_file.exists()


def test_database_update_failure_compensates_uploaded_file(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    valid_audio_samples: dict[str, bytes],
) -> None:
    _, lecture_id, headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )

    def fail_commit(session: Session) -> None:
        assert session.is_active
        raise SQLAlchemyError("simulated commit failure")

    event.listen(Session, "before_commit", fail_commit)
    try:
        response = auth_client.post(
            f"{AUDIO_URL}/{lecture_id}/audio",
            headers=headers,
            files={
                "file": (
                    "sample.mp3",
                    valid_audio_samples[".mp3"],
                    "audio/mpeg",
                )
            },
        )
    finally:
        event.remove(Session, "before_commit", fail_commit)

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert not list(auth_settings.audio_upload_dir.rglob("*.mp3"))
    assert not list(auth_settings.audio_upload_dir.rglob("*.uploading"))
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.audio_object_key is None
        assert lecture.processing_status == "awaiting_upload"


def test_replacement_deletes_old_file_only_after_database_commit(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    valid_audio_samples: dict[str, bytes],
) -> None:
    user, lecture_id, headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )

    def post_audio() -> dict[str, object]:
        response = auth_client.post(
            f"{AUDIO_URL}/{lecture_id}/audio",
            headers=headers,
            files={
                "file": (
                    "sample.wav",
                    valid_audio_samples[".wav"],
                    "audio/wav",
                )
            },
        )
        assert response.status_code == 202
        return response.json()["data"]

    post_audio()
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        previous_key = lecture.audio_object_key
        lecture.processing_status = "ready"
        db.commit()
    assert previous_key is not None
    previous_path = auth_settings.audio_upload_dir.joinpath(*previous_key.split("/"))
    assert previous_path.is_file()

    post_audio()
    with Session(auth_engine) as db:
        updated_lecture = db.get(Lecture, lecture_id)
        assert updated_lecture is not None
        replacement_key = updated_lecture.audio_object_key
        assert replacement_key is not None
        assert updated_lecture.processing_status == "queued"

    replacement_path = auth_settings.audio_upload_dir.joinpath(
        *replacement_key.split("/")
    )
    assert replacement_key != previous_key
    assert not previous_path.exists()
    assert replacement_path.is_file()
    assert replacement_key.startswith(
        f"users/{user.id.hex}/lectures/{lecture_id.hex}/"
    )


def test_repeated_upload_while_processing_is_rejected_without_replacement(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    valid_audio_samples: dict[str, bytes],
) -> None:
    _, lecture_id, headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )
    first_response = auth_client.post(
        f"{AUDIO_URL}/{lecture_id}/audio",
        headers=headers,
        files={
            "file": (
                "sample.mp3",
                valid_audio_samples[".mp3"],
                "audio/mpeg",
            )
        },
    )
    assert first_response.status_code == 202

    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        current_key = lecture.audio_object_key
    assert current_key is not None
    first_path = auth_settings.audio_upload_dir.joinpath(*current_key.split("/"))

    second_response = auth_client.post(
        f"{AUDIO_URL}/{lecture_id}/audio",
        headers=headers,
        files={
            "file": (
                "sample.mp3",
                valid_audio_samples[".mp3"],
                "audio/mpeg",
            )
        },
    )
    assert second_response.status_code == 409
    assert second_response.json()["error"]["code"] == "processing_in_progress"
    assert first_path.is_file()
    assert len(list(auth_settings.audio_upload_dir.rglob("*.mp3"))) == 1


def test_racing_upload_cannot_replace_a_concurrent_commit(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    valid_audio_samples: dict[str, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, lecture_id, headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )
    original_store = file_service.LocalAudioStorage.store_upload
    concurrent_key: str | None = None

    def store_with_competing_commit(
        storage: file_service.LocalAudioStorage,
        source: BinaryIO,
        *,
        filename: str,
        content_type: str,
        owner_id: UUID,
        lecture_id: UUID,
    ) -> file_service.StoredAudioFile:
        nonlocal concurrent_key
        stored = original_store(
            storage,
            source,
            filename=filename,
            content_type=content_type,
            owner_id=owner_id,
            lecture_id=lecture_id,
        )
        source.seek(0)
        competing = original_store(
            storage,
            BytesIO(source.read()),
            filename=filename,
            content_type=content_type,
            owner_id=owner_id,
            lecture_id=lecture_id,
        )
        concurrent_key = competing.object_key
        with Session(auth_engine) as db:
            lecture = db.get(Lecture, lecture_id)
            assert lecture is not None
            lecture.audio_object_key = competing.object_key
            lecture.audio_content_type = competing.content_type
            lecture.audio_size_bytes = competing.size_bytes
            lecture.audio_duration_seconds = competing.duration_seconds
            lecture.processing_status = "queued"
            lecture.processing_stage = "queued"
            lecture.processing_version += 1
            db.commit()
        return stored

    monkeypatch.setattr(
        file_service.LocalAudioStorage,
        "store_upload",
        store_with_competing_commit,
    )
    response = auth_client.post(
        f"{AUDIO_URL}/{lecture_id}/audio",
        headers=headers,
        files={
            "file": (
                "sample.mp3",
                valid_audio_samples[".mp3"],
                "audio/mpeg",
            )
        },
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "processing_in_progress"
    assert concurrent_key is not None
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.audio_object_key == concurrent_key
        assert lecture.processing_status == "queued"
    assert len(list(auth_settings.audio_upload_dir.rglob("*.mp3"))) == 1
    assert auth_settings.audio_upload_dir.joinpath(
        *concurrent_key.split("/")
    ).is_file()
    assert concurrent_key.startswith(
        f"users/{user.id.hex}/lectures/{lecture_id.hex}/"
    )


def test_replaced_file_cleanup_failure_records_private_orphan(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    valid_audio_samples: dict[str, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, lecture_id, headers = create_audio_context(
        auth_client,
        auth_engine,
        auth_settings,
    )
    first_response = auth_client.post(
        f"{AUDIO_URL}/{lecture_id}/audio",
        headers=headers,
        files={
            "file": (
                "sample.mp3",
                valid_audio_samples[".mp3"],
                "audio/mpeg",
            )
        },
    )
    assert first_response.status_code == 202
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        previous_key = lecture.audio_object_key
        lecture.processing_status = "ready"
        db.commit()
    assert previous_key is not None

    original_delete = file_service.LocalAudioStorage.delete_object

    def fail_previous_delete(
        storage: file_service.LocalAudioStorage,
        object_key: str,
        *,
        owner_id: UUID,
        lecture_id: UUID,
    ) -> None:
        if object_key == previous_key:
            raise file_service.AudioStorageError
        original_delete(
            storage,
            object_key,
            owner_id=owner_id,
            lecture_id=lecture_id,
        )

    monkeypatch.setattr(
        file_service.LocalAudioStorage,
        "delete_object",
        fail_previous_delete,
    )
    replacement_response = auth_client.post(
        f"{AUDIO_URL}/{lecture_id}/audio",
        headers=headers,
        files={
            "file": (
                "sample.mp3",
                valid_audio_samples[".mp3"],
                "audio/mpeg",
            )
        },
    )

    assert replacement_response.status_code == 202
    manifests = list(
        (auth_settings.audio_upload_dir / ".orphaned-audio").glob("*.json")
    )
    assert len(manifests) == 1
    manifest = manifests[0].read_text(encoding="utf-8")
    assert previous_key in manifest
    assert str(auth_settings.audio_upload_dir) not in manifest
