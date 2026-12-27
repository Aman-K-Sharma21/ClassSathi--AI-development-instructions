from collections.abc import Generator
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import Base, create_database_engine
from app.models import (
    Flashcard,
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
from app.services.gap_detector import lecture_topic_key
from app.services.revision_planner import (
    MAX_PLANNING_HORIZON_DAYS,
    RevisionPlannerPersistenceError,
    RevisionPlannerRequestError,
    RevisionPlannerScopeNotFound,
    generate_revision_plan,
)

FIXED_NOW = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def planner_engine() -> Generator[Engine, None, None]:
    engine = create_database_engine(
        Settings(
            _env_file=None,
            database_url="sqlite+pysqlite:///:memory:",
        )
    )
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def _create_user(
    engine: Engine,
    email: str,
    timezone_name: str = "UTC",
) -> UUID:
    with Session(engine) as db:
        user = User(
            email=email,
            password_hash="unused-test-password-hash",
            display_name="Planner test user",
            timezone=timezone_name,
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
    title: str,
) -> UUID:
    with Session(engine) as db:
        lecture = Lecture(
            subject_id=subject_id,
            title=title,
            processing_status="ready",
            processing_version=1,
        )
        db.add(lecture)
        db.commit()
        return lecture.id


def _add_topic(
    engine: Engine,
    *,
    user_id: UUID,
    subject_id: UUID,
    lecture_id: UUID,
    mastery_score: str = "0.400",
    evidence_count: int = 3,
    weak_reason: str | None = "low_quiz_accuracy",
) -> UUID:
    with Session(engine) as db:
        row = TopicPerformance(
            user_id=user_id,
            subject_id=subject_id,
            scope_key=subject_id,
            topic_key=lecture_topic_key(lecture_id),
            mastery_score=Decimal(mastery_score),
            evidence_count=evidence_count,
            weak_reason=weak_reason,
            last_assessed_at=FIXED_NOW,
            updated_at=FIXED_NOW,
        )
        db.add(row)
        db.commit()
        return row.id


def _add_flashcard(
    engine: Engine,
    *,
    user_id: UUID,
    lecture_id: UUID | None,
    due_at: datetime,
) -> UUID:
    with Session(engine) as db:
        card = Flashcard(
            user_id=user_id,
            lecture_id=lecture_id,
            front=f"Front {uuid4()}",
            back="Back",
            due_at=due_at,
            created_at=FIXED_NOW,
            updated_at=FIXED_NOW,
        )
        db.add(card)
        db.commit()
        return card.id


def _add_weak_quiz_evidence(
    engine: Engine,
    *,
    user_id: UUID,
    lecture_id: UUID,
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
            score=Decimal("0.00"),
            correct_count=0,
            question_count=2,
        )
        db.add(attempt)
        db.flush()
        for position in range(2):
            question = Question(
                quiz_id=quiz.id,
                position=position,
                question_type="multiple_choice",
                prompt=f"Question {position} {uuid4()}",
                options=["A", "B"],
                correct_answer={"option": "A"},
            )
            db.add(question)
            db.flush()
            db.add(
                QuizAnswer(
                    attempt_id=attempt.id,
                    question_id=question.id,
                    answer={"option": "B"},
                    is_correct=False,
                    points_awarded=Decimal("0.00"),
                    answered_at=FIXED_NOW,
                )
            )
        db.commit()


def _plan_count(engine: Engine) -> int:
    with Session(engine) as db:
        return (
            db.scalar(select(func.count()).select_from(RevisionPlan)) or 0
        )


def _task_count(engine: Engine) -> int:
    with Session(engine) as db:
        return (
            db.scalar(select(func.count()).select_from(RevisionTask)) or 0
        )


@pytest.mark.parametrize(
    ("mastery", "task_type", "priority", "title_part"),
    [
        ("0.400", "review_weak_topic", "high", "weak"),
        ("0.600", "review_developing_topic", "normal", "Review topic"),
    ],
)
def test_topic_classification_generates_expected_priority(
    planner_engine: Engine,
    mastery: str,
    task_type: str,
    priority: str,
    title_part: str,
) -> None:
    user_id = _create_user(planner_engine, f"{task_type}@example.edu")
    subject_id = _create_subject(planner_engine, user_id, "Biology")
    lecture_id = _create_lecture(planner_engine, subject_id, "Cell structure")
    topic_id = _add_topic(
        planner_engine,
        user_id=user_id,
        subject_id=subject_id,
        lecture_id=lecture_id,
        mastery_score=mastery,
        evidence_count=3,
    )

    with Session(planner_engine) as db:
        result = generate_revision_plan(db, user_id, now=FIXED_NOW)

    assert result.subject_id is None
    assert result.start_date == FIXED_NOW.date()
    assert result.end_date == date(2027, 1, 2)
    assert result.title.startswith("Revision plan")
    assert "Biology" not in result.title
    assert result.total_tasks == 1
    assert result.created_tasks == 1
    assert result.pending_tasks == 1
    assert result.completed_tasks == 0
    task = result.tasks[0]
    assert task.task_type == task_type
    assert task.priority == priority
    assert task.scheduled_for == FIXED_NOW.date()
    assert task.status == "pending"
    assert task.completed_at is None
    assert title_part in task.title
    assert "Cell structure" in task.title
    assert task.description
    assert task.lecture_id == lecture_id
    assert task.lecture_title == "Cell structure"
    assert task.topic_key == lecture_topic_key(lecture_id)

    with Session(planner_engine) as db:
        plan = db.get(RevisionPlan, result.plan_id)
        tasks = list(db.scalars(select(RevisionTask)))
    assert plan is not None
    assert plan.user_id == user_id
    assert plan.subject_id is None
    assert plan.status == "active"
    assert len(tasks) == 1
    assert tasks[0].topic_performance_id == topic_id
    assert tasks[0].lecture_id == lecture_id
    assert tasks[0].position == 0


def test_strong_and_insufficient_topics_do_not_generate_tasks(
    planner_engine: Engine,
) -> None:
    user_id = _create_user(planner_engine, "gaps-skip@example.edu")
    subject_id = _create_subject(planner_engine, user_id, "Biology")
    strong = _create_lecture(planner_engine, subject_id, "Strong topic")
    insufficient = _create_lecture(
        planner_engine,
        subject_id,
        "Insufficient topic",
    )
    _add_topic(
        planner_engine,
        user_id=user_id,
        subject_id=subject_id,
        lecture_id=strong,
        mastery_score="0.900",
        evidence_count=4,
        weak_reason=None,
    )
    _add_topic(
        planner_engine,
        user_id=user_id,
        subject_id=subject_id,
        lecture_id=insufficient,
        mastery_score="0.200",
        evidence_count=1,
        weak_reason=None,
    )

    with Session(planner_engine) as db:
        result = generate_revision_plan(db, user_id, now=FIXED_NOW)

    assert result.tasks == []
    assert result.total_tasks == 0
    assert result.created_tasks == 0
    assert result.pending_tasks == 0
    assert result.completed_tasks == 0
    assert _plan_count(planner_engine) == 1
    assert _task_count(planner_engine) == 0


def test_overdue_and_upcoming_flashcards_use_due_dates(
    planner_engine: Engine,
) -> None:
    user_id = _create_user(planner_engine, "cards-due@example.edu")
    subject_id = _create_subject(planner_engine, user_id, "Biology")
    overdue_lecture = _create_lecture(
        planner_engine,
        subject_id,
        "Overdue lecture",
    )
    upcoming_lecture = _create_lecture(
        planner_engine,
        subject_id,
        "Upcoming lecture",
    )
    beyond_lecture = _create_lecture(
        planner_engine,
        subject_id,
        "Beyond horizon",
    )
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=overdue_lecture,
        due_at=FIXED_NOW - timedelta(days=2),
    )
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=upcoming_lecture,
        due_at=FIXED_NOW + timedelta(days=2),
    )
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=beyond_lecture,
        due_at=FIXED_NOW + timedelta(days=8),
    )

    with Session(planner_engine) as db:
        result = generate_revision_plan(db, user_id, now=FIXED_NOW)

    assert result.total_tasks == 2
    by_lecture = {task.lecture_id: task for task in result.tasks}
    assert set(by_lecture) == {overdue_lecture, upcoming_lecture}
    overdue = by_lecture[overdue_lecture]
    assert overdue.task_type == "review_flashcards_overdue"
    assert overdue.priority == "high"
    assert overdue.scheduled_for == FIXED_NOW.date()
    upcoming = by_lecture[upcoming_lecture]
    assert upcoming.task_type == "review_flashcards_upcoming"
    assert upcoming.priority == "normal"
    assert upcoming.scheduled_for == date(2026, 12, 29)
    assert result.tasks[0].lecture_id == overdue_lecture


def test_flashcards_are_grouped_by_lecture(
    planner_engine: Engine,
) -> None:
    user_id = _create_user(planner_engine, "cards-group@example.edu")
    subject_id = _create_subject(planner_engine, user_id, "Biology")
    lecture_a = _create_lecture(planner_engine, subject_id, "Lecture A")
    lecture_b = _create_lecture(planner_engine, subject_id, "Lecture B")
    for due_at in (
        FIXED_NOW - timedelta(days=1),
        FIXED_NOW + timedelta(days=1),
        FIXED_NOW + timedelta(days=2),
    ):
        _add_flashcard(
            planner_engine,
            user_id=user_id,
            lecture_id=lecture_a,
            due_at=due_at,
        )
    for due_at in (
        FIXED_NOW + timedelta(days=1),
        FIXED_NOW + timedelta(days=3),
    ):
        _add_flashcard(
            planner_engine,
            user_id=user_id,
            lecture_id=lecture_b,
            due_at=due_at,
        )

    with Session(planner_engine) as db:
        result = generate_revision_plan(db, user_id, now=FIXED_NOW)

    assert result.total_tasks == 2
    by_lecture = {task.lecture_id: task for task in result.tasks}
    assert by_lecture[lecture_a].task_type == "review_flashcards_overdue"
    assert by_lecture[lecture_a].scheduled_for == FIXED_NOW.date()
    assert by_lecture[lecture_a].priority == "high"
    assert by_lecture[lecture_b].task_type == "review_flashcards_upcoming"
    assert by_lecture[lecture_b].scheduled_for == date(2026, 12, 28)
    assert by_lecture[lecture_b].priority == "normal"


def test_flashcards_without_lecture_attribution_are_ignored(
    planner_engine: Engine,
) -> None:
    user_id = _create_user(planner_engine, "cards-no-lecture@example.edu")
    subject_id = _create_subject(planner_engine, user_id, "Biology")
    lecture_id = _create_lecture(planner_engine, subject_id, "Attributed")
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=None,
        due_at=FIXED_NOW - timedelta(days=1),
    )
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=lecture_id,
        due_at=FIXED_NOW - timedelta(days=1),
    )
    with Session(planner_engine) as db:
        db.add(
            TopicPerformance(
                user_id=user_id,
                subject_id=subject_id,
                scope_key=subject_id,
                topic_key="non_lecture_topic",
                mastery_score=Decimal("0.100"),
                evidence_count=5,
                weak_reason="low_quiz_accuracy",
                last_assessed_at=FIXED_NOW,
                updated_at=FIXED_NOW,
            )
        )
        db.commit()

    with Session(planner_engine) as db:
        result = generate_revision_plan(db, user_id, now=FIXED_NOW)

    assert result.total_tasks == 1
    assert result.tasks[0].lecture_id == lecture_id
    assert result.tasks[0].task_type == "review_flashcards_overdue"


def test_only_authenticated_user_records_are_used(
    planner_engine: Engine,
) -> None:
    owner = _create_user(planner_engine, "planner-owner@example.edu")
    other = _create_user(planner_engine, "planner-other@example.edu")
    owner_subject = _create_subject(planner_engine, owner, "Owner subject")
    other_subject = _create_subject(planner_engine, other, "Other subject")
    owner_lecture = _create_lecture(
        planner_engine,
        owner_subject,
        "Owner lecture",
    )
    other_lecture = _create_lecture(
        planner_engine,
        other_subject,
        "Other secret lecture",
    )
    _add_topic(
        planner_engine,
        user_id=owner,
        subject_id=owner_subject,
        lecture_id=owner_lecture,
    )
    _add_topic(
        planner_engine,
        user_id=other,
        subject_id=other_subject,
        lecture_id=other_lecture,
    )
    _add_flashcard(
        planner_engine,
        user_id=owner,
        lecture_id=owner_lecture,
        due_at=FIXED_NOW - timedelta(days=1),
    )
    _add_flashcard(
        planner_engine,
        user_id=other,
        lecture_id=other_lecture,
        due_at=FIXED_NOW - timedelta(days=1),
    )
    _add_flashcard(
        planner_engine,
        user_id=other,
        lecture_id=owner_lecture,
        due_at=FIXED_NOW - timedelta(days=1),
    )

    with Session(planner_engine) as db:
        result = generate_revision_plan(db, owner, now=FIXED_NOW)

    assert result.total_tasks == 2
    assert {task.lecture_id for task in result.tasks} == {owner_lecture}
    assert {task.topic_key for task in result.tasks} == {
        lecture_topic_key(owner_lecture),
        None,
    }
    assert "Other secret lecture" not in str(result.tasks)
    with Session(planner_engine) as db:
        plans = list(db.scalars(select(RevisionPlan)))
    assert len(plans) == 1
    assert plans[0].user_id == owner


def test_filters_are_owner_scoped_and_limit_generated_tasks(
    planner_engine: Engine,
) -> None:
    owner = _create_user(planner_engine, "planner-filter-owner@example.edu")
    other = _create_user(planner_engine, "planner-filter-other@example.edu")
    subject_a = _create_subject(planner_engine, owner, "Subject A")
    subject_b = _create_subject(planner_engine, owner, "Subject B")
    lecture_a = _create_lecture(planner_engine, subject_a, "Lecture A")
    lecture_b = _create_lecture(planner_engine, subject_b, "Lecture B")
    other_subject = _create_subject(planner_engine, other, "Other")
    other_lecture = _create_lecture(
        planner_engine,
        other_subject,
        "Other lecture",
    )
    for subject_id, lecture_id in (
        (subject_a, lecture_a),
        (subject_b, lecture_b),
    ):
        _add_topic(
            planner_engine,
            user_id=owner,
            subject_id=subject_id,
            lecture_id=lecture_id,
        )
        _add_flashcard(
            planner_engine,
            user_id=owner,
            lecture_id=lecture_id,
            due_at=FIXED_NOW - timedelta(days=1),
        )

    rejected_filters = [
        {"subject_id": other_subject},
        {"lecture_id": other_lecture},
        {"subject_id": uuid4()},
        {"lecture_id": uuid4()},
        {"subject_id": subject_a, "lecture_id": lecture_b},
    ]
    for filters in rejected_filters:
        with Session(planner_engine) as db:
            with pytest.raises(RevisionPlannerScopeNotFound):
                generate_revision_plan(db, owner, now=FIXED_NOW, **filters)
    assert _plan_count(planner_engine) == 0
    assert _task_count(planner_engine) == 0

    with Session(planner_engine) as db:
        by_subject = generate_revision_plan(
            db,
            owner,
            now=FIXED_NOW,
            subject_id=subject_a,
        )
    assert by_subject.subject_id == subject_a
    assert by_subject.total_tasks == 2
    assert {task.lecture_id for task in by_subject.tasks} == {lecture_a}

    with Session(planner_engine) as db:
        by_lecture = generate_revision_plan(
            db,
            owner,
            now=FIXED_NOW,
            lecture_id=lecture_b,
        )
    assert by_lecture.subject_id == subject_b
    assert by_lecture.total_tasks == 2
    assert {task.lecture_id for task in by_lecture.tasks} == {lecture_b}
    assert by_lecture.plan_id != by_subject.plan_id


def test_empty_history_creates_valid_plan_without_running_detection(
    planner_engine: Engine,
) -> None:
    user_id = _create_user(planner_engine, "planner-empty@example.edu")
    subject_id = _create_subject(planner_engine, user_id, "Biology")
    lecture_id = _create_lecture(planner_engine, subject_id, "Cell structure")
    _add_weak_quiz_evidence(
        planner_engine,
        user_id=user_id,
        lecture_id=lecture_id,
    )

    with Session(planner_engine) as db:
        first = generate_revision_plan(db, user_id, now=FIXED_NOW)
        second = generate_revision_plan(db, user_id, now=FIXED_NOW)

    assert first.tasks == []
    assert first.total_tasks == 0
    assert first.created_tasks == 0
    assert first.pending_tasks == 0
    assert first.completed_tasks == 0
    assert first.start_date == FIXED_NOW.date()
    assert first.end_date == date(2027, 1, 2)
    assert second.plan_id == first.plan_id
    assert _plan_count(planner_engine) == 1
    assert _task_count(planner_engine) == 0
    with Session(planner_engine) as db:
        assert (
            db.scalar(
                select(func.count()).select_from(TopicPerformance)
            )
            == 0
        )


def test_repeated_generation_is_idempotent(
    planner_engine: Engine,
) -> None:
    user_id = _create_user(planner_engine, "planner-idempotent@example.edu")
    subject_id = _create_subject(planner_engine, user_id, "Biology")
    lecture_id = _create_lecture(planner_engine, subject_id, "Cell structure")
    _add_topic(
        planner_engine,
        user_id=user_id,
        subject_id=subject_id,
        lecture_id=lecture_id,
    )
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=lecture_id,
        due_at=FIXED_NOW - timedelta(days=1),
    )

    with Session(planner_engine) as db:
        first = generate_revision_plan(db, user_id, now=FIXED_NOW)
    with Session(planner_engine) as db:
        second = generate_revision_plan(db, user_id, now=FIXED_NOW)

    assert first.plan_id == second.plan_id
    assert first.created_tasks == 2
    assert second.created_tasks == 0
    assert first.total_tasks == second.total_tasks == 2
    assert [task.id for task in first.tasks] == [
        task.id for task in second.tasks
    ]
    assert _plan_count(planner_engine) == 1
    assert _task_count(planner_engine) == 2


def test_regeneration_preserves_completed_status(
    planner_engine: Engine,
) -> None:
    user_id = _create_user(planner_engine, "planner-complete@example.edu")
    subject_id = _create_subject(planner_engine, user_id, "Biology")
    lecture_one = _create_lecture(planner_engine, subject_id, "Lecture one")
    topic_one = _add_topic(
        planner_engine,
        user_id=user_id,
        subject_id=subject_id,
        lecture_id=lecture_one,
    )
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=lecture_one,
        due_at=FIXED_NOW - timedelta(days=1),
    )
    with Session(planner_engine) as db:
        first = generate_revision_plan(db, user_id, now=FIXED_NOW)
    topic_task = next(
        task
        for task in first.tasks
        if task.task_type == "review_weak_topic"
    )
    completed_at = FIXED_NOW + timedelta(hours=1)
    with Session(planner_engine) as db:
        row = db.get(RevisionTask, topic_task.id)
        row.status = "completed"
        row.completed_at = completed_at
        row.title = "My completed topic revision"
        db.commit()

    lecture_two = _create_lecture(planner_engine, subject_id, "Lecture two")
    _add_topic(
        planner_engine,
        user_id=user_id,
        subject_id=subject_id,
        lecture_id=lecture_two,
    )
    with Session(planner_engine) as db:
        second = generate_revision_plan(
            db,
            user_id,
            now=FIXED_NOW + timedelta(minutes=5),
        )

    assert second.plan_id == first.plan_id
    assert second.created_tasks == 1
    assert second.total_tasks == 3
    assert second.completed_tasks == 1
    assert second.pending_tasks == 2
    preserved = next(
        task for task in second.tasks if task.id == topic_task.id
    )
    assert preserved.status == "completed"
    assert preserved.completed_at == completed_at
    assert preserved.title == "My completed topic revision"
    with Session(planner_engine) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(RevisionTask)
                .where(
                    RevisionTask.topic_performance_id == topic_one,
                    RevisionTask.lecture_id == lecture_one,
                )
            )
            == 1
        )


def test_scheduling_is_deterministic_for_same_input_and_time(
    planner_engine: Engine,
) -> None:
    user_id = _create_user(planner_engine, "planner-det@example.edu")
    subject_id = _create_subject(planner_engine, user_id, "Biology")
    lecture_a = _create_lecture(planner_engine, subject_id, "Topic A")
    lecture_b = _create_lecture(planner_engine, subject_id, "Topic B")
    _add_topic(
        planner_engine,
        user_id=user_id,
        subject_id=subject_id,
        lecture_id=lecture_a,
        mastery_score="0.400",
    )
    _add_topic(
        planner_engine,
        user_id=user_id,
        subject_id=subject_id,
        lecture_id=lecture_b,
        mastery_score="0.600",
    )
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=lecture_a,
        due_at=FIXED_NOW + timedelta(days=3),
    )

    def signature(result: object) -> tuple[object, ...]:
        return (
            result.start_date,
            result.end_date,
            result.total_tasks,
            result.created_tasks,
            result.pending_tasks,
            result.completed_tasks,
            [
                (
                    task.task_type,
                    task.priority,
                    task.scheduled_for,
                    task.title,
                    task.description,
                    task.status,
                    task.lecture_id,
                    task.lecture_title,
                    task.topic_key,
                )
                for task in result.tasks
            ],
        )

    with Session(planner_engine) as db:
        first = generate_revision_plan(db, user_id, now=FIXED_NOW)
    with Session(planner_engine) as db:
        plan = db.get(RevisionPlan, first.plan_id)
        plan.status = "archived"
        db.commit()
    with Session(planner_engine) as db:
        second = generate_revision_plan(db, user_id, now=FIXED_NOW)

    assert first.plan_id != second.plan_id
    assert signature(first) == signature(second)


def test_user_timezone_controls_calendar_dates(
    planner_engine: Engine,
) -> None:
    user_id = _create_user(
        planner_engine,
        "planner-tz@example.edu",
        timezone_name="Asia/Kolkata",
    )
    subject_id = _create_subject(planner_engine, user_id, "Biology")
    weak_lecture = _create_lecture(planner_engine, subject_id, "Weak")
    overdue_lecture = _create_lecture(planner_engine, subject_id, "Overdue")
    soon_lecture = _create_lecture(planner_engine, subject_id, "Soon")
    later_lecture = _create_lecture(planner_engine, subject_id, "Later")
    excluded_lecture = _create_lecture(
        planner_engine,
        subject_id,
        "Excluded",
    )
    _add_topic(
        planner_engine,
        user_id=user_id,
        subject_id=subject_id,
        lecture_id=weak_lecture,
    )
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=overdue_lecture,
        due_at=datetime(2026, 12, 27, 19, 0, tzinfo=timezone.utc),
    )
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=soon_lecture,
        due_at=datetime(2026, 12, 27, 21, 0, tzinfo=timezone.utc),
    )
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=later_lecture,
        due_at=datetime(2026, 12, 29, 20, 0, tzinfo=timezone.utc),
    )
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=excluded_lecture,
        due_at=datetime(2027, 1, 3, 18, 35, tzinfo=timezone.utc),
    )
    now_utc = datetime(2026, 12, 27, 20, 0, tzinfo=timezone.utc)

    with Session(planner_engine) as db:
        result = generate_revision_plan(db, user_id, now=now_utc)

    local_start = date(2026, 12, 28)
    assert result.start_date == local_start
    assert result.end_date == date(2027, 1, 3)
    assert result.total_tasks == 4
    by_lecture = {task.lecture_id: task for task in result.tasks}
    assert excluded_lecture not in by_lecture
    assert by_lecture[weak_lecture].scheduled_for == local_start
    assert by_lecture[overdue_lecture].scheduled_for == local_start
    assert by_lecture[overdue_lecture].task_type == "review_flashcards_overdue"
    assert by_lecture[soon_lecture].scheduled_for == local_start
    assert by_lecture[soon_lecture].task_type == "review_flashcards_upcoming"
    assert by_lecture[later_lecture].scheduled_for == date(2026, 12, 30)

    with Session(planner_engine) as db:
        with pytest.raises(RevisionPlannerRequestError):
            generate_revision_plan(
                db,
                user_id,
                now=datetime(2026, 12, 27, 10, 0),
            )
    with Session(planner_engine) as db:
        assert (
            db.scalar(select(func.count()).select_from(RevisionTask)) == 4
        )


def test_horizon_and_input_bounds_are_enforced(
    planner_engine: Engine,
) -> None:
    user_id = _create_user(planner_engine, "planner-bounds@example.edu")
    for invalid in (0, -1, MAX_PLANNING_HORIZON_DAYS + 1, True, "7"):
        with Session(planner_engine) as db:
            with pytest.raises(RevisionPlannerRequestError):
                generate_revision_plan(
                    db,
                    user_id,
                    now=FIXED_NOW,
                    horizon_days=invalid,
                )
    assert _plan_count(planner_engine) == 0

    with Session(planner_engine) as db:
        one_day = generate_revision_plan(
            db,
            user_id,
            now=FIXED_NOW,
            horizon_days=1,
        )
    assert one_day.start_date == one_day.end_date == FIXED_NOW.date()
    with Session(planner_engine) as db:
        max_days = generate_revision_plan(
            db,
            user_id,
            now=FIXED_NOW,
            horizon_days=MAX_PLANNING_HORIZON_DAYS,
        )
    assert max_days.end_date == FIXED_NOW.date() + timedelta(days=29)


def test_persistence_failure_rolls_back_all_planner_writes(
    planner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id = _create_user(planner_engine, "planner-rollback@example.edu")
    subject_id = _create_subject(planner_engine, user_id, "Biology")
    lecture_one = _create_lecture(planner_engine, subject_id, "Lecture one")
    _add_topic(
        planner_engine,
        user_id=user_id,
        subject_id=subject_id,
        lecture_id=lecture_one,
    )
    _add_flashcard(
        planner_engine,
        user_id=user_id,
        lecture_id=lecture_one,
        due_at=FIXED_NOW - timedelta(days=1),
    )

    def fail_commit() -> None:
        raise SQLAlchemyError("simulated commit failure")

    with Session(planner_engine) as db:
        monkeypatch.setattr(db, "commit", fail_commit)
        with pytest.raises(RevisionPlannerPersistenceError):
            generate_revision_plan(db, user_id, now=FIXED_NOW)
    assert _plan_count(planner_engine) == 0
    assert _task_count(planner_engine) == 0

    with Session(planner_engine) as db:
        created = generate_revision_plan(db, user_id, now=FIXED_NOW)
    task_id = created.tasks[0].id
    with Session(planner_engine) as db:
        row = db.get(RevisionTask, task_id)
        row.status = "completed"
        row.completed_at = FIXED_NOW
        db.commit()
    lecture_two = _create_lecture(planner_engine, subject_id, "Lecture two")
    _add_topic(
        planner_engine,
        user_id=user_id,
        subject_id=subject_id,
        lecture_id=lecture_two,
    )
    with Session(planner_engine) as db:
        monkeypatch.setattr(db, "commit", fail_commit)
        with pytest.raises(RevisionPlannerPersistenceError):
            generate_revision_plan(
                db,
                user_id,
                now=FIXED_NOW + timedelta(minutes=5),
            )

    with Session(planner_engine) as db:
        plans = list(db.scalars(select(RevisionPlan)))
        tasks = list(db.scalars(select(RevisionTask)))
    assert len(plans) == 1
    assert len(tasks) == 2
    preserved = next(task for task in tasks if task.id == task_id)
    assert preserved.status == "completed"
    assert preserved.completed_at == FIXED_NOW


def test_existing_task_user_edits_are_preserved(
    planner_engine: Engine,
) -> None:
    user_id = _create_user(planner_engine, "planner-edits@example.edu")
    subject_id = _create_subject(planner_engine, user_id, "Biology")
    lecture_id = _create_lecture(planner_engine, subject_id, "Cell structure")
    _add_topic(
        planner_engine,
        user_id=user_id,
        subject_id=subject_id,
        lecture_id=lecture_id,
    )
    with Session(planner_engine) as db:
        first = generate_revision_plan(db, user_id, now=FIXED_NOW)
    task_id = first.tasks[0].id
    edited_date = FIXED_NOW.date() + timedelta(days=3)
    with Session(planner_engine) as db:
        row = db.get(RevisionTask, task_id)
        row.title = "User edited title"
        row.scheduled_for = edited_date
        row.position = 7
        db.commit()

    with Session(planner_engine) as db:
        second = generate_revision_plan(
            db,
            user_id,
            now=FIXED_NOW + timedelta(minutes=10),
        )

    assert second.plan_id == first.plan_id
    assert second.created_tasks == 0
    assert second.total_tasks == 1
    task = second.tasks[0]
    assert task.id == task_id
    assert task.title == "User edited title"
    assert task.scheduled_for == edited_date
    with Session(planner_engine) as db:
        row = db.get(RevisionTask, task_id)
        assert row.title == "User edited title"
        assert row.scheduled_for == edited_date
        assert row.position == 7
        assert row.status == "pending"
