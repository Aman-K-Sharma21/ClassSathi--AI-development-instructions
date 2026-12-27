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
from app.models import (
    Flashcard,
    FlashcardReview,
    Lecture,
    Question,
    Quiz,
    QuizAnswer,
    QuizAttempt,
    Subject,
    TopicPerformance,
    User,
)
from app.services.gap_detector import (
    GapDetectorPersistenceError,
    GapDetectorScopeNotFound,
    lecture_topic_key,
)

FIXED_NOW = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)
ITEM_KEYS = {
    "topic_key",
    "topic_name",
    "subject_id",
    "mastery_score",
    "classification",
    "evidence_count",
    "quiz_evidence_count",
    "flashcard_evidence_count",
    "weak_reason",
    "last_assessed_at",
}


def _headers(user_id: UUID, settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id, settings)}",
    }


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _create_user(engine: Engine, email: str) -> UUID:
    with Session(engine) as db:
        user = User(
            email=email,
            password_hash="unused-test-password-hash",
            display_name="Learning route test user",
        )
        db.add(user)
        db.commit()
        return user.id


def _create_subject(
    engine: Engine,
    user_id: UUID,
    name: str | None = None,
) -> UUID:
    with Session(engine) as db:
        subject = Subject(
            user_id=user_id,
            name=name or f"Subject {uuid4()}",
        )
        db.add(subject)
        db.commit()
        return subject.id


def _create_lecture(
    engine: Engine,
    subject_id: UUID,
    title: str = "Cell structure",
) -> UUID:
    with Session(engine) as db:
        lecture = Lecture(
            subject_id=subject_id,
            title=title,
            processing_status="ready",
            processing_attempt=1,
            processing_version=1,
        )
        db.add(lecture)
        db.commit()
        return lecture.id


def _add_quiz(
    engine: Engine,
    *,
    user_id: UUID,
    lecture_id: UUID,
    outcomes: list[bool],
) -> None:
    with Session(engine) as db:
        quiz = Quiz(
            user_id=user_id,
            lecture_id=lecture_id,
            title="Quiz",
            status="ready",
            generation_version=1,
        )
        db.add(quiz)
        db.flush()
        attempt = QuizAttempt(
            quiz_id=quiz.id,
            user_id=user_id,
            status="submitted",
            started_at=FIXED_NOW,
            submitted_at=FIXED_NOW,
            score=Decimal("1.00") * len([item for item in outcomes if item]),
            correct_count=len([item for item in outcomes if item]),
            question_count=len(outcomes),
        )
        db.add(attempt)
        db.flush()
        for position, outcome in enumerate(outcomes):
            question = Question(
                quiz_id=quiz.id,
                position=position,
                question_type="multiple_choice",
                prompt=f"Question {position} {uuid4()}",
                options=["A", "B"],
                correct_answer={"option": "A"},
                source_refs=[{"start_seconds": 0.0, "end_seconds": 1.0}],
            )
            db.add(question)
            db.flush()
            db.add(
                QuizAnswer(
                    attempt_id=attempt.id,
                    question_id=question.id,
                    answer={"option": "A" if outcome else "B"},
                    is_correct=outcome,
                    points_awarded=(
                        Decimal("1.00") if outcome else Decimal("0.00")
                    ),
                    answered_at=FIXED_NOW,
                )
            )
        db.commit()


def _add_reviews(
    engine: Engine,
    *,
    user_id: UUID,
    lecture_id: UUID,
    ratings: list[str],
) -> None:
    with Session(engine) as db:
        card = Flashcard(
            user_id=user_id,
            lecture_id=lecture_id,
            front=f"Front {uuid4()}",
            back="Back",
            due_at=FIXED_NOW + timedelta(days=7),
        )
        db.add(card)
        db.flush()
        for rating in ratings:
            db.add(
                FlashcardReview(
                    flashcard_id=card.id,
                    user_id=user_id,
                    idempotency_key=str(uuid4()),
                    rating=rating,
                    reviewed_at=FIXED_NOW,
                    interval_days_after=1,
                    due_at_after=FIXED_NOW + timedelta(days=1),
                )
            )
        db.commit()


def _add_performance(
    engine: Engine,
    *,
    user_id: UUID,
    subject_id: UUID,
    topic_key: str,
    mastery_score: str,
    evidence_count: int,
    weak_reason: str | None = None,
    last_assessed_at: datetime | None = FIXED_NOW,
) -> UUID:
    with Session(engine) as db:
        row = TopicPerformance(
            user_id=user_id,
            subject_id=subject_id,
            scope_key=subject_id,
            topic_key=topic_key,
            mastery_score=Decimal(mastery_score),
            evidence_count=evidence_count,
            weak_reason=weak_reason,
            last_assessed_at=last_assessed_at,
            updated_at=FIXED_NOW,
        )
        db.add(row)
        db.commit()
        return row.id


def _performance_count(engine: Engine) -> int:
    with Session(engine) as db:
        return (
            db.scalar(select(func.count()).select_from(TopicPerformance)) or 0
        )


def _performance_snapshot(engine: Engine) -> list[tuple[object, ...]]:
    with Session(engine) as db:
        rows = list(
            db.scalars(
                select(TopicPerformance).order_by(TopicPerformance.id)
            )
        )
        return [
            (
                row.id,
                row.user_id,
                row.subject_id,
                row.scope_key,
                row.topic_key,
                row.mastery_score,
                row.evidence_count,
                row.weak_reason,
                row.last_assessed_at,
                row.updated_at,
            )
            for row in rows
        ]


def _assert_safe_item(item: dict[str, object], owner_id: UUID) -> None:
    assert set(item) == ITEM_KEYS
    for forbidden in (
        "user_id",
        "scope_key",
        "id",
        "updated_at",
    ):
        assert forbidden not in item
    assert str(owner_id) not in [str(value) for value in item.values()]


def test_detect_returns_calculated_results_and_persists(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner_id = _create_user(auth_engine, "gaps-detect@example.edu")
    subject_id = _create_subject(auth_engine, owner_id, "Biology")
    lecture_id = _create_lecture(auth_engine, subject_id, "Cell structure")
    _add_quiz(
        auth_engine,
        user_id=owner_id,
        lecture_id=lecture_id,
        outcomes=[True, True],
    )
    _add_reviews(
        auth_engine,
        user_id=owner_id,
        lecture_id=lecture_id,
        ratings=["easy"],
    )
    headers = _headers(owner_id, auth_settings)
    url = "/api/v1/learning/gaps/detect"

    response = auth_client.post(url, headers=headers, json={})
    assert response.status_code == 200
    assert set(response.json()) == {"data"}
    data = response.json()["data"]
    assert set(data) == {"items"}
    assert len(data["items"]) == 1
    item = data["items"][0]
    _assert_safe_item(item, owner_id)
    assert item["topic_key"] == lecture_topic_key(lecture_id)
    assert item["topic_name"] == "Cell structure"
    assert item["subject_id"] == str(subject_id)
    assert item["mastery_score"] == 1.0
    assert item["classification"] == "strong"
    assert item["evidence_count"] == 3
    assert item["quiz_evidence_count"] == 2
    assert item["flashcard_evidence_count"] == 1
    assert item["weak_reason"] is None
    assert _parse_timestamp(item["last_assessed_at"]) == FIXED_NOW
    assert (
        _parse_timestamp(item["last_assessed_at"]).utcoffset()
        == timedelta(0)
    )
    for forbidden in ("user_id", "scope_key", str(owner_id), "updated_at"):
        assert forbidden not in response.text

    with Session(auth_engine) as db:
        rows = list(db.scalars(select(TopicPerformance)))
        assert len(rows) == 1
        assert rows[0].user_id == owner_id
        assert rows[0].scope_key == subject_id

    no_body = auth_client.post(url, headers=headers)
    assert no_body.status_code == 200
    assert len(no_body.json()["data"]["items"]) == 1
    assert _performance_count(auth_engine) == 1


def test_empty_history_returns_valid_empty_responses(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner_id = _create_user(auth_engine, "gaps-empty@example.edu")
    headers = _headers(owner_id, auth_settings)

    detected = auth_client.post(
        "/api/v1/learning/gaps/detect",
        headers=headers,
        json={},
    )
    listed = auth_client.get("/api/v1/learning/gaps", headers=headers)

    assert detected.status_code == 200
    assert detected.json() == {"data": {"items": []}}
    assert listed.status_code == 200
    assert listed.json() == {
        "data": {
            "items": [],
            "pagination": {"limit": 20, "offset": 0, "total": 0},
        }
    }
    assert _performance_count(auth_engine) == 0


def test_detect_filters_ownership_and_validation(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner_id = _create_user(auth_engine, "gaps-filter-owner@example.edu")
    subject_a = _create_subject(auth_engine, owner_id, "Subject A")
    subject_b = _create_subject(auth_engine, owner_id, "Subject B")
    lecture_a = _create_lecture(auth_engine, subject_a, "Topic A")
    lecture_b = _create_lecture(auth_engine, subject_b, "Topic B")
    _add_quiz(
        auth_engine,
        user_id=owner_id,
        lecture_id=lecture_a,
        outcomes=[True, True],
    )
    _add_quiz(
        auth_engine,
        user_id=owner_id,
        lecture_id=lecture_b,
        outcomes=[False, False],
    )
    other_id = _create_user(auth_engine, "gaps-filter-other@example.edu")
    other_subject = _create_subject(auth_engine, other_id, "Other subject")
    other_lecture = _create_lecture(auth_engine, other_subject, "Other topic")
    _add_quiz(
        auth_engine,
        user_id=other_id,
        lecture_id=other_lecture,
        outcomes=[True, True],
    )
    headers = _headers(owner_id, auth_settings)
    url = "/api/v1/learning/gaps/detect"

    by_subject = auth_client.post(
        url,
        headers=headers,
        json={"subject_id": str(subject_a)},
    )
    assert by_subject.status_code == 200
    assert [item["topic_key"] for item in by_subject.json()["data"]["items"]] == [
        lecture_topic_key(lecture_a)
    ]

    by_lecture = auth_client.post(
        url,
        headers=headers,
        json={"lecture_id": str(lecture_b)},
    )
    assert by_lecture.status_code == 200
    assert [item["topic_key"] for item in by_lecture.json()["data"]["items"]] == [
        lecture_topic_key(lecture_b)
    ]

    both = auth_client.post(
        url,
        headers=headers,
        json={
            "subject_id": str(subject_b),
            "lecture_id": str(lecture_b),
        },
    )
    assert both.status_code == 200
    assert [item["topic_key"] for item in both.json()["data"]["items"]] == [
        lecture_topic_key(lecture_b)
    ]

    other_detected = auth_client.post(
        "/api/v1/learning/gaps/detect",
        headers=_headers(other_id, auth_settings),
        json={},
    )
    assert other_detected.status_code == 200
    assert [
        item["topic_key"] for item in other_detected.json()["data"]["items"]
    ] == [lecture_topic_key(other_lecture)]

    for payload in (
        {"subject_id": str(subject_a), "lecture_id": str(lecture_b)},
        {"subject_id": str(other_subject)},
        {"lecture_id": str(other_lecture)},
        {"subject_id": str(uuid4())},
        {"lecture_id": str(uuid4())},
    ):
        rejected = auth_client.post(url, headers=headers, json=payload)
        assert rejected.status_code == 404
        assert rejected.json()["error"]["code"] == "not_found"
        assert owner_id.hex not in rejected.text

    for payload in (
        {"user_id": str(owner_id)},
        {"subject_id": "not-a-uuid"},
        {"lecture_id": 123},
        {"unexpected": True},
    ):
        invalid = auth_client.post(url, headers=headers, json=payload)
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"


def test_detect_route_delegates_to_service_and_maps_errors_safely(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner_id = _create_user(auth_engine, "gaps-spy@example.edu")
    subject_id = _create_subject(auth_engine, owner_id, "Biology")
    lecture_id = _create_lecture(auth_engine, subject_id, "Cell structure")
    _add_quiz(
        auth_engine,
        user_id=owner_id,
        lecture_id=lecture_id,
        outcomes=[True, True],
    )
    calls: list[tuple[UUID, UUID | None, UUID | None]] = []

    def spy(user_id: UUID, **_kwargs: object) -> list[object]:
        return []

    def spy_detect(
        db: Session,
        user_id: UUID,
        *,
        subject_id: UUID | None = None,
        lecture_id: UUID | None = None,
    ) -> list[object]:
        assert db is not None
        calls.append((user_id, subject_id, lecture_id))
        return spy(user_id)

    monkeypatch.setattr(
        "app.routes.learning.detect_learning_gaps",
        spy_detect,
    )
    headers = _headers(owner_id, auth_settings)
    response = auth_client.post(
        "/api/v1/learning/gaps/detect",
        headers=headers,
        json={"subject_id": str(subject_id), "lecture_id": str(lecture_id)},
    )
    assert response.status_code == 200
    assert response.json() == {"data": {"items": []}}
    assert calls == [(owner_id, subject_id, lecture_id)]
    assert _performance_count(auth_engine) == 0

    def raise_missing(*_args: object, **_kwargs: object) -> list[object]:
        raise GapDetectorScopeNotFound

    monkeypatch.setattr(
        "app.routes.learning.detect_learning_gaps",
        raise_missing,
    )
    not_found = auth_client.post(
        "/api/v1/learning/gaps/detect",
        headers=headers,
        json={},
    )
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "not_found"
    assert "secret" not in not_found.text

    def raise_persistence(*_args: object, **_kwargs: object) -> list[object]:
        raise GapDetectorPersistenceError("secret database detail")

    monkeypatch.setattr(
        "app.routes.learning.detect_learning_gaps",
        raise_persistence,
    )
    failed = auth_client.post(
        "/api/v1/learning/gaps/detect",
        headers=headers,
        json={},
    )
    assert failed.status_code == 500
    assert failed.json()["error"]["code"] == "internal_error"
    assert "secret database detail" not in failed.text
    assert "secret database detail" not in failed.json()["error"]["message"]


def test_get_gaps_is_owner_scoped_filtered_and_read_only(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner_id = _create_user(auth_engine, "gaps-get-owner@example.edu")
    subject_a = _create_subject(auth_engine, owner_id, "Subject A")
    subject_b = _create_subject(auth_engine, owner_id, "Subject B")
    lecture_a = _create_lecture(auth_engine, subject_a, "Cell structure")
    _add_performance(
        auth_engine,
        user_id=owner_id,
        subject_id=subject_a,
        topic_key=lecture_topic_key(lecture_a),
        mastery_score="0.400",
        evidence_count=3,
        weak_reason="low_quiz_accuracy",
    )
    _add_performance(
        auth_engine,
        user_id=owner_id,
        subject_id=subject_b,
        topic_key="legacy_topic",
        mastery_score="0.800",
        evidence_count=2,
    )
    other_id = _create_user(auth_engine, "gaps-get-other@example.edu")
    other_subject = _create_subject(auth_engine, other_id, "Other subject")
    _add_performance(
        auth_engine,
        user_id=other_id,
        subject_id=other_subject,
        topic_key="other_secret_topic",
        mastery_score="0.100",
        evidence_count=5,
        weak_reason="low_quiz_accuracy",
    )
    headers = _headers(owner_id, auth_settings)
    before = _performance_snapshot(auth_engine)

    full = auth_client.get("/api/v1/learning/gaps", headers=headers)
    assert full.status_code == 200
    assert full.json()["data"]["pagination"] == {
        "limit": 20,
        "offset": 0,
        "total": 2,
    }
    items = full.json()["data"]["items"]
    assert [item["topic_key"] for item in items] == [
        lecture_topic_key(lecture_a),
        "legacy_topic",
    ]
    first, second = items
    _assert_safe_item(first, owner_id)
    _assert_safe_item(second, owner_id)
    assert first["topic_name"] == "Cell structure"
    assert first["classification"] == "weak"
    assert first["weak_reason"] == "low_quiz_accuracy"
    assert first["quiz_evidence_count"] is None
    assert first["flashcard_evidence_count"] is None
    assert first["mastery_score"] == 0.4
    assert _parse_timestamp(first["last_assessed_at"]) == FIXED_NOW
    assert second["topic_name"] == "legacy_topic"
    assert second["classification"] == "strong"
    assert "other_secret_topic" not in full.text
    assert str(other_id) not in full.text
    for forbidden in ("user_id", "scope_key", str(owner_id)):
        assert forbidden not in full.text

    subject_filtered = auth_client.get(
        f"/api/v1/learning/gaps?subject_id={subject_a}",
        headers=headers,
    )
    assert subject_filtered.status_code == 200
    assert subject_filtered.json()["data"]["pagination"]["total"] == 1
    assert [
        item["topic_key"]
        for item in subject_filtered.json()["data"]["items"]
    ] == [lecture_topic_key(lecture_a)]

    for subject_filter in (other_subject, uuid4()):
        missing = auth_client.get(
            f"/api/v1/learning/gaps?subject_id={subject_filter}",
            headers=headers,
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "not_found"

    after = _performance_snapshot(auth_engine)
    assert after == before


def test_get_gaps_classification_filters_ordering_and_pagination(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner_id = _create_user(auth_engine, "gaps-page@example.edu")
    subject_id = _create_subject(auth_engine, owner_id, "Biology")
    seeded = [
        ("atomic_insufficient", "0.100", 1, None),
        ("bond_weak", "0.200", 3, "low_quiz_accuracy"),
        ("cell_developing", "0.600", 4, None),
        ("dna_strong", "0.900", 2, None),
        ("enzyme_insufficient", "0.900", 1, None),
    ]
    for topic_key, mastery, evidence, weak_reason in seeded:
        _add_performance(
            auth_engine,
            user_id=owner_id,
            subject_id=subject_id,
            topic_key=topic_key,
            mastery_score=mastery,
            evidence_count=evidence,
            weak_reason=weak_reason,
            last_assessed_at=None,
        )
    headers = _headers(owner_id, auth_settings)
    url = "/api/v1/learning/gaps"

    full = auth_client.get(url, headers=headers)
    assert full.status_code == 200
    items = full.json()["data"]["items"]
    assert [item["topic_key"] for item in items] == [
        "atomic_insufficient",
        "bond_weak",
        "cell_developing",
        "dna_strong",
        "enzyme_insufficient",
    ]
    assert [item["classification"] for item in items] == [
        "insufficient_evidence",
        "weak",
        "developing",
        "strong",
        "insufficient_evidence",
    ]
    assert all(item["last_assessed_at"] is None for item in items)
    assert [item["mastery_score"] for item in items] == [
        0.1,
        0.2,
        0.6,
        0.9,
        0.9,
    ]
    assert [item["evidence_count"] for item in items] == [1, 3, 4, 2, 1]

    repeated = auth_client.get(url, headers=headers)
    assert [item["topic_key"] for item in repeated.json()["data"]["items"]] == [
        item["topic_key"] for item in items
    ]

    expected_filters = {
        "weak": ["bond_weak"],
        "developing": ["cell_developing"],
        "strong": ["dna_strong"],
        "insufficient_evidence": [
            "atomic_insufficient",
            "enzyme_insufficient",
        ],
    }
    for classification, expected_keys in expected_filters.items():
        filtered = auth_client.get(
            f"{url}?classification={classification}",
            headers=headers,
        )
        assert filtered.status_code == 200
        assert [
            item["topic_key"]
            for item in filtered.json()["data"]["items"]
        ] == expected_keys
        assert filtered.json()["data"]["pagination"]["total"] == len(
            expected_keys
        )
        assert all(
            item["classification"] == classification
            for item in filtered.json()["data"]["items"]
        )

    page_one = auth_client.get(f"{url}?limit=2&offset=0", headers=headers)
    page_two = auth_client.get(f"{url}?limit=2&offset=2", headers=headers)
    page_three = auth_client.get(f"{url}?limit=2&offset=4", headers=headers)
    combined = [
        item["topic_key"]
        for response in (page_one, page_two, page_three)
        for item in response.json()["data"]["items"]
    ]
    assert combined == [item["topic_key"] for item in items]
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

    for query in (
        "classification=unknown",
        "limit=0",
        "limit=101",
        "offset=-1",
        "subject_id=not-a-uuid",
    ):
        invalid = auth_client.get(f"{url}?{query}", headers=headers)
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/v1/learning/gaps/detect"),
        ("GET", "/api/v1/learning/gaps"),
    ],
)
def test_learning_gap_routes_require_authentication(
    auth_client: TestClient,
    method: str,
    path: str,
) -> None:
    response = auth_client.request(method, path)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"
