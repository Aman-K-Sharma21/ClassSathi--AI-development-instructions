from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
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
    RevisionPlan,
    RevisionTask,
    Subject,
    TopicPerformance,
    User,
)
from app.services.analytics_service import (
    AnalyticsPersistenceError,
    AnalyticsRequestError,
    AnalyticsScopeNotFound,
    get_learning_analytics as real_get_learning_analytics,
)

URL = "/api/v1/analytics/overview"
TOP_KEYS = {
    "period",
    "overall",
    "learning_gaps",
    "subjects",
    "activity_timeline",
}
PERIOD_KEYS = {
    "period_days",
    "start_date",
    "end_date",
    "start_at",
    "end_at",
    "timezone",
    "timezone_fallback",
}
QUIZ_KEYS = {
    "submitted_attempts",
    "graded_questions",
    "correct_answers",
    "accuracy_percentage",
    "average_quiz_percentage",
}
FLASHCARD_KEYS = {
    "total_reviews",
    "rating_counts",
    "distinct_reviewed_flashcards",
    "due_flashcards",
    "overdue_flashcards",
}
RATING_KEYS = {"again", "hard", "good", "easy"}
REVISION_KEYS = {
    "total_tasks",
    "completed_tasks",
    "pending_tasks",
    "skipped_tasks",
    "completion_percentage",
}
GAP_KEYS = {
    "weak",
    "developing",
    "strong",
    "insufficient_evidence",
    "total_topics",
}
OVERALL_KEYS = {"quizzes", "flashcards", "revision"}
SUBJECT_KEYS = {
    "subject_id",
    "subject_name",
    "quizzes",
    "flashcards",
    "revision",
    "learning_gaps",
}
DAY_KEYS = {
    "activity_date",
    "quiz_attempts",
    "flashcard_reviews",
    "completed_revision_tasks",
    "total_events",
}
SNAPSHOT_MODELS = (
    User,
    Subject,
    Lecture,
    Quiz,
    Question,
    QuizAttempt,
    QuizAnswer,
    Flashcard,
    FlashcardReview,
    RevisionPlan,
    RevisionTask,
    TopicPerformance,
)


def _headers(user_id: UUID, settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id, settings)}",
    }


def _parse_instant(value: str) -> datetime:
    assert value.endswith("Z")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.utcoffset() == timedelta(0)
    return parsed


def _create_user(
    engine: Engine,
    email: str | None = None,
    timezone_name: str = "UTC",
) -> UUID:
    with Session(engine) as db:
        user = User(
            email=email or f"analytics-route-{uuid4()}@example.edu",
            password_hash="unused-test-password-hash",
            display_name="Analytics route test user",
            timezone=timezone_name,
        )
        db.add(user)
        db.commit()
        return user.id


def _create_subject(engine: Engine, user_id: UUID, name: str) -> UUID:
    with Session(engine) as db:
        subject = Subject(user_id=user_id, name=name)
        db.add(subject)
        db.commit()
        return subject.id


def _create_lecture(engine: Engine, subject_id: UUID) -> UUID:
    with Session(engine) as db:
        lecture = Lecture(
            subject_id=subject_id,
            title="Lecture",
            processing_status="ready",
            processing_version=1,
        )
        db.add(lecture)
        db.commit()
        return lecture.id


def _add_quiz(
    engine: Engine,
    *,
    user_id: UUID,
    lecture_id: UUID | None,
    prompt: str = "Question prompt",
) -> tuple[UUID, UUID]:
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
        question = Question(
            quiz_id=quiz.id,
            position=0,
            question_type="multiple_choice",
            prompt=prompt,
            options=["A", "B"],
            correct_answer={"option": "A"},
        )
        db.add(question)
        db.commit()
        return quiz.id, question.id


def _add_submitted_attempt(
    engine: Engine,
    *,
    quiz_id: UUID,
    question_id: UUID,
    user_id: UUID,
    submitted_at: datetime,
    is_correct: bool = True,
) -> UUID:
    with Session(engine) as db:
        attempt = QuizAttempt(
            quiz_id=quiz_id,
            user_id=user_id,
            status="submitted",
            started_at=submitted_at - timedelta(minutes=5),
            submitted_at=submitted_at,
            score=Decimal("1.00") if is_correct else Decimal("0.00"),
            correct_count=1 if is_correct else 0,
            question_count=1,
        )
        db.add(attempt)
        db.flush()
        db.add(
            QuizAnswer(
                attempt_id=attempt.id,
                question_id=question_id,
                answer={"option": "A"},
                is_correct=is_correct,
                points_awarded=(
                    Decimal("1.00") if is_correct else Decimal("0.00")
                ),
                answered_at=submitted_at,
            )
        )
        db.commit()
        return attempt.id


def _add_flashcard(
    engine: Engine,
    *,
    user_id: UUID,
    lecture_id: UUID | None,
    due_at: datetime,
    front: str = "Front",
    back: str = "Back",
) -> UUID:
    with Session(engine) as db:
        card = Flashcard(
            user_id=user_id,
            lecture_id=lecture_id,
            front=front,
            back=back,
            due_at=due_at,
        )
        db.add(card)
        db.commit()
        return card.id


def _add_review(
    engine: Engine,
    *,
    user_id: UUID,
    flashcard_id: UUID,
    rating: str,
    reviewed_at: datetime,
) -> UUID:
    with Session(engine) as db:
        review = FlashcardReview(
            user_id=user_id,
            flashcard_id=flashcard_id,
            idempotency_key=str(uuid4()),
            rating=rating,
            reviewed_at=reviewed_at,
            interval_days_after=1,
            due_at_after=reviewed_at + timedelta(days=1),
        )
        db.add(review)
        db.commit()
        return review.id


def _add_plan(
    engine: Engine,
    *,
    user_id: UUID,
    subject_id: UUID | None,
) -> UUID:
    with Session(engine) as db:
        plan = RevisionPlan(
            user_id=user_id,
            subject_id=subject_id,
            title="Analytics plan",
            start_date=date(2026, 11, 1),
            end_date=date(2027, 2, 1),
            target_date=None,
            status="active",
        )
        db.add(plan)
        db.commit()
        return plan.id


def _add_task(
    engine: Engine,
    *,
    plan_id: UUID,
    status: str = "pending",
    position: int = 0,
    completed_at: datetime | None = None,
) -> UUID:
    with Session(engine) as db:
        task = RevisionTask(
            revision_plan_id=plan_id,
            title="Analytics task",
            task_type="review_notes",
            scheduled_for=date(2026, 12, 27),
            status=status,
            position=position,
            completed_at=completed_at,
        )
        db.add(task)
        db.commit()
        return task.id


def _add_topic(
    engine: Engine,
    *,
    user_id: UUID,
    subject_id: UUID | None,
    mastery_score: str = "0.400",
    evidence_count: int = 3,
) -> UUID:
    with Session(engine) as db:
        row = TopicPerformance(
            user_id=user_id,
            subject_id=subject_id,
            scope_key=subject_id or UUID(int=0),
            topic_key=f"lecture:{uuid4().hex}",
            mastery_score=Decimal(mastery_score),
            evidence_count=evidence_count,
            weak_reason=None,
            last_assessed_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        db.add(row)
        db.commit()
        return row.id


def _seed_subject_activity(
    engine: Engine,
    *,
    user_id: UUID,
    subject_id: UUID,
    event_time: datetime,
    correct: bool = True,
    rating: str = "good",
) -> None:
    lecture_id = _create_lecture(engine, subject_id)
    quiz_id, question_id = _add_quiz(
        engine,
        user_id=user_id,
        lecture_id=lecture_id,
        prompt="Secret question prompt",
    )
    _add_submitted_attempt(
        engine,
        quiz_id=quiz_id,
        question_id=question_id,
        user_id=user_id,
        submitted_at=event_time,
        is_correct=correct,
    )
    card_id = _add_flashcard(
        engine,
        user_id=user_id,
        lecture_id=lecture_id,
        due_at=datetime.now(timezone.utc) - timedelta(days=2),
        front="Secret card front",
        back="Secret card back",
    )
    _add_review(
        engine,
        user_id=user_id,
        flashcard_id=card_id,
        rating=rating,
        reviewed_at=event_time,
    )
    plan_id = _add_plan(engine, user_id=user_id, subject_id=subject_id)
    _add_task(
        engine,
        plan_id=plan_id,
        status="completed",
        position=0,
        completed_at=event_time,
    )
    _add_task(engine, plan_id=plan_id, status="pending", position=1)
    _add_topic(
        engine,
        user_id=user_id,
        subject_id=subject_id,
        mastery_score="0.400",
        evidence_count=3,
    )


def _snapshot(engine: Engine) -> list[tuple[str, tuple[tuple[object, ...], ...]]]:
    snapshot: list[tuple[str, tuple[tuple[object, ...], ...]]] = []
    with Session(engine) as db:
        for model in SNAPSHOT_MODELS:
            rows = list(db.scalars(select(model)))
            rows.sort(key=lambda row: row.id)
            columns = tuple(model.__table__.columns)
            snapshot.append(
                (
                    model.__name__,
                    tuple(
                        tuple(getattr(row, column.name) for column in columns)
                        for row in rows
                    ),
                )
            )
    return snapshot


def test_overview_requires_authentication(auth_client: TestClient) -> None:
    response = auth_client.get(URL)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"
    assert "data" not in response.json()


def test_overview_periods_and_query_validation(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner = _create_user(auth_engine)
    headers = _headers(owner, auth_settings)

    default = auth_client.get(URL, headers=headers)
    assert default.status_code == 200
    period = default.json()["data"]["period"]
    assert period["period_days"] == 30
    assert len(default.json()["data"]["activity_timeline"]) == 30
    start_date = date.fromisoformat(period["start_date"])
    end_date = date.fromisoformat(period["end_date"])
    assert (end_date - start_date).days == 29
    start_at = _parse_instant(period["start_at"])
    end_at = _parse_instant(period["end_at"])
    assert end_at > start_at

    for days in (7, 30, 90):
        response = auth_client.get(
            f"{URL}?period_days={days}",
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert set(data) == TOP_KEYS
        assert data["period"]["period_days"] == days
        assert len(data["activity_timeline"]) == days
        local_start = date.fromisoformat(data["period"]["start_date"])
        local_end = date.fromisoformat(data["period"]["end_date"])
        assert (local_end - local_start).days == days - 1
        _parse_instant(data["period"]["start_at"])
        _parse_instant(data["period"]["end_at"])

    for invalid_period in ("0", "14", "31", "91", "abc", "7.5", "true"):
        response = auth_client.get(
            f"{URL}?period_days={invalid_period}",
            headers=headers,
        )
        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "validation_error"
        assert error["message"] == "Request validation failed."

    malformed_period = auth_client.get(
        f"{URL}?period_days=abc",
        headers=headers,
    )
    assert malformed_period.status_code == 422
    malformed_error = malformed_period.json()["error"]
    assert malformed_error["code"] == "validation_error"
    assert malformed_error["details"]
    assert malformed_error["details"][0]["field"] == "period_days"

    malformed_subject = auth_client.get(
        f"{URL}?subject_id=not-a-uuid",
        headers=headers,
    )
    assert malformed_subject.status_code == 422
    assert malformed_subject.json()["error"]["code"] == "validation_error"


def test_overview_serializes_all_sections_and_isolates_other_users(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner = _create_user(auth_engine, timezone_name="Asia/Kolkata")
    biology = _create_subject(auth_engine, owner, "Biology")
    empty_subject = _create_subject(auth_engine, owner, "Empty subject")
    now_ref = datetime.now(timezone.utc)
    event_time = now_ref - timedelta(hours=1)
    _seed_subject_activity(
        auth_engine,
        user_id=owner,
        subject_id=biology,
        event_time=event_time,
    )

    other = _create_user(auth_engine)
    other_subject = _create_subject(auth_engine, other, "Other private subject")
    _seed_subject_activity(
        auth_engine,
        user_id=other,
        subject_id=other_subject,
        event_time=now_ref - timedelta(minutes=30),
        correct=False,
        rating="again",
    )
    headers = _headers(owner, auth_settings)
    before = _snapshot(auth_engine)

    response = auth_client.get(URL, headers=headers)
    assert response.status_code == 200
    assert set(response.json()) == {"data"}
    data = response.json()["data"]
    assert set(data) == TOP_KEYS
    assert set(data["period"]) == PERIOD_KEYS
    assert data["period"]["period_days"] == 30
    assert data["period"]["timezone"] == "Asia/Kolkata"
    assert data["period"]["timezone_fallback"] is False
    start_at = _parse_instant(data["period"]["start_at"])
    end_at = _parse_instant(data["period"]["end_at"])
    assert start_at.date() <= date.fromisoformat(data["period"]["start_date"])
    assert end_at > start_at

    overall = data["overall"]
    assert set(overall) == OVERALL_KEYS
    assert set(overall["quizzes"]) == QUIZ_KEYS
    assert overall["quizzes"] == {
        "submitted_attempts": 1,
        "graded_questions": 1,
        "correct_answers": 1,
        "accuracy_percentage": 100.0,
        "average_quiz_percentage": 100.0,
    }
    assert set(overall["flashcards"]) == FLASHCARD_KEYS
    assert set(overall["flashcards"]["rating_counts"]) == RATING_KEYS
    assert overall["flashcards"] == {
        "total_reviews": 1,
        "rating_counts": {
            "again": 0,
            "hard": 0,
            "good": 1,
            "easy": 0,
        },
        "distinct_reviewed_flashcards": 1,
        "due_flashcards": 1,
        "overdue_flashcards": 1,
    }
    assert set(overall["revision"]) == REVISION_KEYS
    assert overall["revision"] == {
        "total_tasks": 2,
        "completed_tasks": 1,
        "pending_tasks": 1,
        "skipped_tasks": 0,
        "completion_percentage": 50.0,
    }
    assert set(data["learning_gaps"]) == GAP_KEYS
    assert data["learning_gaps"] == {
        "weak": 1,
        "developing": 0,
        "strong": 0,
        "insufficient_evidence": 0,
        "total_topics": 1,
    }

    subjects = data["subjects"]
    assert [row["subject_name"] for row in subjects] == [
        "Biology",
        "Empty subject",
    ]
    for row in subjects:
        assert set(row) == SUBJECT_KEYS
        assert set(row["quizzes"]) == QUIZ_KEYS
        assert set(row["flashcards"]) == FLASHCARD_KEYS
        assert set(row["flashcards"]["rating_counts"]) == RATING_KEYS
        assert set(row["revision"]) == REVISION_KEYS
        assert set(row["learning_gaps"]) == GAP_KEYS
    biology_row, empty_row = subjects
    assert biology_row["subject_id"] == str(biology)
    assert biology_row["quizzes"] == overall["quizzes"]
    assert biology_row["flashcards"] == overall["flashcards"]
    assert biology_row["revision"] == overall["revision"]
    assert biology_row["learning_gaps"] == data["learning_gaps"]
    assert empty_row["subject_id"] == str(empty_subject)
    assert empty_row["quizzes"] == {
        "submitted_attempts": 0,
        "graded_questions": 0,
        "correct_answers": 0,
        "accuracy_percentage": None,
        "average_quiz_percentage": None,
    }
    assert empty_row["flashcards"]["total_reviews"] == 0
    assert empty_row["flashcards"]["rating_counts"] == {
        "again": 0,
        "hard": 0,
        "good": 0,
        "easy": 0,
    }
    assert empty_row["flashcards"]["distinct_reviewed_flashcards"] == 0
    assert empty_row["revision"]["total_tasks"] == 0
    assert empty_row["revision"]["completion_percentage"] is None
    assert empty_row["learning_gaps"]["total_topics"] == 0

    timeline = data["activity_timeline"]
    assert len(timeline) == 30
    assert [row["activity_date"] for row in timeline] == sorted(
        row["activity_date"] for row in timeline
    )
    for day in timeline:
        assert set(day) == DAY_KEYS
        assert date.fromisoformat(day["activity_date"]).isoformat() == (
            day["activity_date"]
        )
    expected_local_date = event_time.astimezone(
        ZoneInfo("Asia/Kolkata")
    ).date()
    active_days = [day for day in timeline if day["total_events"]]
    assert len(active_days) == 1
    assert active_days[0] == {
        "activity_date": expected_local_date.isoformat(),
        "quiz_attempts": 1,
        "flashcard_reviews": 1,
        "completed_revision_tasks": 1,
        "total_events": 3,
    }

    text = response.text
    for forbidden in (
        "user_id",
        "password_hash",
        str(owner),
        "Secret question prompt",
        "Secret card front",
        "Secret card back",
        "Other private subject",
    ):
        assert forbidden not in text

    for rejected_subject in (other_subject, uuid4()):
        rejected = auth_client.get(
            f"{URL}?subject_id={rejected_subject}",
            headers=headers,
        )
        assert rejected.status_code == 404
        error = rejected.json()["error"]
        assert error["code"] == "not_found"
        assert error["message"] == "Subject not found."
        assert "Other private subject" not in rejected.text
        assert str(other) not in rejected.text

    assert _snapshot(auth_engine) == before


def test_overview_delegates_to_service_and_excludes_detection_and_generation(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _create_user(auth_engine)
    subject = _create_subject(auth_engine, owner, "Biology")
    now_ref = datetime.now(timezone.utc)
    _seed_subject_activity(
        auth_engine,
        user_id=owner,
        subject_id=subject,
        event_time=now_ref - timedelta(hours=1),
    )
    calls: list[tuple[UUID, dict[str, object]]] = []

    def spy(db: Session, user_id: UUID, **kwargs: object) -> object:
        calls.append((user_id, kwargs))
        return real_get_learning_analytics(db, user_id, **kwargs)

    def forbidden_call(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("unexpected analytics side effect")

    monkeypatch.setattr(
        "app.routes.analytics.get_learning_analytics",
        spy,
    )
    monkeypatch.setattr(
        "app.services.gap_detector.detect_learning_gaps",
        forbidden_call,
    )
    monkeypatch.setattr(
        "app.services.revision_planner.generate_revision_plan",
        forbidden_call,
    )
    headers = _headers(owner, auth_settings)
    before = _snapshot(auth_engine)

    default = auth_client.get(URL, headers=headers)
    assert default.status_code == 200
    assert calls[-1] == (
        owner,
        {"period_days": 30, "subject_id": None},
    )
    filtered = auth_client.get(
        f"{URL}?period_days=7&subject_id={subject}",
        headers=headers,
    )
    assert filtered.status_code == 200
    assert filtered.json()["data"]["period"]["period_days"] == 7
    assert [row["subject_id"] for row in filtered.json()["data"]["subjects"]] == [
        str(subject)
    ]
    assert calls == [
        (owner, {"period_days": 30, "subject_id": None}),
        (owner, {"period_days": 7, "subject_id": subject}),
    ]
    assert _snapshot(auth_engine) == before


def test_overview_subject_filter_limits_overall_and_subject_breakdown(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner = _create_user(auth_engine)
    selected_subject = _create_subject(auth_engine, owner, "Selected")
    other_subject = _create_subject(auth_engine, owner, "Unselected")
    now_ref = datetime.now(timezone.utc)
    _seed_subject_activity(
        auth_engine,
        user_id=owner,
        subject_id=selected_subject,
        event_time=now_ref - timedelta(hours=2),
        rating="good",
    )
    _seed_subject_activity(
        auth_engine,
        user_id=owner,
        subject_id=other_subject,
        event_time=now_ref - timedelta(hours=1),
        correct=False,
        rating="again",
    )
    headers = _headers(owner, auth_settings)

    all_data = auth_client.get(URL, headers=headers).json()["data"]
    assert all_data["overall"]["quizzes"]["submitted_attempts"] == 2
    assert all_data["overall"]["quizzes"]["accuracy_percentage"] == 50.0
    assert len(all_data["subjects"]) == 2

    response = auth_client.get(
        f"{URL}?subject_id={selected_subject}",
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["overall"]["quizzes"]["submitted_attempts"] == 1
    assert data["overall"]["quizzes"]["accuracy_percentage"] == 100.0
    assert data["overall"]["flashcards"]["total_reviews"] == 1
    assert data["overall"]["flashcards"]["rating_counts"]["good"] == 1
    assert data["overall"]["revision"]["total_tasks"] == 2
    assert data["learning_gaps"]["weak"] == 1
    assert [row["subject_id"] for row in data["subjects"]] == [
        str(selected_subject)
    ]
    assert data["subjects"][0]["subject_name"] == "Selected"
    assert [day for day in data["activity_timeline"] if day["total_events"]]
    assert sum(day["total_events"] for day in data["activity_timeline"]) == 3
    assert "Unselected" not in response.text


def test_overview_empty_dataset_and_null_metrics(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner = _create_user(auth_engine, timezone_name="Invalid/Timezone")
    headers = _headers(owner, auth_settings)

    response = auth_client.get(URL, headers=headers)
    assert response.status_code == 200
    data = response.json()["data"]
    assert set(data["period"]) == PERIOD_KEYS
    assert data["period"]["period_days"] == 30
    assert data["period"]["timezone"] == "UTC"
    assert data["period"]["timezone_fallback"] is True
    start_at = _parse_instant(data["period"]["start_at"])
    end_at = _parse_instant(data["period"]["end_at"])
    assert start_at.utcoffset() == timedelta(0)
    assert end_at == start_at + timedelta(days=30)
    assert data["overall"]["quizzes"] == {
        "submitted_attempts": 0,
        "graded_questions": 0,
        "correct_answers": 0,
        "accuracy_percentage": None,
        "average_quiz_percentage": None,
    }
    assert data["overall"]["flashcards"] == {
        "total_reviews": 0,
        "rating_counts": {
            "again": 0,
            "hard": 0,
            "good": 0,
            "easy": 0,
        },
        "distinct_reviewed_flashcards": 0,
        "due_flashcards": 0,
        "overdue_flashcards": 0,
    }
    assert data["overall"]["revision"] == {
        "total_tasks": 0,
        "completed_tasks": 0,
        "pending_tasks": 0,
        "skipped_tasks": 0,
        "completion_percentage": None,
    }
    assert data["learning_gaps"] == {
        "weak": 0,
        "developing": 0,
        "strong": 0,
        "insufficient_evidence": 0,
        "total_topics": 0,
    }
    assert data["subjects"] == []
    assert len(data["activity_timeline"]) == 30
    assert all(day["total_events"] == 0 for day in data["activity_timeline"])
    assert all(day["quiz_attempts"] == 0 for day in data["activity_timeline"])
    assert all(
        day["flashcard_reviews"] == 0 for day in data["activity_timeline"]
    )
    assert all(
        day["completed_revision_tasks"] == 0
        for day in data["activity_timeline"]
    )
    assert "user_id" not in response.text

    _create_subject(auth_engine, owner, "No activity yet")
    with_subject = auth_client.get(URL, headers=headers)
    assert with_subject.status_code == 200
    subject_data = with_subject.json()["data"]
    assert len(subject_data["subjects"]) == 1
    row = subject_data["subjects"][0]
    assert row["subject_name"] == "No activity yet"
    assert row["quizzes"]["submitted_attempts"] == 0
    assert row["quizzes"]["accuracy_percentage"] is None
    assert row["quizzes"]["average_quiz_percentage"] is None
    assert row["flashcards"]["total_reviews"] == 0
    assert row["revision"]["total_tasks"] == 0
    assert row["revision"]["completion_percentage"] is None
    assert row["learning_gaps"]["total_topics"] == 0


def test_overview_domain_errors_map_safely_and_unexpected_errors_escape(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _create_user(auth_engine)
    headers = _headers(owner, auth_settings)

    def raiser(error: Exception) -> object:
        def fail(*_args: object, **_kwargs: object) -> object:
            raise error

        return fail

    cases = (
        (AnalyticsRequestError("secret request detail"), 422, "validation_error"),
        (AnalyticsScopeNotFound("secret scope detail"), 404, "not_found"),
        (
            AnalyticsPersistenceError("secret database detail"),
            500,
            "internal_error",
        ),
    )
    for error, expected_status, expected_code in cases:
        monkeypatch.setattr(
            "app.routes.analytics.get_learning_analytics",
            raiser(error),
        )
        response = auth_client.get(URL, headers=headers)
        assert response.status_code == expected_status
        payload = response.json()["error"]
        assert payload["code"] == expected_code
        assert payload["message"]
        assert "secret" not in response.text.lower()
        assert "traceback" not in response.text.lower()
        assert "sql" not in response.text.lower()

    monkeypatch.setattr(
        "app.routes.analytics.get_learning_analytics",
        raiser(RuntimeError("unexpected database failure")),
    )
    with pytest.raises(RuntimeError, match="unexpected database failure"):
        auth_client.get(URL, headers=headers)
