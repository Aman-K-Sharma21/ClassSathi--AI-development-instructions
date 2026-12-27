from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import create_access_token
from app.models import Flashcard, FlashcardReview, Lecture, Subject, User


FIXED_NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
HISTORY_ITEM_KEYS = {
    "rating",
    "reviewed_at",
    "interval_days_after",
    "due_at_after",
}
SUMMARY_KEYS = {
    "total_flashcards",
    "due_flashcards",
    "upcoming_flashcards",
    "total_reviews",
    "reviews_today",
    "reviewed_flashcards",
}


class FrozenClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _headers(user: User, settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user.id, settings)}",
    }


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _create_user(engine: Engine, email: str) -> User:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Flashcard progress test user",
    )
    with Session(engine) as db:
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


def _create_card(
    engine: Engine,
    user_id: UUID,
    *,
    front: str = "Progress card",
    due_at: datetime,
    created_at: datetime | None = None,
) -> UUID:
    timestamp = created_at or FIXED_NOW
    with Session(engine) as db:
        subject = Subject(user_id=user_id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Progress lecture",
            processing_status="ready",
            processing_stage="notes_complete",
            processing_attempt=1,
            processing_version=1,
        )
        db.add(lecture)
        db.flush()
        card = Flashcard(
            user_id=user_id,
            lecture_id=lecture.id,
            front=front,
            back="Progress answer",
            source_refs=[{"start_seconds": 0.0, "end_seconds": 2.0}],
            due_at=due_at,
            created_at=timestamp,
            updated_at=timestamp,
        )
        db.add(card)
        db.commit()
        return card.id


def _create_review(
    engine: Engine,
    *,
    user_id: UUID,
    card_id: UUID,
    key: str,
    rating: str,
    reviewed_at: datetime,
    interval_days_after: int = 1,
) -> UUID:
    with Session(engine) as db:
        review = FlashcardReview(
            flashcard_id=card_id,
            user_id=user_id,
            idempotency_key=key,
            rating=rating,
            reviewed_at=reviewed_at,
            interval_days_after=interval_days_after,
            due_at_after=reviewed_at + timedelta(days=interval_days_after),
        )
        db.add(review)
        db.commit()
        return review.id


def _snapshot(engine: Engine) -> tuple[list[tuple[object, ...]], list[tuple[object, ...]]]:
    with Session(engine) as db:
        cards = [
            (
                card.id,
                card.user_id,
                card.front,
                card.back,
                card.interval_days,
                card.ease_factor,
                card.due_at,
                card.created_at,
                card.updated_at,
            )
            for card in db.scalars(
                select(Flashcard).order_by(Flashcard.id)
            )
        ]
        reviews = [
            (
                review.id,
                review.flashcard_id,
                review.user_id,
                review.idempotency_key,
                review.rating,
                review.reviewed_at,
                review.interval_days_after,
                review.due_at_after,
            )
            for review in db.scalars(
                select(FlashcardReview).order_by(FlashcardReview.id)
            )
        ]
    return cards, reviews


def test_review_history_returns_newest_first_with_safe_paginated_fields(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner = _create_user(auth_engine, "history-owner@example.edu")
    card_id = _create_card(
        auth_engine,
        owner.id,
        due_at=FIXED_NOW + timedelta(days=6),
    )
    oldest_at = FIXED_NOW - timedelta(hours=3)
    middle_at = FIXED_NOW - timedelta(hours=2)
    newest_at = FIXED_NOW - timedelta(hours=1)
    _create_review(
        auth_engine,
        user_id=owner.id,
        card_id=card_id,
        key="secret-idempotency-oldest",
        rating="again",
        reviewed_at=oldest_at,
        interval_days_after=1,
    )
    _create_review(
        auth_engine,
        user_id=owner.id,
        card_id=card_id,
        key="secret-idempotency-middle",
        rating="hard",
        reviewed_at=middle_at,
        interval_days_after=1,
    )
    _create_review(
        auth_engine,
        user_id=owner.id,
        card_id=card_id,
        key="secret-idempotency-newest",
        rating="good",
        reviewed_at=newest_at,
        interval_days_after=6,
    )
    headers = _headers(owner, auth_settings)
    url = f"/api/v1/flashcards/{card_id}/reviews"

    full = auth_client.get(url, headers=headers)
    assert full.status_code == 200
    assert set(full.json()) == {"data"}
    data = full.json()["data"]
    assert set(data) == {"items", "pagination"}
    assert data["pagination"] == {"limit": 20, "offset": 0, "total": 3}
    assert [item["rating"] for item in data["items"]] == [
        "good",
        "hard",
        "again",
    ]
    for item in data["items"]:
        assert set(item) == HISTORY_ITEM_KEYS
    assert _parse_timestamp(data["items"][0]["reviewed_at"]) == newest_at
    assert _parse_timestamp(data["items"][0]["due_at_after"]) == (
        newest_at + timedelta(days=6)
    )
    assert data["items"][0]["interval_days_after"] == 6
    assert _parse_timestamp(data["items"][2]["reviewed_at"]) == oldest_at
    for forbidden in (
        str(owner.id),
        "user_id",
        "idempotency_key",
        "secret-idempotency-oldest",
        "secret-idempotency-middle",
        "secret-idempotency-newest",
        "review_id",
    ):
        assert forbidden not in full.text

    page_one = auth_client.get(f"{url}?limit=2&offset=0", headers=headers)
    page_two = auth_client.get(f"{url}?limit=2&offset=2", headers=headers)
    assert page_one.status_code == 200
    assert page_two.status_code == 200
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
    assert [item["rating"] for item in page_one.json()["data"]["items"]] == [
        "good",
        "hard",
    ]
    assert [
        item["rating"] for item in page_two.json()["data"]["items"]
    ] == ["again"]
    combined = page_one.json()["data"]["items"] + page_two.json()["data"]["items"]
    assert combined == data["items"]

    for query in ("limit=0", "limit=101", "offset=-1", "limit=abc"):
        invalid = auth_client.get(f"{url}?{query}", headers=headers)
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"


def test_review_history_requires_auth_and_ownership(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner = _create_user(auth_engine, "history-owner-check@example.edu")
    other = _create_user(auth_engine, "history-other@example.edu")
    card_id = _create_card(
        auth_engine,
        owner.id,
        due_at=FIXED_NOW - timedelta(days=1),
    )
    _create_review(
        auth_engine,
        user_id=owner.id,
        card_id=card_id,
        key="history-owner-key",
        rating="good",
        reviewed_at=FIXED_NOW - timedelta(hours=1),
    )
    url = f"/api/v1/flashcards/{card_id}/reviews"

    unauthenticated = auth_client.get(url)
    other_user = auth_client.get(url, headers=_headers(other, auth_settings))
    missing_card = auth_client.get(
        f"/api/v1/flashcards/{uuid4()}/reviews",
        headers=_headers(owner, auth_settings),
    )

    assert unauthenticated.status_code == 401
    assert unauthenticated.json()["error"]["code"] == "authentication_required"
    assert other_user.status_code == 404
    assert other_user.json()["error"]["code"] == "not_found"
    assert "history-owner-key" not in other_user.text
    assert missing_card.status_code == 404
    assert missing_card.json()["error"]["code"] == "not_found"


def test_progress_summary_aggregates_owned_cards_and_reviews(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _create_user(auth_engine, "progress-owner@example.edu")
    other = _create_user(auth_engine, "progress-other@example.edu")
    monkeypatch.setattr(
        "app.services.flashcard_service.utc_now",
        FrozenClock(FIXED_NOW),
    )
    due_exactly_now = _create_card(
        auth_engine,
        owner.id,
        front="Due exactly now",
        due_at=FIXED_NOW,
    )
    overdue = _create_card(
        auth_engine,
        owner.id,
        front="Overdue",
        due_at=FIXED_NOW - timedelta(days=2),
    )
    upcoming = _create_card(
        auth_engine,
        owner.id,
        front="Upcoming",
        due_at=FIXED_NOW + timedelta(seconds=1),
    )
    unreviewed = _create_card(
        auth_engine,
        owner.id,
        front="Unreviewed",
        due_at=FIXED_NOW + timedelta(days=3),
    )
    del unreviewed
    day_start = datetime(2026, 12, 26, 0, 0, tzinfo=timezone.utc)
    _create_review(
        auth_engine,
        user_id=owner.id,
        card_id=due_exactly_now,
        key="progress-key-1",
        rating="good",
        reviewed_at=day_start + timedelta(seconds=1),
    )
    _create_review(
        auth_engine,
        user_id=owner.id,
        card_id=due_exactly_now,
        key="progress-key-2",
        rating="hard",
        reviewed_at=FIXED_NOW - timedelta(hours=1),
    )
    _create_review(
        auth_engine,
        user_id=owner.id,
        card_id=overdue,
        key="progress-key-3",
        rating="again",
        reviewed_at=day_start - timedelta(seconds=1),
    )
    other_card = _create_card(
        auth_engine,
        other.id,
        front="Other user due card",
        due_at=FIXED_NOW - timedelta(days=1),
    )
    _create_review(
        auth_engine,
        user_id=other.id,
        card_id=other_card,
        key="progress-other-key",
        rating="easy",
        reviewed_at=day_start + timedelta(hours=1),
    )

    response = auth_client.get(
        "/api/v1/flashcards/progress/summary",
        headers=_headers(owner, auth_settings),
    )

    assert response.status_code == 200
    assert set(response.json()) == {"data"}
    data = response.json()["data"]
    assert set(data) == SUMMARY_KEYS
    assert data == {
        "total_flashcards": 4,
        "due_flashcards": 2,
        "upcoming_flashcards": 2,
        "total_reviews": 3,
        "reviews_today": 2,
        "reviewed_flashcards": 2,
    }
    for forbidden in ("mastery", "streak", "other", str(other.id)):
        assert forbidden not in response.text


def test_progress_summary_is_zero_for_new_user(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _create_user(auth_engine, "progress-empty@example.edu")
    monkeypatch.setattr(
        "app.services.flashcard_service.utc_now",
        FrozenClock(FIXED_NOW),
    )

    response = auth_client.get(
        "/api/v1/flashcards/progress/summary",
        headers=_headers(owner, auth_settings),
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "total_flashcards": 0,
        "due_flashcards": 0,
        "upcoming_flashcards": 0,
        "total_reviews": 0,
        "reviews_today": 0,
        "reviewed_flashcards": 0,
    }
    unauthenticated = auth_client.get("/api/v1/flashcards/progress/summary")
    assert unauthenticated.status_code == 401
    assert unauthenticated.json()["error"]["code"] == "authentication_required"


def test_progress_reviews_today_uses_utc_calendar_day_boundaries(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _create_user(auth_engine, "progress-boundary@example.edu")
    card_id = _create_card(
        auth_engine,
        owner.id,
        due_at=FIXED_NOW + timedelta(days=1),
    )
    day_start = datetime(2026, 12, 26, 0, 0, tzinfo=timezone.utc)
    next_day_start = day_start + timedelta(days=1)
    boundary_reviews = [
        ("boundary-before-midnight", day_start - timedelta(microseconds=1)),
        ("boundary-at-midnight", day_start),
        ("boundary-end-of-day", next_day_start - timedelta(microseconds=1)),
        ("boundary-next-midnight", next_day_start),
    ]
    for key, reviewed_at in boundary_reviews:
        _create_review(
            auth_engine,
            user_id=owner.id,
            card_id=card_id,
            key=key,
            rating="good",
            reviewed_at=reviewed_at,
        )
    monkeypatch.setattr(
        "app.services.flashcard_service.utc_now",
        FrozenClock(FIXED_NOW),
    )

    response = auth_client.get(
        "/api/v1/flashcards/progress/summary",
        headers=_headers(owner, auth_settings),
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "total_flashcards": 1,
        "due_flashcards": 0,
        "upcoming_flashcards": 1,
        "total_reviews": 4,
        "reviews_today": 2,
        "reviewed_flashcards": 1,
    }


def test_get_history_and_progress_do_not_modify_state_and_keep_scheduling(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _create_user(auth_engine, "progress-readonly@example.edu")
    card_id = _create_card(
        auth_engine,
        owner.id,
        due_at=FIXED_NOW,
    )
    _create_review(
        auth_engine,
        user_id=owner.id,
        card_id=card_id,
        key="readonly-key",
        rating="good",
        reviewed_at=FIXED_NOW - timedelta(hours=1),
    )
    headers = _headers(owner, auth_settings)
    before = _snapshot(auth_engine)

    history = auth_client.get(
        f"/api/v1/flashcards/{card_id}/reviews",
        headers=headers,
    )
    progress = auth_client.get(
        "/api/v1/flashcards/progress/summary",
        headers=headers,
    )
    due_list = auth_client.get(
        "/api/v1/flashcards?due_before=2026-12-26T12:00:00Z",
        headers=headers,
    )

    assert history.status_code == 200
    assert progress.status_code == 200
    assert due_list.status_code == 200
    assert _snapshot(auth_engine) == before

    monkeypatch.setattr(
        "app.services.flashcard_service.utc_now",
        FrozenClock(FIXED_NOW),
    )
    key = uuid4()
    review_headers = {
        **headers,
        "Idempotency-Key": str(key),
    }
    submitted = auth_client.post(
        f"/api/v1/flashcards/{card_id}/reviews",
        headers=review_headers,
        json={"rating": "good"},
    )
    assert submitted.status_code == 201
    data = submitted.json()["data"]
    assert data["rating"] == "good"
    assert data["interval_days"] == 6
    assert _parse_timestamp(data["due_at"]) == FIXED_NOW + timedelta(days=6)
    with Session(auth_engine) as db:
        card = db.get(Flashcard, card_id)
        assert card is not None
        assert card.due_at == FIXED_NOW + timedelta(days=6)
        assert card.interval_days == 6
        assert card.ease_factor == Decimal("2.50")
        review_count = db.scalar(
            select(func.count()).select_from(FlashcardReview)
        )
        assert review_count == 2


def test_due_before_filter_is_inclusive_and_rejects_invalid_timestamps(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner = _create_user(auth_engine, "due-filter-owner@example.edu")
    due_card = _create_card(
        auth_engine,
        owner.id,
        front="Due at boundary",
        due_at=FIXED_NOW,
    )
    upcoming_card = _create_card(
        auth_engine,
        owner.id,
        front="Upcoming after boundary",
        due_at=FIXED_NOW + timedelta(microseconds=1),
    )
    headers = _headers(owner, auth_settings)
    before = _snapshot(auth_engine)
    boundary = FIXED_NOW.isoformat().replace("+00:00", "Z")

    response = auth_client.get(
        f"/api/v1/flashcards?due_before={boundary}",
        headers=headers,
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["pagination"]["total"] == 1
    assert [item["id"] for item in data["items"]] == [str(due_card)]
    assert str(upcoming_card) not in response.text
    assert _snapshot(auth_engine) == before

    for query in (
        "due_before=2026-12-26T12:00:00",
        "due_before=not-a-timestamp",
    ):
        invalid = auth_client.get(
            f"/api/v1/flashcards?{query}",
            headers=headers,
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"
