from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import create_access_token
from app.models import (
    Flashcard,
    Lecture,
    Note,
    Quiz,
    RevisionPlan,
    Subject,
    TopicPerformance,
    Transcript,
    User,
)

SUBJECTS_URL = "/api/v1/subjects"


def create_subject_user(engine: Engine, email: str) -> User:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Subject API test user",
    )
    with Session(engine) as db:
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


def subject_headers(user: User, settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user.id, settings)}",
    }


def create_subject(
    client: TestClient,
    headers: dict[str, str],
    name: str = "Biology",
) -> dict[str, object]:
    response = client.post(
        SUBJECTS_URL,
        headers=headers,
        json={"name": name},
    )
    assert response.status_code == 201
    return response.json()["data"]


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("POST", SUBJECTS_URL, {"name": "Biology"}),
        ("GET", SUBJECTS_URL, None),
        ("GET", f"{SUBJECTS_URL}/{uuid4()}", None),
        ("PATCH", f"{SUBJECTS_URL}/{uuid4()}", {"name": "Updated"}),
        ("DELETE", f"{SUBJECTS_URL}/{uuid4()}", None),
    ],
)
def test_all_subject_routes_require_authentication(
    auth_client: TestClient,
    method: str,
    path: str,
    payload: dict[str, str] | None,
) -> None:
    response = auth_client.request(method, path, json=payload)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_create_subject_assigns_owner_and_returns_safe_fields(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user = create_subject_user(auth_engine, "owner@example.edu")
    response = auth_client.post(
        SUBJECTS_URL,
        headers=subject_headers(user, auth_settings),
        json={
            "name": "  Biology  ",
            "description": "  Cell biology  ",
            "color": " #2E7D32 ",
        },
    )

    assert response.status_code == 201
    data = response.json()["data"]
    assert data["name"] == "Biology"
    assert data["description"] == "Cell biology"
    assert data["color"] == "#2E7D32"
    assert set(data) == {
        "id",
        "name",
        "description",
        "color",
        "created_at",
        "updated_at",
    }
    assert "user_id" not in data

    with Session(auth_engine) as db:
        subject = db.get(Subject, UUID(data["id"]))
        assert subject is not None
        assert subject.user_id == user.id


@pytest.mark.parametrize(
    "payload",
    [
        {"name": ""},
        {"name": "   "},
        {"name": "x" * 121},
        {"name": "Biology", "description": "x" * 5001},
        {"name": "Biology", "color": "x" * 17},
        {"name": "Biology", "user_id": str(uuid4())},
    ],
)
def test_create_rejects_invalid_or_untrusted_fields(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    payload: dict[str, str],
) -> None:
    user = create_subject_user(auth_engine, "validation@example.edu")
    response = auth_client.post(
        SUBJECTS_URL,
        headers=subject_headers(user, auth_settings),
        json=payload,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_duplicate_subject_name_for_same_user_is_conflict(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user = create_subject_user(auth_engine, "duplicate@example.edu")
    headers = subject_headers(user, auth_settings)
    create_subject(auth_client, headers)

    response = auth_client.post(
        SUBJECTS_URL,
        headers=headers,
        json={"name": "Biology"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "subject_name_conflict"


def test_different_users_can_create_subjects_with_same_name(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    first_user = create_subject_user(auth_engine, "first@example.edu")
    second_user = create_subject_user(auth_engine, "second@example.edu")

    first = auth_client.post(
        SUBJECTS_URL,
        headers=subject_headers(first_user, auth_settings),
        json={"name": "Biology"},
    )
    second = auth_client.post(
        SUBJECTS_URL,
        headers=subject_headers(second_user, auth_settings),
        json={"name": "Biology"},
    )

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["data"]["id"] != second.json()["data"]["id"]


def test_list_is_owner_scoped_and_paginates(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner = create_subject_user(auth_engine, "list-owner@example.edu")
    other = create_subject_user(auth_engine, "list-other@example.edu")
    owner_headers = subject_headers(owner, auth_settings)
    create_subject(auth_client, owner_headers, "Biology")
    create_subject(auth_client, owner_headers, "Chemistry")
    create_subject(auth_client, subject_headers(other, auth_settings), "Physics")

    response = auth_client.get(
        SUBJECTS_URL,
        headers=owner_headers,
        params={"limit": 1, "offset": 1},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["pagination"] == {"limit": 1, "offset": 1, "total": 2}
    assert len(data["items"]) == 1
    assert data["items"][0]["name"] in {"Biology", "Chemistry"}
    assert data["items"][0]["name"] != "Physics"


@pytest.mark.parametrize(
    ("params", "status_code"),
    [
        ({"limit": 0}, 422),
        ({"limit": 101}, 422),
        ({"offset": -1}, 422),
    ],
)
def test_list_validates_pagination(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    params: dict[str, int],
    status_code: int,
) -> None:
    user = create_subject_user(auth_engine, "pagination@example.edu")

    response = auth_client.get(
        SUBJECTS_URL,
        headers=subject_headers(user, auth_settings),
        params=params,
    )

    assert response.status_code == status_code


def test_owner_can_retrieve_subject_and_other_owner_sees_not_found(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner = create_subject_user(auth_engine, "reader@example.edu")
    other = create_subject_user(auth_engine, "non-reader@example.edu")
    subject = create_subject(
        auth_client,
        subject_headers(owner, auth_settings),
    )

    own_response = auth_client.get(
        f"{SUBJECTS_URL}/{subject['id']}",
        headers=subject_headers(owner, auth_settings),
    )
    other_response = auth_client.get(
        f"{SUBJECTS_URL}/{subject['id']}",
        headers=subject_headers(other, auth_settings),
    )
    missing_response = auth_client.get(
        f"{SUBJECTS_URL}/{uuid4()}",
        headers=subject_headers(other, auth_settings),
    )

    assert own_response.status_code == 200
    assert own_response.json()["data"]["id"] == subject["id"]
    assert other_response.status_code == 404
    assert missing_response.status_code == 404
    assert other_response.json()["error"]["code"] == "not_found"
    assert missing_response.json()["error"]["code"] == "not_found"


def test_owner_can_update_subject(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user = create_subject_user(auth_engine, "updater@example.edu")
    headers = subject_headers(user, auth_settings)
    subject = create_subject(auth_client, headers)

    response = auth_client.patch(
        f"{SUBJECTS_URL}/{subject['id']}",
        headers=headers,
        json={
            "name": "  Cell Biology ",
            "description": None,
            "color": "#123456",
        },
    )

    assert response.status_code == 200
    assert response.json()["data"]["name"] == "Cell Biology"
    assert response.json()["data"]["description"] is None
    assert response.json()["data"]["color"] == "#123456"


def test_user_cannot_update_another_users_subject(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner = create_subject_user(auth_engine, "update-owner@example.edu")
    other = create_subject_user(auth_engine, "update-other@example.edu")
    subject = create_subject(
        auth_client,
        subject_headers(owner, auth_settings),
    )

    response = auth_client.patch(
        f"{SUBJECTS_URL}/{subject['id']}",
        headers=subject_headers(other, auth_settings),
        json={"name": "Stolen"},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"name": ""},
        {"name": "   "},
        {"name": None},
        {"name": "x" * 121},
        {"description": "x" * 5001},
        {"color": "x" * 17},
        {"user_id": str(uuid4())},
    ],
)
def test_update_rejects_empty_invalid_and_untrusted_payloads(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    payload: dict[str, str | None],
) -> None:
    user = create_subject_user(auth_engine, "invalid-update@example.edu")
    subject = create_subject(
        auth_client,
        subject_headers(user, auth_settings),
    )

    response = auth_client.patch(
        f"{SUBJECTS_URL}/{subject['id']}",
        headers=subject_headers(user, auth_settings),
        json=payload,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_duplicate_name_update_returns_conflict(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user = create_subject_user(auth_engine, "update-duplicate@example.edu")
    headers = subject_headers(user, auth_settings)
    create_subject(auth_client, headers, "Biology")
    subject = create_subject(auth_client, headers, "Chemistry")

    response = auth_client.patch(
        f"{SUBJECTS_URL}/{subject['id']}",
        headers=headers,
        json={"name": "Biology"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "subject_name_conflict"


def test_owner_can_delete_subject_and_it_disappears_from_list(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user = create_subject_user(auth_engine, "deleter@example.edu")
    headers = subject_headers(user, auth_settings)
    subject = create_subject(auth_client, headers)

    response = auth_client.delete(
        f"{SUBJECTS_URL}/{subject['id']}",
        headers=headers,
    )

    assert response.status_code == 204
    assert response.content == b""
    listing = auth_client.get(SUBJECTS_URL, headers=headers)
    assert listing.status_code == 200
    assert listing.json()["data"]["items"] == []
    assert listing.json()["data"]["pagination"]["total"] == 0


def test_user_cannot_delete_another_users_subject(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner = create_subject_user(auth_engine, "delete-owner@example.edu")
    other = create_subject_user(auth_engine, "delete-other@example.edu")
    subject = create_subject(
        auth_client,
        subject_headers(owner, auth_settings),
    )

    response = auth_client.delete(
        f"{SUBJECTS_URL}/{subject['id']}",
        headers=subject_headers(other, auth_settings),
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert auth_client.get(
        f"{SUBJECTS_URL}/{subject['id']}",
        headers=subject_headers(owner, auth_settings),
    ).status_code == 200


def test_subject_deletion_cascades_lecture_data_and_preserves_revision_plan(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user = create_subject_user(auth_engine, "cascade@example.edu")
    headers = subject_headers(user, auth_settings)
    subject_data = create_subject(auth_client, headers)
    subject_id = UUID(subject_data["id"])

    with Session(auth_engine) as db:
        lecture = Lecture(
            subject_id=subject_id,
            title="Cell structure",
        )
        db.add(lecture)
        db.flush()
        audio_key = (
            f"users/{user.id.hex}/lectures/{lecture.id.hex}/"
            f"{uuid4().hex}.wav"
        )
        lecture.audio_object_key = audio_key
        transcript = Transcript(
            lecture_id=lecture.id,
            processing_version=1,
            text="Cells are basic units.",
            segments=[],
        )
        quiz = Quiz(
            user_id=user.id,
            lecture_id=lecture.id,
            title="Cell quiz",
            status="ready",
            generation_version=1,
        )
        flashcard = Flashcard(
            user_id=user.id,
            lecture_id=lecture.id,
            front="What is a cell?",
            back="The basic unit of life.",
        )
        performance = TopicPerformance(
            user_id=user.id,
            subject_id=subject_id,
            scope_key=subject_id,
            topic_key="cell",
            mastery_score=Decimal("0.500"),
            evidence_count=1,
        )
        plan = RevisionPlan(
            user_id=user.id,
            subject_id=subject_id,
            title="Biology revision",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 7),
            status="active",
        )
        db.add_all([transcript, quiz, flashcard, performance, plan])
        db.flush()
        note = Note(
            lecture_id=lecture.id,
            transcript_id=transcript.id,
            processing_version=1,
            summary="Cell summary",
            key_points=[],
            definitions=[],
            source_refs=[],
        )
        db.add(note)
        db.commit()
        lecture_id = lecture.id
        transcript_id = transcript.id
        note_id = note.id
        quiz_id = quiz.id
        flashcard_id = flashcard.id
        performance_id = performance.id
        plan_id = plan.id
    audio_path = auth_settings.audio_upload_dir.joinpath(*audio_key.split("/"))
    audio_path.parent.mkdir(parents=True)
    audio_path.write_bytes(b"test-audio")

    response = auth_client.delete(
        f"{SUBJECTS_URL}/{subject_id}",
        headers=headers,
    )

    assert response.status_code == 204
    assert not audio_path.exists()
    with Session(auth_engine) as db:
        assert db.get(Subject, subject_id) is None
        assert db.get(Lecture, lecture_id) is None
        assert db.get(Transcript, transcript_id) is None
        assert db.get(Note, note_id) is None
        assert db.get(Quiz, quiz_id) is None
        assert db.get(Flashcard, flashcard_id) is None
        assert db.get(TopicPerformance, performance_id) is None
        retained_plan = db.get(RevisionPlan, plan_id)
        assert retained_plan is not None
        assert retained_plan.subject_id is None


def test_subject_delete_preserves_rows_when_audio_cleanup_is_unavailable(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user = create_subject_user(auth_engine, "audio-subject@example.edu")
    headers = subject_headers(user, auth_settings)
    subject_data = create_subject(auth_client, headers)
    subject_id = UUID(subject_data["id"])
    with Session(auth_engine) as db:
        lecture = Lecture(
            subject_id=subject_id,
            title="Lecture with audio",
        )
        db.add(lecture)
        db.flush()
        audio_key = (
            f"users/{user.id.hex}/lectures/{lecture.id.hex}/"
            f"{uuid4().hex}.wav"
        )
        lecture.audio_object_key = audio_key
        db.commit()
        lecture_id = lecture.id
    auth_settings.audio_upload_dir.joinpath(*audio_key.split("/")).mkdir(
        parents=True,
    )

    response = auth_client.delete(
        f"{SUBJECTS_URL}/{subject_id}",
        headers=headers,
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "storage_unavailable"
    with Session(auth_engine) as db:
        assert db.get(Subject, subject_id) is not None
        assert db.get(Lecture, lecture_id) is not None


def test_audio_cleanup_rejects_unsafe_keys_and_is_idempotent(
    auth_settings: Settings,
    tmp_path: Path,
) -> None:
    from app.services import file_service

    storage = file_service.get_audio_storage(
        auth_settings.model_copy(update={"audio_upload_dir": tmp_path}),
    )
    owner_id = uuid4()
    lecture_id = uuid4()
    for key in ("../outside.wav", r"..\outside.wav", "C:/outside.wav"):
        with pytest.raises(file_service.AudioStorageError):
            storage.delete_object(
                key,
                owner_id=owner_id,
                lecture_id=lecture_id,
            )

    missing_key = (
        f"users/{owner_id.hex}/lectures/{lecture_id.hex}/"
        f"{uuid4().hex}.wav"
    )
    storage.delete_object(
        missing_key,
        owner_id=owner_id,
        lecture_id=lecture_id,
    )
