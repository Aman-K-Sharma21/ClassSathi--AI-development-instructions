from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import create_access_token
from app.models import Lecture, Subject, TutorConversation, TutorMessage, User
from app.services.tutor_service import (
    TutorConversationNotFound,
    TutorLectureNotFound,
    create_tutor_conversation,
    get_tutor_conversation,
    list_tutor_conversations,
    list_tutor_messages,
)


FIXED_NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
CONVERSATION_KEYS = {
    "id",
    "lecture_id",
    "title",
    "created_at",
    "updated_at",
}
MESSAGE_KEYS = {
    "id",
    "role",
    "content",
    "source_refs",
    "created_at",
}


def _headers(user: User, settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user.id, settings)}",
    }


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _create_owner_lecture(
    engine: Engine,
    email: str,
    *,
    lecture_title: str = "Tutor lecture",
) -> tuple[User, UUID]:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Tutor route test user",
    )
    with Session(engine) as db:
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title=lecture_title,
            processing_status="ready",
            processing_stage="notes_complete",
            processing_attempt=1,
            processing_version=1,
        )
        db.add(lecture)
        db.commit()
        db.refresh(user)
        return user, lecture.id


def _create_conversation(
    engine: Engine,
    *,
    user_id: UUID,
    lecture_id: UUID,
    title: str | None = "Conversation",
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> UUID:
    timestamp = created_at or FIXED_NOW
    with Session(engine) as db:
        conversation = TutorConversation(
            user_id=user_id,
            lecture_id=lecture_id,
            title=title,
            created_at=timestamp,
            updated_at=updated_at or timestamp,
        )
        db.add(conversation)
        db.commit()
        return conversation.id


def _create_message(
    engine: Engine,
    *,
    conversation_id: UUID,
    role: str,
    content: str,
    source_refs: list[dict[str, object]] | None = None,
    created_at: datetime | None = None,
) -> UUID:
    with Session(engine) as db:
        message = TutorMessage(
            conversation_id=conversation_id,
            role=role,
            content=content,
            source_refs=source_refs if source_refs is not None else [],
            created_at=created_at or FIXED_NOW,
        )
        db.add(message)
        db.commit()
        return message.id


def _conversation_count(engine: Engine) -> int:
    with Session(engine) as db:
        return (
            db.scalar(
                select(func.count()).select_from(TutorConversation)
            )
            or 0
        )


def _assert_safe_conversation(
    item: dict[str, object],
    owner_id: UUID,
) -> None:
    assert set(item) == CONVERSATION_KEYS
    assert str(owner_id) not in item.values()
    for forbidden in ("user_id", "messages"):
        assert forbidden not in item


def _assert_safe_message(item: dict[str, object]) -> None:
    assert set(item) == MESSAGE_KEYS
    for forbidden in ("user_id", "conversation_id"):
        assert forbidden not in item


def test_create_tutor_conversation_for_owned_lecture(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id = _create_owner_lecture(
        auth_engine,
        "tutor-create-owner@example.edu",
    )
    headers = _headers(owner, auth_settings)
    url = f"/api/v1/lectures/{lecture_id}/tutor/conversations"

    response = auth_client.post(
        url,
        headers=headers,
        json={"title": "  Cell questions  "},
    )
    assert response.status_code == 201
    assert set(response.json()) == {"data"}
    data = response.json()["data"]
    _assert_safe_conversation(data, owner.id)
    assert data["lecture_id"] == str(lecture_id)
    assert data["title"] == "Cell questions"
    assert _parse_timestamp(data["created_at"]).utcoffset() == timedelta(0)
    assert _parse_timestamp(data["updated_at"]).utcoffset() == timedelta(0)
    for forbidden in ("user_id", str(owner.id), "messages"):
        assert forbidden not in response.text

    no_body = auth_client.post(url, headers=headers)
    empty_body = auth_client.post(url, headers=headers, json={})
    whitespace_title = auth_client.post(
        url,
        headers=headers,
        json={"title": "   "},
    )
    for result in (no_body, empty_body, whitespace_title):
        assert result.status_code == 201
        assert result.json()["data"]["title"] is None

    with Session(auth_engine) as db:
        rows = list(db.scalars(select(TutorConversation)))
        assert len(rows) == 4
        assert all(row.user_id == owner.id for row in rows)
        assert all(row.lecture_id == lecture_id for row in rows)

    for payload in (
        {"title": "x" * 201},
        {"title": 123},
        {"title": "Valid", "unknown": True},
    ):
        invalid = auth_client.post(url, headers=headers, json=payload)
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"
    assert _conversation_count(auth_engine) == 4


def test_create_tutor_conversation_rejects_unowned_lecture(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id = _create_owner_lecture(
        auth_engine,
        "tutor-create-owned@example.edu",
    )
    other, _ = _create_owner_lecture(
        auth_engine,
        "tutor-create-other@example.edu",
    )

    unowned = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/tutor/conversations",
        headers=_headers(other, auth_settings),
        json={"title": "Not mine"},
    )
    missing = auth_client.post(
        f"/api/v1/lectures/{uuid4()}/tutor/conversations",
        headers=_headers(owner, auth_settings),
    )

    for response in (unowned, missing):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
    assert _conversation_count(auth_engine) == 0


def test_list_tutor_conversations_is_owner_scoped_filtered_and_paginated(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id = _create_owner_lecture(
        auth_engine,
        "tutor-list-owner@example.edu",
    )
    _, second_lecture_id = _create_owner_lecture(
        auth_engine,
        "tutor-list-owner-second@example.edu",
    )
    other, other_lecture_id = _create_owner_lecture(
        auth_engine,
        "tutor-list-other@example.edu",
    )
    # The second lecture from the other helper user is not owned by owner.
    with Session(auth_engine) as db:
        second_subject = Subject(
            user_id=owner.id,
            name=f"Owner subject {uuid4()}",
        )
        db.add(second_subject)
        db.flush()
        own_second_lecture = Lecture(
            subject_id=second_subject.id,
            title="Owned second lecture",
            processing_status="ready",
            processing_stage="notes_complete",
            processing_attempt=1,
            processing_version=1,
        )
        db.add(own_second_lecture)
        db.commit()
        own_second_lecture_id = own_second_lecture.id
    other_card_conversation = _create_conversation(
        auth_engine,
        user_id=other.id,
        lecture_id=other_lecture_id,
        title="Other user conversation",
    )
    first_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
        title="First",
        updated_at=FIXED_NOW - timedelta(hours=3),
    )
    second_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
        title="Second",
        updated_at=FIXED_NOW - timedelta(hours=2),
    )
    third_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=own_second_lecture_id,
        title="Third",
        updated_at=FIXED_NOW - timedelta(hours=1),
    )
    tie_low_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=own_second_lecture_id,
        title="Tie low",
        updated_at=FIXED_NOW,
    )
    tie_high_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=own_second_lecture_id,
        title="Tie high",
        updated_at=FIXED_NOW,
    )
    del second_lecture_id
    headers = _headers(owner, auth_settings)

    full = auth_client.get("/api/v1/tutor/conversations", headers=headers)
    assert full.status_code == 200
    full_data = full.json()["data"]
    assert set(full_data) == {"items", "pagination"}
    assert full_data["pagination"] == {"limit": 20, "offset": 0, "total": 5}
    tie_expected = sorted(
        [str(tie_low_id), str(tie_high_id)],
        reverse=True,
    )
    expected_order = tie_expected + [str(third_id), str(second_id), str(first_id)]
    assert [item["id"] for item in full_data["items"]] == expected_order
    for item in full_data["items"]:
        _assert_safe_conversation(item, owner.id)
    assert str(other_card_conversation) not in full.text
    assert "Other user conversation" not in full.text

    filtered = auth_client.get(
        f"/api/v1/tutor/conversations?lecture_id={lecture_id}",
        headers=headers,
    )
    assert filtered.status_code == 200
    filtered_data = filtered.json()["data"]
    assert filtered_data["pagination"] == {
        "limit": 20,
        "offset": 0,
        "total": 2,
    }
    assert [item["id"] for item in filtered_data["items"]] == [
        str(second_id),
        str(first_id),
    ]
    assert all(
        item["lecture_id"] == str(lecture_id)
        for item in filtered_data["items"]
    )

    page_one = auth_client.get(
        "/api/v1/tutor/conversations?limit=2&offset=0",
        headers=headers,
    )
    page_two = auth_client.get(
        "/api/v1/tutor/conversations?limit=2&offset=2",
        headers=headers,
    )
    page_three = auth_client.get(
        "/api/v1/tutor/conversations?limit=2&offset=4",
        headers=headers,
    )
    combined = [
        item["id"]
        for response in (page_one, page_two, page_three)
        for item in response.json()["data"]["items"]
    ]
    assert combined == expected_order
    assert page_one.json()["data"]["pagination"] == {
        "limit": 2,
        "offset": 0,
        "total": 5,
    }
    assert page_two.json()["data"]["pagination"] == {
        "limit": 2,
        "offset": 2,
        "total": 5,
    }

    unowned_filter = auth_client.get(
        f"/api/v1/tutor/conversations?lecture_id={other_lecture_id}",
        headers=headers,
    )
    assert unowned_filter.status_code == 404
    assert unowned_filter.json()["error"]["code"] == "not_found"

    for query in ("limit=0", "limit=101", "offset=-1", "lecture_id=bad"):
        invalid = auth_client.get(
            f"/api/v1/tutor/conversations?{query}",
            headers=headers,
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"


def test_get_tutor_conversation_is_owner_scoped(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id = _create_owner_lecture(
        auth_engine,
        "tutor-detail-owner@example.edu",
    )
    other, other_lecture_id = _create_owner_lecture(
        auth_engine,
        "tutor-detail-other@example.edu",
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
        title="Owned conversation",
    )
    other_conversation_id = _create_conversation(
        auth_engine,
        user_id=other.id,
        lecture_id=other_lecture_id,
        title="Other conversation",
    )

    owned = auth_client.get(
        f"/api/v1/tutor/conversations/{conversation_id}",
        headers=_headers(owner, auth_settings),
    )
    assert owned.status_code == 200
    assert set(owned.json()) == {"data"}
    data = owned.json()["data"]
    _assert_safe_conversation(data, owner.id)
    assert data["id"] == str(conversation_id)
    assert data["lecture_id"] == str(lecture_id)
    assert data["title"] == "Owned conversation"
    for forbidden in ("user_id", str(owner.id), "messages"):
        assert forbidden not in owned.text

    foreign = auth_client.get(
        f"/api/v1/tutor/conversations/{other_conversation_id}",
        headers=_headers(owner, auth_settings),
    )
    missing = auth_client.get(
        f"/api/v1/tutor/conversations/{uuid4()}",
        headers=_headers(owner, auth_settings),
    )
    for response in (foreign, missing):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
    assert "Other conversation" not in foreign.text


def test_get_tutor_messages_returns_chronological_paginated_history(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id = _create_owner_lecture(
        auth_engine,
        "tutor-messages-owner@example.edu",
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )
    empty_conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
        title="Empty",
    )
    source_refs = [
        {"lecture_id": str(lecture_id), "start_seconds": 0.0, "end_seconds": 2.0}
    ]
    first_id = _create_message(
        auth_engine,
        conversation_id=conversation_id,
        role="user",
        content="First question",
        created_at=FIXED_NOW,
    )
    second_id = _create_message(
        auth_engine,
        conversation_id=conversation_id,
        role="assistant",
        content="Second answer",
        source_refs=source_refs,
        created_at=FIXED_NOW + timedelta(seconds=1),
    )
    third_id = _create_message(
        auth_engine,
        conversation_id=conversation_id,
        role="user",
        content="Third question",
        created_at=FIXED_NOW + timedelta(seconds=2),
    )
    headers = _headers(owner, auth_settings)
    url = f"/api/v1/tutor/conversations/{conversation_id}/messages"

    full = auth_client.get(url, headers=headers)
    assert full.status_code == 200
    assert set(full.json()) == {"data"}
    data = full.json()["data"]
    assert set(data) == {"items", "pagination"}
    assert data["pagination"] == {"limit": 20, "offset": 0, "total": 3}
    assert [item["id"] for item in data["items"]] == [
        str(first_id),
        str(second_id),
        str(third_id),
    ]
    assert [item["role"] for item in data["items"]] == [
        "user",
        "assistant",
        "user",
    ]
    for item in data["items"]:
        _assert_safe_message(item)
    assert data["items"][0]["source_refs"] == []
    assert data["items"][1]["source_refs"] == source_refs
    assert _parse_timestamp(data["items"][0]["created_at"]) == FIXED_NOW

    page_one = auth_client.get(f"{url}?limit=2&offset=0", headers=headers)
    page_two = auth_client.get(f"{url}?limit=2&offset=2", headers=headers)
    combined = page_one.json()["data"]["items"] + page_two.json()["data"]["items"]
    assert [item["id"] for item in combined] == [
        str(first_id),
        str(second_id),
        str(third_id),
    ]
    assert page_one.json()["data"]["pagination"] == {
        "limit": 2,
        "offset": 0,
        "total": 3,
    }
    assert page_two.json()["data"]["pagination"] == {
        "limit": 2,
        "offset": 2,
        "total": 3,
    }

    empty = auth_client.get(
        f"/api/v1/tutor/conversations/{empty_conversation_id}/messages",
        headers=headers,
    )
    assert empty.status_code == 200
    assert empty.json()["data"] == {
        "items": [],
        "pagination": {"limit": 20, "offset": 0, "total": 0},
    }

    for query in ("limit=0", "limit=101", "offset=-1"):
        invalid = auth_client.get(f"{url}?{query}", headers=headers)
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"


def test_message_history_blocks_other_users_conversation(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id = _create_owner_lecture(
        auth_engine,
        "tutor-messages-foreign-owner@example.edu",
    )
    other, _ = _create_owner_lecture(
        auth_engine,
        "tutor-messages-foreign-other@example.edu",
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )
    _create_message(
        auth_engine,
        conversation_id=conversation_id,
        role="assistant",
        content="Private tutor answer",
    )

    foreign = auth_client.get(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=_headers(other, auth_settings),
    )
    missing = auth_client.get(
        f"/api/v1/tutor/conversations/{uuid4()}/messages",
        headers=_headers(owner, auth_settings),
    )

    for response in (foreign, missing):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
    assert "Private tutor answer" not in foreign.text


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", f"/api/v1/lectures/{uuid4()}/tutor/conversations"),
        ("GET", "/api/v1/tutor/conversations"),
        ("GET", f"/api/v1/tutor/conversations/{uuid4()}"),
        ("GET", f"/api/v1/tutor/conversations/{uuid4()}/messages"),
    ],
)
def test_tutor_routes_require_authentication(
    auth_client: TestClient,
    method: str,
    path: str,
) -> None:
    response = auth_client.request(method, path)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_tutor_service_is_owner_scoped(
    auth_engine: Engine,
) -> None:
    owner, lecture_id = _create_owner_lecture(
        auth_engine,
        "tutor-service-owner@example.edu",
    )
    other, other_lecture_id = _create_owner_lecture(
        auth_engine,
        "tutor-service-other@example.edu",
    )
    with Session(auth_engine) as db:
        created = create_tutor_conversation(
            db,
            owner.id,
            lecture_id,
            title="Service conversation",
            now=FIXED_NOW,
        )
        conversation_id = created.id
        assert created.user_id == owner.id
        assert created.lecture_id == lecture_id
        assert created.created_at == FIXED_NOW

        fetched = get_tutor_conversation(db, owner.id, conversation_id)
        assert fetched.id == conversation_id

        conversations, total = list_tutor_conversations(
            db,
            owner.id,
            limit=20,
            offset=0,
        )
        assert total == 1
        assert [item.id for item in conversations] == [conversation_id]
        other_conversations, other_total = list_tutor_conversations(
            db,
            other.id,
            limit=20,
            offset=0,
        )
        assert other_total == 0
        assert other_conversations == []

        with pytest.raises(TutorConversationNotFound):
            get_tutor_conversation(db, other.id, conversation_id)
        with pytest.raises(TutorConversationNotFound):
            list_tutor_messages(db, other.id, conversation_id, limit=20, offset=0)

        first_message = TutorMessage(
            conversation_id=conversation_id,
            role="user",
            content="Service question",
            created_at=FIXED_NOW,
        )
        second_message = TutorMessage(
            conversation_id=conversation_id,
            role="assistant",
            content="Service answer",
            created_at=FIXED_NOW + timedelta(seconds=1),
        )
        db.add_all([second_message, first_message])
        db.commit()

        messages, message_total = list_tutor_messages(
            db,
            owner.id,
            conversation_id,
            limit=20,
            offset=0,
        )
        assert message_total == 2
        assert [message.content for message in messages] == [
            "Service question",
            "Service answer",
        ]

        with pytest.raises(TutorLectureNotFound):
            create_tutor_conversation(
                db,
                owner.id,
                other_lecture_id,
            )
