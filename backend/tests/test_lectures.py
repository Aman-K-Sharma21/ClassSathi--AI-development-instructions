from datetime import date
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import create_access_token
from app.models import (
    Lecture,
    Note,
    RevisionPlan,
    RevisionTask,
    Subject,
    Transcript,
    User,
)

SUBJECTS_URL = "/api/v1/subjects"
LECTURES_URL = "/api/v1/lectures"


def create_lecture_context(engine: Engine, email: str) -> tuple[User, Subject]:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Lecture API test user",
    )
    with Session(engine) as db:
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name="Biology")
        db.add(subject)
        db.commit()
        db.refresh(user)
        db.refresh(subject)
        return user, subject


def lecture_headers(user: User, settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user.id, settings)}",
    }


def create_lecture(
    client: TestClient,
    headers: dict[str, str],
    subject_id: UUID,
    title: str = "Cell structure",
) -> dict[str, object]:
    response = client.post(
        f"{SUBJECTS_URL}/{subject_id}/lectures",
        headers=headers,
        json={"title": title},
    )
    assert response.status_code == 201
    return response.json()["data"]


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("POST", f"{SUBJECTS_URL}/{uuid4()}/lectures", {"title": "Lecture"}),
        ("GET", f"{SUBJECTS_URL}/{uuid4()}/lectures", None),
        ("GET", f"{LECTURES_URL}/{uuid4()}", None),
        ("PATCH", f"{LECTURES_URL}/{uuid4()}", {"title": "Updated"}),
        ("DELETE", f"{LECTURES_URL}/{uuid4()}", None),
    ],
)
def test_all_lecture_routes_require_authentication(
    auth_client: TestClient,
    method: str,
    path: str,
    payload: dict[str, str] | None,
) -> None:
    response = auth_client.request(method, path, json=payload)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_create_lecture_in_owned_subject_returns_safe_response(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user, subject = create_lecture_context(auth_engine, "create-lecture@example.edu")
    response = auth_client.post(
        f"{SUBJECTS_URL}/{subject.id}/lectures",
        headers=lecture_headers(user, auth_settings),
        json={
            "title": "  Cell structure  ",
            "description": "  Week 1  ",
            "recorded_at": "2026-12-23T09:00:00Z",
        },
    )

    assert response.status_code == 201
    data = response.json()["data"]
    assert data["title"] == "Cell structure"
    assert data["description"] == "Week 1"
    assert data["subject_id"] == str(subject.id)
    assert data["recorded_at"] == "2026-12-23T09:00:00Z"
    assert data["processing_status"] == "awaiting_upload"
    assert set(data) == {
        "id",
        "subject_id",
        "title",
        "description",
        "recorded_at",
        "processing_status",
        "created_at",
        "updated_at",
    }
    assert "audio_object_key" not in data
    assert "audio_content_type" not in data

    with Session(auth_engine) as db:
        lecture = db.get(Lecture, UUID(data["id"]))
        assert lecture is not None
        assert lecture.subject_id == subject.id


def test_cannot_create_lecture_under_another_users_subject(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user, _ = create_lecture_context(auth_engine, "create-owner@example.edu")
    _, other_subject = create_lecture_context(
        auth_engine,
        "create-other@example.edu",
    )

    response = auth_client.post(
        f"{SUBJECTS_URL}/{other_subject.id}/lectures",
        headers=lecture_headers(user, auth_settings),
        json={"title": "Private lecture"},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize(
    "payload",
    [
        {"title": ""},
        {"title": "   "},
        {"title": "x" * 201},
        {"title": "Lecture", "description": "x" * 5001},
        {"title": "Lecture", "recorded_at": "2026-12-23T09:00:00"},
        {"title": "Lecture", "recorded_at": "2026-12-23T09:00:00+05:30"},
        {"title": "Lecture", "user_id": str(uuid4())},
    ],
)
def test_create_rejects_invalid_or_untrusted_fields(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    payload: dict[str, object],
) -> None:
    user, subject = create_lecture_context(
        auth_engine,
        f"invalid-create-{uuid4()}@example.edu",
    )

    response = auth_client.post(
        f"{SUBJECTS_URL}/{subject.id}/lectures",
        headers=lecture_headers(user, auth_settings),
        json=payload,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_invalid_and_nonexistent_subject_ids_are_handled(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user, _ = create_lecture_context(auth_engine, "subject-id@example.edu")
    headers = lecture_headers(user, auth_settings)

    malformed = auth_client.post(
        f"{SUBJECTS_URL}/not-a-uuid/lectures",
        headers=headers,
        json={"title": "Lecture"},
    )
    missing = auth_client.post(
        f"{SUBJECTS_URL}/{uuid4()}/lectures",
        headers=headers,
        json={"title": "Lecture"},
    )

    assert malformed.status_code == 422
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_list_lectures_is_subject_owner_scoped_and_paginated(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, subject = create_lecture_context(auth_engine, "list-owner@example.edu")
    other, other_subject = create_lecture_context(
        auth_engine,
        "list-other@example.edu",
    )
    headers = lecture_headers(owner, auth_settings)
    create_lecture(auth_client, headers, subject.id, "Lecture A")
    create_lecture(auth_client, headers, subject.id, "Lecture B")
    create_lecture(
        auth_client,
        lecture_headers(other, auth_settings),
        other_subject.id,
        "Private lecture",
    )

    response = auth_client.get(
        f"{SUBJECTS_URL}/{subject.id}/lectures",
        headers=headers,
        params={"limit": 1, "offset": 1},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["pagination"] == {"limit": 1, "offset": 1, "total": 2}
    assert len(data["items"]) == 1
    assert data["items"][0]["subject_id"] == str(subject.id)
    assert data["items"][0]["title"] in {"Lecture A", "Lecture B"}


def test_cannot_list_lectures_for_another_users_subject(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user, _ = create_lecture_context(auth_engine, "list-denied@example.edu")
    _, other_subject = create_lecture_context(
        auth_engine,
        "list-denied-other@example.edu",
    )

    response = auth_client.get(
        f"{SUBJECTS_URL}/{other_subject.id}/lectures",
        headers=lecture_headers(user, auth_settings),
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 101}, {"offset": -1}],
)
def test_list_validates_pagination(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    params: dict[str, int],
) -> None:
    user, subject = create_lecture_context(
        auth_engine,
        f"pagination-{uuid4()}@example.edu",
    )

    response = auth_client.get(
        f"{SUBJECTS_URL}/{subject.id}/lectures",
        headers=lecture_headers(user, auth_settings),
        params=params,
    )

    assert response.status_code == 422


def test_owner_can_retrieve_lecture_and_other_user_sees_not_found(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, subject = create_lecture_context(auth_engine, "reader@example.edu")
    other, _ = create_lecture_context(auth_engine, "reader-other@example.edu")
    lecture = create_lecture(
        auth_client,
        lecture_headers(owner, auth_settings),
        subject.id,
    )
    other_headers = lecture_headers(other, auth_settings)

    own_response = auth_client.get(
        f"{LECTURES_URL}/{lecture['id']}",
        headers=lecture_headers(owner, auth_settings),
    )
    other_response = auth_client.get(
        f"{LECTURES_URL}/{lecture['id']}",
        headers=other_headers,
    )
    missing_response = auth_client.get(
        f"{LECTURES_URL}/{uuid4()}",
        headers=other_headers,
    )

    assert own_response.status_code == 200
    assert own_response.json()["data"]["id"] == lecture["id"]
    assert other_response.status_code == 404
    assert missing_response.status_code == 404
    assert other_response.json()["error"]["code"] == "not_found"
    assert missing_response.json()["error"]["code"] == "not_found"


def test_owner_can_update_lecture_metadata(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user, subject = create_lecture_context(auth_engine, "update-lecture@example.edu")
    headers = lecture_headers(user, auth_settings)
    lecture = create_lecture(auth_client, headers, subject.id)

    response = auth_client.patch(
        f"{LECTURES_URL}/{lecture['id']}",
        headers=headers,
        json={
            "title": "  Cell function  ",
            "description": None,
            "recorded_at": "2026-12-24T10:00:00Z",
        },
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["title"] == "Cell function"
    assert data["description"] is None
    assert data["recorded_at"] == "2026-12-24T10:00:00Z"
    assert data["subject_id"] == str(subject.id)


def test_user_cannot_update_another_users_lecture(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, subject = create_lecture_context(auth_engine, "update-owner@example.edu")
    other, _ = create_lecture_context(auth_engine, "update-other@example.edu")
    lecture = create_lecture(
        auth_client,
        lecture_headers(owner, auth_settings),
        subject.id,
    )

    response = auth_client.patch(
        f"{LECTURES_URL}/{lecture['id']}",
        headers=lecture_headers(other, auth_settings),
        json={"title": "Unauthorized"},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_lecture_subject_association_cannot_be_transferred(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, subject = create_lecture_context(auth_engine, "transfer-owner@example.edu")
    _, other_subject = create_lecture_context(
        auth_engine,
        "transfer-other@example.edu",
    )
    headers = lecture_headers(owner, auth_settings)
    lecture = create_lecture(auth_client, headers, subject.id)

    response = auth_client.patch(
        f"{LECTURES_URL}/{lecture['id']}",
        headers=headers,
        json={"subject_id": str(other_subject.id)},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    current = auth_client.get(
        f"{LECTURES_URL}/{lecture['id']}",
        headers=headers,
    )
    assert current.status_code == 200
    assert current.json()["data"]["subject_id"] == str(subject.id)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"title": ""},
        {"title": "   "},
        {"title": None},
        {"title": "x" * 201},
        {"description": "x" * 5001},
        {"recorded_at": "2026-12-24T10:00:00"},
        {"recorded_at": "2026-12-24T10:00:00+05:30"},
        {"subject_id": str(uuid4())},
    ],
)
def test_update_rejects_empty_invalid_and_untrusted_payloads(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    payload: dict[str, object],
) -> None:
    user, subject = create_lecture_context(
        auth_engine,
        f"invalid-update-{uuid4()}@example.edu",
    )
    headers = lecture_headers(user, auth_settings)
    lecture = create_lecture(auth_client, headers, subject.id)

    response = auth_client.patch(
        f"{LECTURES_URL}/{lecture['id']}",
        headers=headers,
        json=payload,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_metadata_update_is_rejected_during_active_processing(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user, subject = create_lecture_context(auth_engine, "processing-update@example.edu")
    headers = lecture_headers(user, auth_settings)
    lecture_data = create_lecture(auth_client, headers, subject.id)
    lecture_id = UUID(lecture_data["id"])
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.processing_status = "transcribing"
        db.commit()

    response = auth_client.patch(
        f"{LECTURES_URL}/{lecture_id}",
        headers=headers,
        json={"title": "Updated title"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "lecture_processing"


def test_delete_without_audio_cascades_private_data_and_nulls_optional_reference(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user, subject = create_lecture_context(auth_engine, "delete-cascade@example.edu")
    headers = lecture_headers(user, auth_settings)
    lecture_data = create_lecture(auth_client, headers, subject.id)
    lecture_id = UUID(lecture_data["id"])

    with Session(auth_engine) as db:
        transcript = Transcript(
            lecture_id=lecture_id,
            processing_version=1,
            text="Lecture transcript.",
            segments=[],
        )
        db.add(transcript)
        db.flush()
        note = Note(
            lecture_id=lecture_id,
            transcript_id=transcript.id,
            processing_version=1,
            summary="Lecture summary.",
            key_points=[],
            definitions=[],
            source_refs=[],
        )
        plan = RevisionPlan(
            user_id=user.id,
            subject_id=subject.id,
            title="Review biology",
            start_date=date(2026, 12, 25),
            end_date=date(2026, 12, 31),
            status="active",
        )
        db.add_all([note, plan])
        db.flush()
        task = RevisionTask(
            revision_plan_id=plan.id,
            lecture_id=lecture_id,
            title="Review the transcript",
            task_type="review",
            scheduled_for=date(2026, 12, 26),
            status="pending",
            position=0,
        )
        db.add(task)
        db.commit()
        transcript_id = transcript.id
        note_id = note.id
        plan_id = plan.id
        task_id = task.id

    response = auth_client.delete(
        f"{LECTURES_URL}/{lecture_id}",
        headers=headers,
    )

    assert response.status_code == 204
    assert response.content == b""
    with Session(auth_engine) as db:
        assert db.get(Lecture, lecture_id) is None
        assert db.get(Transcript, transcript_id) is None
        assert db.get(Note, note_id) is None
        assert db.get(RevisionPlan, plan_id) is not None
        retained_task = db.get(RevisionTask, task_id)
        assert retained_task is not None
        assert retained_task.lecture_id is None


def test_user_cannot_delete_another_users_lecture(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, subject = create_lecture_context(auth_engine, "delete-owner@example.edu")
    other, _ = create_lecture_context(auth_engine, "delete-other@example.edu")
    lecture = create_lecture(
        auth_client,
        lecture_headers(owner, auth_settings),
        subject.id,
    )

    response = auth_client.delete(
        f"{LECTURES_URL}/{lecture['id']}",
        headers=lecture_headers(other, auth_settings),
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert auth_client.get(
        f"{LECTURES_URL}/{lecture['id']}",
        headers=lecture_headers(owner, auth_settings),
    ).status_code == 200


def test_audio_cleanup_is_scoped_and_idempotent(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    from app.services import file_service

    user, subject = create_lecture_context(auth_engine, "audio-delete@example.edu")
    headers = lecture_headers(user, auth_settings)
    lecture_data = create_lecture(auth_client, headers, subject.id)
    lecture_id = UUID(lecture_data["id"])
    audio_key = (
        f"users/{user.id.hex}/lectures/{lecture_id.hex}/"
        f"{uuid4().hex}.wav"
    )
    audio_path = auth_settings.audio_upload_dir.joinpath(*audio_key.split("/"))
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.audio_object_key = audio_key
        db.commit()

    audio_path.parent.mkdir(parents=True)
    audio_path.write_bytes(b"test-audio")
    unrelated_path = audio_path.parent / "unrelated.wav"
    unrelated_path.write_bytes(b"keep")

    response = auth_client.delete(
        f"{LECTURES_URL}/{lecture_id}",
        headers=headers,
    )

    assert response.status_code == 204
    assert not audio_path.exists()
    assert unrelated_path.read_bytes() == b"keep"
    storage = file_service.get_audio_storage(auth_settings)
    storage.delete_object(
        audio_key,
        owner_id=user.id,
        lecture_id=lecture_id,
    )


def test_audio_cleanup_failure_preserves_lecture_database_row(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user, subject = create_lecture_context(auth_engine, "audio-failure@example.edu")
    headers = lecture_headers(user, auth_settings)
    lecture_data = create_lecture(auth_client, headers, subject.id)
    lecture_id = UUID(lecture_data["id"])
    audio_key = (
        f"users/{user.id.hex}/lectures/{lecture_id.hex}/"
        f"{uuid4().hex}.wav"
    )
    audio_path = auth_settings.audio_upload_dir.joinpath(*audio_key.split("/"))
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.audio_object_key = audio_key
        db.commit()
    audio_path.mkdir(parents=True)

    response = auth_client.delete(
        f"{LECTURES_URL}/{lecture_id}",
        headers=headers,
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "storage_unavailable"
    with Session(auth_engine) as db:
        retained = db.get(Lecture, lecture_id)
        assert retained is not None
        assert retained.audio_object_key == audio_key
