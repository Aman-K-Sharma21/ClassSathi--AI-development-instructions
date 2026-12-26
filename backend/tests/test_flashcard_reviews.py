from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import create_access_token
from app.models import Flashcard, FlashcardReview, Lecture, Subject, User
from app.schemas.flashcard import FlashcardReviewRequest
from app.services.flashcard_service import (
    FlashcardPersistenceError,
    submit_flashcard_review,
)


FIXED_NOW = datetime(2026, 12, 26, 12, 30, tzinfo=timezone.utc)
REVIEW_RESPONSE_KEYS = {
    "review_id",
    "flashcard_id",
    "rating",
    "reviewed_at",
    "due_at",
    "interval_days",
}
CARD_RESPONSE_KEYS = {
    "id",
    "lecture_id",
    "front",
    "back",
    "due_at",
    "source_refs",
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


def _review_headers(
    user: User,
    settings: Settings,
    idempotency_key: UUID | str,
) -> dict[str, str]:
    headers = _headers(user, settings)
    headers["Idempotency-Key"] = str(idempotency_key)
    return headers


def _create_owner_card(
    engine: Engine,
    email: str,
    *,
    ease_factor: Decimal = Decimal("2.50"),
    interval_days: int = 0,
    due_at: datetime | None = None,
    created_at: datetime | None = None,
) -> tuple[User, UUID, UUID]:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Flashcard review test user",
    )
    timestamp = created_at or FIXED_NOW
    with Session(engine) as db:
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Review lecture",
            processing_status="ready",
            processing_stage="notes_complete",
            processing_attempt=1,
            processing_version=1,
        )
        db.add(lecture)
        db.flush()
        card = Flashcard(
            user_id=user.id,
            lecture_id=lecture.id,
            front="What is the basic unit of life?",
            back="The cell is the basic unit of life.",
            source_refs=[{"start_seconds": 0.0, "end_seconds": 2.0}],
            interval_days=interval_days,
            ease_factor=ease_factor,
            due_at=due_at or timestamp,
            created_at=timestamp,
            updated_at=timestamp,
        )
        db.add(card)
        db.commit()
        db.refresh(user)
        return user, lecture.id, card.id


def _create_card_for_user(engine: Engine, user_id: UUID) -> UUID:
    with Session(engine) as db:
        subject = Subject(user_id=user_id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Second review lecture",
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
            front="Second review card",
            back="Second review answer",
            source_refs=[{"start_seconds": 0.0, "end_seconds": 2.0}],
            due_at=FIXED_NOW,
            created_at=FIXED_NOW,
            updated_at=FIXED_NOW,
        )
        db.add(card)
        db.commit()
        return card.id


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _card_state(engine: Engine, card_id: UUID) -> tuple[object, ...]:
    with Session(engine) as db:
        card = db.get(Flashcard, card_id)
        assert card is not None
        return (
            card.interval_days,
            card.ease_factor,
            card.due_at,
            card.created_at,
            card.updated_at,
        )


def _review_count(engine: Engine) -> int:
    with Session(engine) as db:
        return db.scalar(select(func.count()).select_from(FlashcardReview)) or 0


def _review_rows(engine: Engine, card_id: UUID) -> list[FlashcardReview]:
    with Session(engine) as db:
        return list(
            db.scalars(
                select(FlashcardReview)
                .where(FlashcardReview.flashcard_id == card_id)
                .order_by(
                    FlashcardReview.reviewed_at.asc(),
                    FlashcardReview.id.asc(),
                )
            )
        )


def test_review_route_success_updates_schedule_and_returns_safe_response(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-success@example.edu",
    )
    clock = FrozenClock(FIXED_NOW)
    monkeypatch.setattr("app.services.flashcard_service.utc_now", clock)
    key = uuid4()

    response = auth_client.post(
        f"/api/v1/flashcards/{card_id}/reviews",
        headers=_review_headers(owner, auth_settings, key),
        json={"rating": "good"},
    )

    assert response.status_code == 201
    assert set(response.json()) == {"data"}
    data = response.json()["data"]
    assert set(data) == REVIEW_RESPONSE_KEYS
    assert UUID(data["review_id"]) != card_id
    assert data["flashcard_id"] == str(card_id)
    assert data["rating"] == "good"
    assert _parse_timestamp(data["reviewed_at"]) == FIXED_NOW
    assert _parse_timestamp(data["due_at"]) == FIXED_NOW + timedelta(days=1)
    assert data["interval_days"] == 1
    for forbidden in (
        "ease_factor",
        "idempotency_key",
        "user_id",
        "repetition",
        str(key),
    ):
        assert forbidden not in response.text

    with Session(auth_engine) as db:
        card = db.get(Flashcard, card_id)
        assert card is not None
        assert card.interval_days == 1
        assert card.ease_factor == Decimal("2.50")
        assert card.due_at == FIXED_NOW + timedelta(days=1)
        assert card.created_at == FIXED_NOW
        assert card.updated_at == FIXED_NOW
        assert card.front == "What is the basic unit of life?"
        assert card.back == "The cell is the basic unit of life."
        assert card.source_refs == [
            {"start_seconds": 0.0, "end_seconds": 2.0}
        ]
        review = db.scalar(
            select(FlashcardReview).where(
                FlashcardReview.flashcard_id == card_id
            )
        )
        assert review is not None
        assert str(review.id) == data["review_id"]
        assert review.user_id == owner.id
        assert review.idempotency_key == str(key)
        assert review.rating == "good"
        assert review.reviewed_at == FIXED_NOW
        assert review.interval_days_after == 1
        assert review.due_at_after == FIXED_NOW + timedelta(days=1)

    detail = auth_client.get(
        f"/api/v1/flashcards/{card_id}",
        headers=_headers(owner, auth_settings),
    )
    listing = auth_client.get(
        f"/api/v1/flashcards?lecture_id={lecture_id}",
        headers=_headers(owner, auth_settings),
    )
    assert detail.status_code == 200
    assert listing.status_code == 200
    detail_data = detail.json()["data"]
    assert set(detail_data) == CARD_RESPONSE_KEYS
    assert _parse_timestamp(detail_data["due_at"]) == FIXED_NOW + timedelta(
        days=1
    )
    assert listing.json()["data"]["items"][0]["due_at"] == detail_data["due_at"]


def test_review_route_requires_auth_and_owner(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, _, card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-owner@example.edu",
    )
    other, _, _ = _create_owner_card(
        auth_engine,
        "flashcard-review-other@example.edu",
    )
    key = uuid4()
    body = {"rating": "good"}

    unauthenticated = auth_client.post(
        f"/api/v1/flashcards/{card_id}/reviews",
        headers={"Idempotency-Key": str(key)},
        json=body,
    )
    other_user = auth_client.post(
        f"/api/v1/flashcards/{card_id}/reviews",
        headers=_review_headers(other, auth_settings, key),
        json=body,
    )
    missing_card = auth_client.post(
        f"/api/v1/flashcards/{uuid4()}/reviews",
        headers=_review_headers(owner, auth_settings, uuid4()),
        json=body,
    )

    assert unauthenticated.status_code == 401
    assert unauthenticated.json()["error"]["code"] == "authentication_required"
    assert other_user.status_code == 404
    assert other_user.json()["error"]["code"] == "not_found"
    assert missing_card.status_code == 404
    assert missing_card.json()["error"]["code"] == "not_found"
    assert _review_count(auth_engine) == 0
    assert _card_state(auth_engine, card_id) == (
        0,
        Decimal("2.50"),
        FIXED_NOW,
        FIXED_NOW,
        FIXED_NOW,
    )


def test_review_route_rejects_invalid_rating_header_and_body_without_change(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, _, card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-validation@example.edu",
    )
    valid_key = uuid4()
    before_state = _card_state(auth_engine, card_id)
    auth_headers = _headers(owner, auth_settings)
    url = f"/api/v1/flashcards/{card_id}/reviews"

    requests = [
        (auth_headers, {"rating": "good"}),
        (
            _review_headers(owner, auth_settings, "not-a-uuid"),
            {"rating": "good"},
        ),
        (
            _review_headers(owner, auth_settings, valid_key),
            {"rating": "perfect"},
        ),
        (
            _review_headers(owner, auth_settings, valid_key),
            {"rating": "Good"},
        ),
        (
            _review_headers(owner, auth_settings, valid_key),
            {"rating": "5"},
        ),
        (
            _review_headers(owner, auth_settings, valid_key),
            {"rating": 5},
        ),
        (
            _review_headers(owner, auth_settings, valid_key),
            {"rating": None},
        ),
        (
            _review_headers(owner, auth_settings, valid_key),
            {},
        ),
        (
            _review_headers(owner, auth_settings, valid_key),
            {"rating": "good", "extra": True},
        ),
    ]
    for headers, payload in requests:
        response = auth_client.post(url, headers=headers, json=payload)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_error"

    missing_body = auth_client.post(
        url,
        headers=_review_headers(owner, auth_settings, valid_key),
    )
    assert missing_body.status_code == 422
    assert missing_body.json()["error"]["code"] == "validation_error"
    assert _review_count(auth_engine) == 0
    assert _card_state(auth_engine, card_id) == before_state


def test_first_successful_review_schedules_one_day(
    auth_engine: Engine,
) -> None:
    _, _, card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-first@example.edu",
    )
    with Session(auth_engine) as db:
        review = submit_flashcard_review(
            db,
            _user_id_for_card(auth_engine, card_id),
            card_id,
            FlashcardReviewRequest(rating="good"),
            idempotency_key=str(uuid4()),
            now=FIXED_NOW,
        )
        assert review.interval_days_after == 1
        assert review.due_at_after == FIXED_NOW + timedelta(days=1)
        assert review.reviewed_at == FIXED_NOW

    assert _card_state(auth_engine, card_id) == (
        1,
        Decimal("2.50"),
        FIXED_NOW + timedelta(days=1),
        FIXED_NOW,
        FIXED_NOW,
    )


def _user_id_for_card(engine: Engine, card_id: UUID) -> UUID:
    with Session(engine) as db:
        card = db.get(Flashcard, card_id)
        assert card is not None
        return card.user_id


def test_second_successful_review_schedules_six_days(
    auth_engine: Engine,
) -> None:
    user, _, card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-second@example.edu",
    )
    first_time = FIXED_NOW
    second_time = FIXED_NOW + timedelta(days=1)
    with Session(auth_engine) as db:
        first = submit_flashcard_review(
            db,
            user.id,
            card_id,
            FlashcardReviewRequest(rating="good"),
            idempotency_key=str(uuid4()),
            now=first_time,
        )
        assert first.interval_days_after == 1
        second = submit_flashcard_review(
            db,
            user.id,
            card_id,
            FlashcardReviewRequest(rating="good"),
            idempotency_key=str(uuid4()),
            now=second_time,
        )
        assert second.interval_days_after == 6
        assert second.due_at_after == second_time + timedelta(days=6)

    assert _card_state(auth_engine, card_id) == (
        6,
        Decimal("2.50"),
        second_time + timedelta(days=6),
        FIXED_NOW,
        second_time,
    )


def test_subsequent_successful_review_multiplies_previous_interval(
    auth_engine: Engine,
) -> None:
    user, _, card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-third@example.edu",
    )
    times = [
        FIXED_NOW,
        FIXED_NOW + timedelta(days=1),
        FIXED_NOW + timedelta(days=7),
    ]
    with Session(auth_engine) as db:
        for index, review_time in enumerate(times):
            review = submit_flashcard_review(
                db,
                user.id,
                card_id,
                FlashcardReviewRequest(rating="good"),
                idempotency_key=str(uuid4()),
                now=review_time,
            )
            if index == 2:
                assert review.interval_days_after == 15
                assert review.due_at_after == review_time + timedelta(days=15)

    assert _card_state(auth_engine, card_id) == (
        15,
        Decimal("2.50"),
        times[2] + timedelta(days=15),
        FIXED_NOW,
        times[2],
    )


def test_failed_recall_resets_repetition_sequence(
    auth_engine: Engine,
) -> None:
    user, _, card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-failed@example.edu",
    )
    times = [
        FIXED_NOW,
        FIXED_NOW + timedelta(days=1),
        FIXED_NOW + timedelta(days=7),
        FIXED_NOW + timedelta(days=8),
    ]
    ratings = ["good", "good", "again", "good"]
    with Session(auth_engine) as db:
        for rating, review_time in zip(ratings, times, strict=True):
            submit_flashcard_review(
                db,
                user.id,
                card_id,
                FlashcardReviewRequest(rating=rating),
                idempotency_key=str(uuid4()),
                now=review_time,
            )

    reviews = _review_rows(auth_engine, card_id)
    assert [review.rating for review in reviews] == ratings
    assert [review.interval_days_after for review in reviews] == [1, 6, 1, 1]
    assert _card_state(auth_engine, card_id) == (
        1,
        Decimal("1.70"),
        times[3] + timedelta(days=1),
        FIXED_NOW,
        times[3],
    )


@pytest.mark.parametrize(
    ("rating", "expected_ease"),
    [
        pytest.param("again", Decimal("1.70"), id="again_quality_zero"),
        pytest.param("hard", Decimal("2.36"), id="hard_quality_three"),
        pytest.param("good", Decimal("2.50"), id="good_quality_four"),
        pytest.param("easy", Decimal("2.60"), id="easy_quality_five"),
    ],
)
def test_ease_factor_adjustment_for_each_rating(
    auth_engine: Engine,
    rating: str,
    expected_ease: Decimal,
) -> None:
    user, _, card_id = _create_owner_card(
        auth_engine,
        f"flashcard-review-ease-{uuid4()}@example.edu",
    )
    with Session(auth_engine) as db:
        review = submit_flashcard_review(
            db,
            user.id,
            card_id,
            FlashcardReviewRequest(rating=rating),
            idempotency_key=str(uuid4()),
            now=FIXED_NOW,
        )
        assert review.interval_days_after == 1

    state = _card_state(auth_engine, card_id)
    assert state[0] == 1
    assert state[1] == expected_ease


@pytest.mark.parametrize(
    ("initial_ease", "rating"),
    [
        pytest.param(Decimal("1.35"), "again", id="drops_to_floor"),
        pytest.param(Decimal("1.30"), "hard", id="clamped_at_floor"),
    ],
)
def test_ease_factor_never_below_one_point_three(
    auth_engine: Engine,
    initial_ease: Decimal,
    rating: str,
) -> None:
    user, _, card_id = _create_owner_card(
        auth_engine,
        f"flashcard-review-floor-{uuid4()}@example.edu",
        ease_factor=initial_ease,
    )
    with Session(auth_engine) as db:
        submit_flashcard_review(
            db,
            user.id,
            card_id,
            FlashcardReviewRequest(rating=rating),
            idempotency_key=str(uuid4()),
            now=FIXED_NOW,
        )

    state = _card_state(auth_engine, card_id)
    assert state[1] == Decimal("1.30")
    assert state[1] >= Decimal("1.30")


def test_review_timestamps_are_normalized_to_utc(
    auth_engine: Engine,
) -> None:
    user, _, card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-utc@example.edu",
    )
    local_time = datetime(
        2026,
        12,
        26,
        18,
        0,
        tzinfo=timezone(timedelta(hours=5, minutes=30)),
    )
    expected_utc = datetime(2026, 12, 26, 12, 30, tzinfo=timezone.utc)
    with Session(auth_engine) as db:
        review = submit_flashcard_review(
            db,
            user.id,
            card_id,
            FlashcardReviewRequest(rating="good"),
            idempotency_key=str(uuid4()),
            now=local_time,
        )
        assert review.reviewed_at == expected_utc
        assert review.reviewed_at.utcoffset() == timedelta(0)
        assert review.due_at_after == expected_utc + timedelta(days=1)
        assert review.due_at_after.utcoffset() == timedelta(0)

    with Session(auth_engine) as db:
        card = db.get(Flashcard, card_id)
        assert card is not None
        assert card.due_at == expected_utc + timedelta(days=1)
        assert card.due_at.utcoffset() == timedelta(0)
        assert card.updated_at == expected_utc
        assert card.updated_at.utcoffset() == timedelta(0)


def test_review_history_is_preserved_when_new_reviews_are_added(
    auth_engine: Engine,
) -> None:
    user, _, card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-history@example.edu",
    )
    first_key = uuid4()
    first_time = FIXED_NOW
    second_time = FIXED_NOW + timedelta(days=1)
    with Session(auth_engine) as db:
        first = submit_flashcard_review(
            db,
            user.id,
            card_id,
            FlashcardReviewRequest(rating="good"),
            idempotency_key=str(first_key),
            now=first_time,
        )
        first_id = first.id
        first_due = first.due_at_after
    with Session(auth_engine) as db:
        second = submit_flashcard_review(
            db,
            user.id,
            card_id,
            FlashcardReviewRequest(rating="easy"),
            idempotency_key=str(uuid4()),
            now=second_time,
        )
        second_id = second.id
        assert second.interval_days_after == 6
        assert second.due_at_after == second_time + timedelta(days=6)

    with Session(auth_engine) as db:
        first_row = db.get(FlashcardReview, first_id)
        second_row = db.get(FlashcardReview, second_id)
        assert first_row is not None
        assert second_row is not None
        assert first_row.idempotency_key == str(first_key)
        assert first_row.rating == "good"
        assert first_row.reviewed_at == first_time
        assert first_row.interval_days_after == 1
        assert first_row.due_at_after == first_due
        assert second_row.rating == "easy"
        assert second_row.reviewed_at == second_time
        count = db.scalar(select(func.count()).select_from(FlashcardReview))
        assert count == 2
    assert _card_state(auth_engine, card_id)[1] == Decimal("2.60")


def test_review_transaction_rolls_back_schedule_and_history(
    auth_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, _, card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-rollback@example.edu",
        interval_days=6,
        due_at=FIXED_NOW + timedelta(days=6),
    )
    before_state = _card_state(auth_engine, card_id)
    with Session(auth_engine) as db:
        def fail_commit() -> None:
            raise SQLAlchemyError("simulated review commit failure")

        monkeypatch.setattr(db, "commit", fail_commit)
        with pytest.raises(FlashcardPersistenceError):
            submit_flashcard_review(
                db,
                user.id,
                card_id,
                FlashcardReviewRequest(rating="good"),
                idempotency_key=str(uuid4()),
                now=FIXED_NOW,
            )

    assert _card_state(auth_engine, card_id) == before_state
    assert _review_count(auth_engine) == 0


def test_review_route_idempotent_replay_returns_original_result(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, _, card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-idempotent@example.edu",
    )
    clock = FrozenClock(FIXED_NOW)
    monkeypatch.setattr("app.services.flashcard_service.utc_now", clock)
    url = f"/api/v1/flashcards/{card_id}/reviews"
    first_key = uuid4()
    second_key = uuid4()

    first = auth_client.post(
        url,
        headers=_review_headers(owner, auth_settings, first_key),
        json={"rating": "good"},
    )
    assert first.status_code == 201
    first_body = first.json()

    clock.now = FIXED_NOW + timedelta(hours=1)
    immediate_replay = auth_client.post(
        url,
        headers=_review_headers(owner, auth_settings, first_key),
        json={"rating": "good"},
    )
    assert immediate_replay.status_code == 201
    assert immediate_replay.json() == first_body
    assert _review_count(auth_engine) == 1
    assert _card_state(auth_engine, card_id)[0] == 1

    clock.now = FIXED_NOW + timedelta(days=1)
    second = auth_client.post(
        url,
        headers=_review_headers(owner, auth_settings, second_key),
        json={"rating": "good"},
    )
    assert second.status_code == 201
    second_data = second.json()["data"]
    assert second_data["interval_days"] == 6
    second_due = clock.now + timedelta(days=6)
    assert _card_state(auth_engine, card_id)[0:3] == (
        6,
        Decimal("2.50"),
        second_due,
    )

    clock.now = FIXED_NOW + timedelta(days=2)
    replay_after_advance = auth_client.post(
        url,
        headers=_review_headers(owner, auth_settings, first_key),
        json={"rating": "good"},
    )
    assert replay_after_advance.status_code == 201
    assert replay_after_advance.json() == first_body
    assert _review_count(auth_engine) == 2
    assert _card_state(auth_engine, card_id)[0:3] == (
        6,
        Decimal("2.50"),
        second_due,
    )


def test_review_route_same_key_different_payload_returns_conflict(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, _, first_card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-conflict@example.edu",
    )
    second_card_id = _create_card_for_user(auth_engine, owner.id)
    clock = FrozenClock(FIXED_NOW)
    monkeypatch.setattr("app.services.flashcard_service.utc_now", clock)
    key = uuid4()
    url = f"/api/v1/flashcards/{first_card_id}/reviews"

    first = auth_client.post(
        url,
        headers=_review_headers(owner, auth_settings, key),
        json={"rating": "good"},
    )
    assert first.status_code == 201
    before_state = _card_state(auth_engine, first_card_id)
    before_second_state = _card_state(auth_engine, second_card_id)

    different_payload = auth_client.post(
        url,
        headers=_review_headers(owner, auth_settings, key),
        json={"rating": "easy"},
    )
    different_card = auth_client.post(
        f"/api/v1/flashcards/{second_card_id}/reviews",
        headers=_review_headers(owner, auth_settings, key),
        json={"rating": "good"},
    )

    for response in (different_payload, different_card):
        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "idempotency_key_reused"
        assert set(error) == {"code", "message", "details", "request_id"}
        assert str(key) not in response.text
    assert _review_count(auth_engine) == 1
    assert _card_state(auth_engine, first_card_id) == before_state
    assert _card_state(auth_engine, second_card_id) == before_second_state


def test_review_route_maps_persistence_error_safely(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, _, card_id = _create_owner_card(
        auth_engine,
        "flashcard-review-persistence-error@example.edu",
    )
    before_state = _card_state(auth_engine, card_id)

    def fail_review(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise FlashcardPersistenceError

    monkeypatch.setattr(
        "app.routes.flashcards.submit_flashcard_review",
        fail_review,
    )
    response = auth_client.post(
        f"/api/v1/flashcards/{card_id}/reviews",
        headers=_review_headers(owner, auth_settings, uuid4()),
        json={"rating": "good"},
    )

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.json()["error"]["message"] == (
        "The flashcard operation failed."
    )
    for forbidden in ("traceback", "idempotency_key", "user_id"):
        assert forbidden not in response.text
    assert _review_count(auth_engine) == 0
    assert _card_state(auth_engine, card_id) == before_state
