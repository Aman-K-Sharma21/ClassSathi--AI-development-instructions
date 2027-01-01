import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.security import create_access_token
from app.models import Flashcard, Lecture, Subject, Transcript, User
from app.models.flashcard import FlashcardReview
from app.services.ai_service import (
    AIExternalProcessingDisabled,
    AIInvalidOutput,
    AIProviderRejected,
    AIProviderUnavailable,
    AIRateLimited,
    AITimeout,
    AIResult,
)
from app.services.flashcard_service import FlashcardPersistenceError


CARD_KEYS = {"id", "lecture_id", "front", "back", "due_at", "source_refs"}
SOURCE_REF_KEYS = {"start_seconds", "end_seconds"}
FIXED_NOW = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)


class StaticFlashcardAIProvider:
    provider_name = "test-flashcard-ai"

    def __init__(
        self,
        *,
        payload: dict[str, object] | None = None,
        errors: list[Exception | None] | None = None,
    ) -> None:
        self.payload = payload
        self.errors = list(errors or [])
        self.calls = 0

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        json_mode: bool = False,
        json_schema: dict[str, object] | None = None,
        json_schema_name: str = "schema",
        model: str | None = None,
        temperature: float | None = None,
    ) -> AIResult:
        del prompt, system_prompt, json_mode, json_schema, json_schema_name, model, temperature
        self.calls += 1
        if self.errors:
            error = self.errors.pop(0)
            if error is not None:
                raise error
        return AIResult(
            content=json.dumps(self.payload or {"cards": []}),
            provider=self.provider_name,
            model="test-flashcard-v1",
        )


def _valid_cards(count: int = 2) -> list[dict[str, object]]:
    cards = [
        {
            "front": "What is the basic unit of life?",
            "back": "The cell is the basic unit of life.",
            "source_refs": [{"start_seconds": 0.0, "end_seconds": 2.0}],
        },
        {
            "front": "What surrounds the cell?",
            "back": "The cell membrane surrounds the cell.",
            "source_refs": [{"start_seconds": 2.0, "end_seconds": 4.0}],
        },
    ]
    return cards[:count]


def _valid_payload(count: int = 2) -> dict[str, object]:
    return {"cards": _valid_cards(count)}


def _headers(user: User, settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user.id, settings)}",
    }


def _create_owned_lecture(
    engine: Engine,
    email: str,
    *,
    status: str = "ready",
    processing_version: int = 1,
    transcript_version: int | None = None,
    with_transcript: bool = True,
    with_existing_flashcard: bool = False,
) -> tuple[User, UUID, UUID | None, UUID | None]:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Flashcard route test user",
    )
    transcript_id: UUID | None = None
    existing_flashcard_id: UUID | None = None
    with Session(engine) as db:
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Cell structure",
            processing_status=status,
            processing_stage="notes_complete" if status == "ready" else status,
            processing_attempt=1,
            processing_version=processing_version,
        )
        db.add(lecture)
        db.flush()
        if with_transcript:
            transcript = Transcript(
                lecture_id=lecture.id,
                processing_version=transcript_version or processing_version,
                text=(
                    "The cell is the basic unit of life. "
                    "The cell membrane surrounds the cell."
                ),
                language="en",
                segments=[
                    {
                        "start_seconds": 0.0,
                        "end_seconds": 2.0,
                        "text": "The cell is the basic unit of life.",
                    },
                    {
                        "start_seconds": 2.0,
                        "end_seconds": 4.0,
                        "text": "The cell membrane surrounds the cell.",
                    },
                ],
                provider="test-provider",
            )
            db.add(transcript)
            db.flush()
            transcript_id = transcript.id
        if with_existing_flashcard:
            existing = Flashcard(
                user_id=user.id,
                lecture_id=lecture.id,
                front="Existing front",
                back="Existing back",
                source_refs=[{"start_seconds": 0.0, "end_seconds": 2.0}],
                due_at=FIXED_NOW,
                created_at=FIXED_NOW,
                updated_at=FIXED_NOW,
            )
            db.add(existing)
            db.flush()
            existing_flashcard_id = existing.id
        db.commit()
        db.refresh(user)
        return user, lecture.id, transcript_id, existing_flashcard_id


def _create_flashcard(
    engine: Engine,
    user_id: UUID,
    lecture_id: UUID | None,
    *,
    front: str,
    back: str = "Test answer.",
    source_refs: list[dict[str, object]] | None = None,
    due_at: datetime | None = None,
    created_at: datetime | None = None,
    interval_days: int = 0,
    ease_factor: Decimal = Decimal("2.50"),
) -> UUID:
    timestamp = created_at or FIXED_NOW
    with Session(engine) as db:
        card = Flashcard(
            user_id=user_id,
            lecture_id=lecture_id,
            front=front,
            back=back,
            source_refs=source_refs
            if source_refs is not None
            else [{"start_seconds": 0.0, "end_seconds": 2.0}],
            interval_days=interval_days,
            ease_factor=ease_factor,
            due_at=due_at or timestamp,
            created_at=timestamp,
            updated_at=timestamp,
        )
        db.add(card)
        db.commit()
        return card.id


def _install_provider(
    monkeypatch: pytest.MonkeyPatch,
    provider: object,
) -> None:
    monkeypatch.setattr(
        "app.services.flashcard_service.get_ai_provider",
        lambda _settings: provider,
    )


def _flashcard_count(engine: Engine) -> int:
    with Session(engine) as db:
        return db.scalar(select(func.count()).select_from(Flashcard)) or 0


def _assert_safe_card_item(item: dict[str, object]) -> None:
    assert set(item) == CARD_KEYS
    assert isinstance(item["source_refs"], list)
    for ref in item["source_refs"]:
        assert isinstance(ref, dict)
        assert set(ref) == SOURCE_REF_KEYS
    for forbidden in (
        "user_id",
        "ease_factor",
        "interval_days",
        "created_at",
        "updated_at",
        "reviews",
        "review_id",
        "idempotency_key",
    ):
        assert forbidden not in item


def test_generate_flashcard_route_persists_and_returns_safe_cards(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-route-generate@example.edu",
    )
    provider = StaticFlashcardAIProvider(payload=_valid_payload(2))
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/flashcards/generate",
        headers=_headers(owner, auth_settings),
        json={"count": 2},
    )

    assert response.status_code == 201
    assert set(response.json()) == {"data"}
    data = response.json()["data"]
    assert set(data) == {"items"}
    assert len(data["items"]) == 2
    for item in data["items"]:
        _assert_safe_card_item(item)
        assert item["lecture_id"] == str(lecture_id)
    assert [item["front"] for item in data["items"]] == [
        "What is the basic unit of life?",
        "What surrounds the cell?",
    ]
    assert [item["back"] for item in data["items"]] == [
        "The cell is the basic unit of life.",
        "The cell membrane surrounds the cell.",
    ]
    assert data["items"][0]["source_refs"] == [
        {"start_seconds": 0.0, "end_seconds": 2.0}
    ]
    assert data["items"][1]["source_refs"] == [
        {"start_seconds": 2.0, "end_seconds": 4.0}
    ]
    assert provider.calls == 1
    assert _flashcard_count(auth_engine) == 2
    with Session(auth_engine) as db:
        cards = list(
            db.scalars(select(Flashcard).order_by(Flashcard.created_at))
        )
        assert all(card.user_id == owner.id for card in cards)
        assert all(card.lecture_id == lecture_id for card in cards)
        assert [card.front for card in cards] == [
            "What is the basic unit of life?",
            "What surrounds the cell?",
        ]
        for item, card in zip(data["items"], cards, strict=True):
            assert datetime.fromisoformat(
                item["due_at"].replace("Z", "+00:00")
            ) == card.due_at


def test_list_flashcards_is_scoped_to_owner_and_optional_lecture_and_due(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-route-list-owner@example.edu",
    )
    own_second_lecture_id = _create_lecture_for_owner(auth_engine, owner.id)

    other, other_lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-route-list-other@example.edu",
    )
    first_id = _create_flashcard(
        auth_engine,
        owner.id,
        lecture_id,
        front="Filtered card one",
        due_at=FIXED_NOW - timedelta(days=1),
        created_at=FIXED_NOW - timedelta(minutes=2),
    )
    second_id = _create_flashcard(
        auth_engine,
        owner.id,
        lecture_id,
        front="Filtered card two",
        due_at=FIXED_NOW + timedelta(days=2),
        created_at=FIXED_NOW - timedelta(minutes=1),
    )
    third_id = _create_flashcard(
        auth_engine,
        owner.id,
        own_second_lecture_id,
        front="Another lecture card",
        due_at=FIXED_NOW - timedelta(days=1),
        created_at=FIXED_NOW,
    )
    other_card_id = _create_flashcard(
        auth_engine,
        other.id,
        other_lecture_id,
        front="Other user's private card",
    )
    headers = _headers(owner, auth_settings)

    lecture_listing = auth_client.get(
        f"/api/v1/flashcards?lecture_id={lecture_id}",
        headers=headers,
    )
    assert lecture_listing.status_code == 200
    lecture_data = lecture_listing.json()["data"]
    assert lecture_data["pagination"] == {"limit": 20, "offset": 0, "total": 2}
    assert [item["id"] for item in lecture_data["items"]] == [
        str(second_id),
        str(first_id),
    ]
    for item in lecture_data["items"]:
        _assert_safe_card_item(item)
        assert item["lecture_id"] == str(lecture_id)

    all_listing = auth_client.get("/api/v1/flashcards", headers=headers)
    assert all_listing.status_code == 200
    all_data = all_listing.json()["data"]
    assert all_data["pagination"] == {"limit": 20, "offset": 0, "total": 3}
    all_ids = {item["id"] for item in all_data["items"]}
    assert all_ids == {str(first_id), str(second_id), str(third_id)}
    assert str(other_card_id) not in all_ids

    due_before = (FIXED_NOW - timedelta(days=2)).isoformat().replace(
        "+00:00",
        "Z",
    )
    due_listing = auth_client.get(
        f"/api/v1/flashcards?lecture_id={lecture_id}"
        f"&due_before={due_before}",
        headers=headers,
    )
    assert due_listing.status_code == 200
    assert due_listing.json()["data"]["pagination"]["total"] == 0
    assert due_listing.json()["data"]["items"] == []

    unowned_filter = auth_client.get(
        f"/api/v1/flashcards?lecture_id={other_lecture_id}",
        headers=headers,
    )
    assert unowned_filter.status_code == 404
    assert unowned_filter.json()["error"]["code"] == "not_found"


def _create_lecture_for_owner(engine: Engine, user_id: UUID) -> UUID:
    with Session(engine) as db:
        subject = Subject(user_id=user_id, name=f"Owner subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Owner second lecture",
            processing_status="ready",
            processing_stage="notes_complete",
            processing_attempt=1,
            processing_version=1,
        )
        db.add(lecture)
        db.commit()
        return lecture.id


def test_get_flashcard_returns_owned_card_and_source_refs(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-route-detail@example.edu",
    )
    source_refs = [
        {"start_seconds": 0.0, "end_seconds": 2.0},
        {"start_seconds": 2.0, "end_seconds": 4.0},
    ]
    card_id = _create_flashcard(
        auth_engine,
        owner.id,
        lecture_id,
        front="What is a cell?",
        back="The basic unit of life.",
        source_refs=source_refs,
    )

    response = auth_client.get(
        f"/api/v1/flashcards/{card_id}",
        headers=_headers(owner, auth_settings),
    )

    assert response.status_code == 200
    assert set(response.json()) == {"data"}
    data = response.json()["data"]
    _assert_safe_card_item(data)
    assert data["id"] == str(card_id)
    assert data["lecture_id"] == str(lecture_id)
    assert data["front"] == "What is a cell?"
    assert data["back"] == "The basic unit of life."
    assert data["source_refs"] == source_refs

    missing = auth_client.get(
        f"/api/v1/flashcards/{uuid4()}",
        headers=_headers(owner, auth_settings),
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        (
            "POST",
            f"/api/v1/lectures/{uuid4()}/flashcards/generate",
            {"count": 1},
        ),
        ("GET", "/api/v1/flashcards", None),
        ("GET", f"/api/v1/flashcards/{uuid4()}", None),
    ],
)
def test_flashcard_routes_require_authentication(
    auth_client: TestClient,
    method: str,
    path: str,
    body: dict[str, object] | None,
) -> None:
    response = auth_client.request(method, path, json=body)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_cross_user_lecture_access_is_rejected(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _, existing_card_id = _create_owned_lecture(
        auth_engine,
        "flashcard-route-owner@example.edu",
        with_existing_flashcard=True,
    )
    other, _, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-route-other@example.edu",
    )
    provider = StaticFlashcardAIProvider(payload=_valid_payload(1))
    _install_provider(monkeypatch, provider)
    other_headers = _headers(other, auth_settings)

    generate_response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/flashcards/generate",
        headers=other_headers,
        json={"count": 1},
    )
    list_response = auth_client.get(
        f"/api/v1/flashcards?lecture_id={lecture_id}",
        headers=other_headers,
    )
    empty_list = auth_client.get("/api/v1/flashcards", headers=other_headers)

    assert generate_response.status_code == 404
    assert generate_response.json()["error"]["code"] == "not_found"
    assert list_response.status_code == 404
    assert list_response.json()["error"]["code"] == "not_found"
    assert empty_list.status_code == 200
    assert empty_list.json()["data"]["items"] == []
    assert empty_list.json()["data"]["pagination"]["total"] == 0
    assert provider.calls == 0
    assert _flashcard_count(auth_engine) == 1
    with Session(auth_engine) as db:
        existing = db.get(Flashcard, existing_card_id)
        assert existing is not None
        assert existing.user_id == owner.id
        assert existing.front == "Existing front"


def test_cross_user_flashcard_access_is_rejected(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-detail-owner@example.edu",
    )
    other, _, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-detail-other@example.edu",
    )
    card_id = _create_flashcard(
        auth_engine,
        owner.id,
        lecture_id,
        front="Private card",
    )

    response = auth_client.get(
        f"/api/v1/flashcards/{card_id}",
        headers=_headers(other, auth_settings),
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert "Private card" not in response.text


def test_flashcard_pagination_is_stable_and_bounded(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-pagination@example.edu",
    )
    card_ids: list[UUID] = []
    for position in range(5):
        card_ids.append(
            _create_flashcard(
                auth_engine,
                owner.id,
                lecture_id,
                front=f"Card {position}",
                created_at=FIXED_NOW + timedelta(minutes=position),
            )
        )
    headers = _headers(owner, auth_settings)

    full = auth_client.get("/api/v1/flashcards", headers=headers)
    assert full.status_code == 200
    expected_ids = [str(card_id) for card_id in reversed(card_ids)]
    assert [item["id"] for item in full.json()["data"]["items"]] == expected_ids
    assert full.json()["data"]["pagination"] == {
        "limit": 20,
        "offset": 0,
        "total": 5,
    }

    page_one = auth_client.get(
        "/api/v1/flashcards?limit=2&offset=0",
        headers=headers,
    )
    page_two = auth_client.get(
        "/api/v1/flashcards?limit=2&offset=2",
        headers=headers,
    )
    page_three = auth_client.get(
        "/api/v1/flashcards?limit=2&offset=4",
        headers=headers,
    )
    repeat_one = auth_client.get(
        "/api/v1/flashcards?limit=2&offset=0",
        headers=headers,
    )
    assert page_one.status_code == 200
    assert page_two.status_code == 200
    assert page_three.status_code == 200
    assert repeat_one.status_code == 200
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
    assert page_three.json()["data"]["pagination"] == {
        "limit": 2,
        "offset": 4,
        "total": 5,
    }
    assert len(page_one.json()["data"]["items"]) == 2
    assert len(page_two.json()["data"]["items"]) == 2
    assert len(page_three.json()["data"]["items"]) == 1
    assert page_one.json() == repeat_one.json()
    combined = [
        item["id"]
        for response in (page_one, page_two, page_three)
        for item in response.json()["data"]["items"]
    ]
    assert combined == expected_ids

    for query in (
        "limit=0",
        "limit=101",
        "offset=-1",
        "due_before=2026-12-26T12:00:00",
        "lecture_id=not-a-uuid",
    ):
        invalid = auth_client.get(
            f"/api/v1/flashcards?{query}",
            headers=headers,
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"count": 0}, id="zero_cards"),
        pytest.param({"count": 21}, id="too_many_cards"),
        pytest.param({"count": True}, id="boolean_count"),
        pytest.param({"count": "two"}, id="string_count"),
        pytest.param({"count": 1, "unexpected": True}, id="unknown_field"),
    ],
)
def test_flashcard_generate_rejects_invalid_request(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    payload: dict[str, object],
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"flashcard-route-validation-{uuid4()}@example.edu",
    )
    provider = StaticFlashcardAIProvider(payload=_valid_payload(1))
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/flashcards/generate",
        headers=_headers(owner, auth_settings),
        json=payload,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert provider.calls == 0
    assert _flashcard_count(auth_engine) == 0


def test_flashcard_generate_rejects_missing_body(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-route-missing-body@example.edu",
    )

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/flashcards/generate",
        headers=_headers(owner, auth_settings),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert _flashcard_count(auth_engine) == 0


@pytest.mark.parametrize(
    ("status", "lecture_version", "transcript_version", "with_transcript"),
    [
        pytest.param("failed", 1, 1, True, id="lecture_failed"),
        pytest.param("generating_notes", 1, 1, True, id="lecture_active"),
        pytest.param("ready", 2, 1, True, id="stale_transcript_version"),
        pytest.param("ready", 1, None, False, id="missing_transcript"),
    ],
)
def test_flashcard_generate_returns_source_not_ready(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    lecture_version: int,
    transcript_version: int | None,
    with_transcript: bool,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"flashcard-route-source-{uuid4()}@example.edu",
        status=status,
        processing_version=lecture_version,
        transcript_version=transcript_version,
        with_transcript=with_transcript,
    )
    provider = StaticFlashcardAIProvider(payload=_valid_payload(1))
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/flashcards/generate",
        headers=_headers(owner, auth_settings),
        json={"count": 1},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "source_not_ready"
    assert provider.calls == 0
    assert _flashcard_count(auth_engine) == 0


@pytest.mark.parametrize(
    ("provider_error", "status_code", "error_code", "retry_after"),
    [
        pytest.param(
            AIInvalidOutput("raw provider response secret=raw-secret"),
            502,
            "provider_invalid_response",
            None,
            id="invalid_output",
        ),
        pytest.param(
            AIProviderUnavailable("raw provider response secret=raw-secret"),
            503,
            "provider_unavailable",
            None,
            id="unavailable",
        ),
        pytest.param(
            AIExternalProcessingDisabled("secret=raw-secret"),
            503,
            "provider_unavailable",
            None,
            id="privacy_disabled_provider_error",
        ),
        pytest.param(
            AIRateLimited("secret=raw-secret", retry_after_seconds=7),
            429,
            "rate_limited",
            "7",
            id="rate_limited",
        ),
        pytest.param(
            AITimeout("secret=raw-secret"),
            504,
            "provider_timeout",
            None,
            id="timeout",
        ),
        pytest.param(
            AIProviderRejected("secret=raw-secret"),
            503,
            "provider_unavailable",
            None,
            id="provider_rejected",
        ),
    ],
)
def test_flashcard_generate_maps_provider_errors_safely(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    provider_error: Exception,
    status_code: int,
    error_code: str,
    retry_after: str | None,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"flashcard-route-provider-error-{uuid4()}@example.edu",
    )
    provider = StaticFlashcardAIProvider(errors=[provider_error])
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/flashcards/generate",
        headers=_headers(owner, auth_settings),
        json={"count": 1},
    )

    assert response.status_code == status_code
    error = response.json()["error"]
    assert error["code"] == error_code
    assert set(error) == {"code", "message", "details", "request_id"}
    if retry_after is not None:
        assert response.headers["retry-after"] == retry_after
    else:
        assert "retry-after" not in response.headers
    for forbidden in (
        "raw-secret",
        "raw provider response",
        "fake-secret-key",
        "The cell is the basic unit of life.",
        "traceback",
    ):
        assert forbidden not in response.text
    assert provider.calls == 1
    assert _flashcard_count(auth_engine) == 0


def test_flashcard_generate_maps_persistence_errors_safely(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-route-persistence-error@example.edu",
    )
    provider = StaticFlashcardAIProvider(payload=_valid_payload(1))
    _install_provider(monkeypatch, provider)

    def fail_persist(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise FlashcardPersistenceError

    monkeypatch.setattr(
        "app.services.flashcard_service.persist_generated_flashcards",
        fail_persist,
    )
    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/flashcards/generate",
        headers=_headers(owner, auth_settings),
        json={"count": 1},
    )

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.json()["error"]["message"] == (
        "The flashcard operation failed."
    )
    for forbidden in ("raw-secret", "fake-secret-key", "traceback"):
        assert forbidden not in response.text
    assert _flashcard_count(auth_engine) == 0


def test_flashcard_generate_respects_external_processing_privacy_gate(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-route-privacy-gate@example.edu",
    )
    private_settings = auth_settings.model_copy(
        update={
            "ai_provider": "groq",
            "groq_api_key": "fake-secret-key",
            "transcription_external_processing_enabled": False,
        }
    )
    original_override = auth_client.app.dependency_overrides[get_settings]
    auth_client.app.dependency_overrides[get_settings] = lambda: private_settings
    try:
        response = auth_client.post(
            f"/api/v1/lectures/{lecture_id}/flashcards/generate",
            headers=_headers(owner, auth_settings),
            json={"count": 1},
        )
    finally:
        auth_client.app.dependency_overrides[get_settings] = original_override

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_unavailable"
    assert "fake-secret-key" not in response.text
    assert _flashcard_count(auth_engine) == 0


def test_generated_source_refs_are_consistent_across_retrieval(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-route-source-refs@example.edu",
    )
    source_refs = [
        {"start_seconds": 0.0, "end_seconds": 2.0},
        {"start_seconds": 2.0, "end_seconds": 4.0},
    ]
    payload = {
        "cards": [
            {
                "front": "What is the cell?",
                "back": "The cell is the basic unit of life.",
                "source_refs": source_refs,
            }
        ]
    }
    provider = StaticFlashcardAIProvider(payload=payload)
    _install_provider(monkeypatch, provider)
    headers = _headers(owner, auth_settings)

    generated = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/flashcards/generate",
        headers=headers,
        json={"count": 1},
    )
    assert generated.status_code == 201
    generated_item = generated.json()["data"]["items"][0]
    card_id = generated_item["id"]
    assert generated_item["source_refs"] == source_refs

    detail = auth_client.get(f"/api/v1/flashcards/{card_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["data"]["source_refs"] == source_refs

    listing = auth_client.get(
        f"/api/v1/flashcards?lecture_id={lecture_id}",
        headers=headers,
    )
    assert listing.status_code == 200
    assert listing.json()["data"]["items"][0]["source_refs"] == source_refs


def test_get_routes_do_not_modify_review_schedule_or_expose_reviews(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-route-readonly@example.edu",
    )
    due_at = FIXED_NOW + timedelta(days=3)
    card_id = _create_flashcard(
        auth_engine,
        owner.id,
        lecture_id,
        front="Scheduled card",
        back="Scheduled answer",
        due_at=due_at,
        created_at=FIXED_NOW,
        interval_days=3,
        ease_factor=Decimal("2.10"),
    )
    with Session(auth_engine) as db:
        db.add(
            FlashcardReview(
                flashcard_id=card_id,
                user_id=owner.id,
                idempotency_key="review-key-1",
                rating="good",
                reviewed_at=FIXED_NOW,
                interval_days_after=3,
                due_at_after=due_at,
            )
        )
        db.commit()
    with Session(auth_engine) as db:
        before = db.get(Flashcard, card_id)
        assert before is not None
        before_state = (
            before.due_at,
            before.interval_days,
            before.ease_factor,
            before.updated_at,
            before.created_at,
        )
    headers = _headers(owner, auth_settings)

    detail = auth_client.get(f"/api/v1/flashcards/{card_id}", headers=headers)
    listing = auth_client.get(
        f"/api/v1/flashcards?lecture_id={lecture_id}",
        headers=headers,
    )

    assert detail.status_code == 200
    assert listing.status_code == 200
    for response in (detail, listing):
        _assert_safe_card_item(
            response.json()["data"]
            if "items" not in response.json()["data"]
            else response.json()["data"]["items"][0]
        )
        for forbidden in (
            "review-key-1",
            "reviewed_at",
            "interval_days_after",
            "due_at_after",
            "reviews",
        ):
            assert forbidden not in response.text
    with Session(auth_engine) as db:
        after = db.get(Flashcard, card_id)
        assert after is not None
        after_state = (
            after.due_at,
            after.interval_days,
            after.ease_factor,
            after.updated_at,
            after.created_at,
        )
        assert after_state == before_state
        review_count = db.scalar(
            select(func.count()).select_from(FlashcardReview)
        )
        assert review_count == 1


def test_existing_flashcards_are_preserved_after_route_generation(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _, existing_card_id = _create_owned_lecture(
        auth_engine,
        "flashcard-route-preserve@example.edu",
        with_existing_flashcard=True,
    )
    provider = StaticFlashcardAIProvider(payload=_valid_payload(2))
    _install_provider(monkeypatch, provider)
    headers = _headers(owner, auth_settings)

    generated = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/flashcards/generate",
        headers=headers,
        json={"count": 2},
    )
    listing = auth_client.get(
        f"/api/v1/flashcards?lecture_id={lecture_id}",
        headers=headers,
    )

    assert generated.status_code == 201
    assert listing.status_code == 200
    assert _flashcard_count(auth_engine) == 3
    assert listing.json()["data"]["pagination"]["total"] == 3
    listed_ids = {item["id"] for item in listing.json()["data"]["items"]}
    assert str(existing_card_id) in listed_ids
    assert len(listed_ids) == 3
    with Session(auth_engine) as db:
        existing = db.get(Flashcard, existing_card_id)
        assert existing is not None
        assert existing.user_id == owner.id
        assert existing.lecture_id == lecture_id
        assert existing.front == "Existing front"
        assert existing.back == "Existing back"
        assert existing.source_refs == [
            {"start_seconds": 0.0, "end_seconds": 2.0}
        ]
        assert existing.due_at == FIXED_NOW
        assert existing.interval_days == 0
        assert existing.ease_factor == Decimal("2.50")
