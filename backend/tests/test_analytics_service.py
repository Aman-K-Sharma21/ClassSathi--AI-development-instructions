from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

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
    AnalyticsRequestError,
    AnalyticsScopeNotFound,
    get_learning_analytics,
)

FIXED_NOW = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)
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


def _create_user(
    engine: Engine,
    email: str | None = None,
    timezone_name: str = "UTC",
) -> UUID:
    with Session(engine) as db:
        user = User(
            email=email or f"analytics-{uuid4()}@example.edu",
            password_hash="unused-test-password-hash",
            display_name="Analytics test user",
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


def _create_lecture(
    engine: Engine,
    subject_id: UUID,
    title: str = "Lecture",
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


def _add_quiz(
    engine: Engine,
    *,
    user_id: UUID,
    lecture_id: UUID | None,
    question_count: int = 2,
) -> tuple[UUID, list[UUID]]:
    with Session(engine) as db:
        quiz = Quiz(
            user_id=user_id,
            lecture_id=lecture_id,
            title="Analytics quiz",
            status="ready",
            generation_version=1,
        )
        db.add(quiz)
        db.flush()
        question_ids: list[UUID] = []
        for position in range(question_count):
            question = Question(
                quiz_id=quiz.id,
                position=position,
                question_type="multiple_choice",
                prompt=f"Question {position}",
                options=["A", "B"],
                correct_answer={"option": "A"},
            )
            db.add(question)
            db.flush()
            question_ids.append(question.id)
        db.commit()
        return quiz.id, question_ids


def _add_attempt(
    engine: Engine,
    *,
    quiz_id: UUID,
    user_id: UUID,
    status: str = "submitted",
    started_at: datetime = FIXED_NOW,
    submitted_at: datetime | None = None,
    score: Decimal | None = None,
    correct_count: int | None = None,
    question_count: int | None = None,
    answers: list[tuple[UUID, bool | None]] | tuple[()] = (),
) -> UUID:
    with Session(engine) as db:
        attempt = QuizAttempt(
            quiz_id=quiz_id,
            user_id=user_id,
            status=status,
            started_at=started_at,
            submitted_at=submitted_at,
            score=score,
            correct_count=correct_count,
            question_count=question_count,
        )
        db.add(attempt)
        db.flush()
        for question_id, is_correct in answers:
            db.add(
                QuizAnswer(
                    attempt_id=attempt.id,
                    question_id=question_id,
                    answer={"option": "A"},
                    is_correct=is_correct,
                    points_awarded=(
                        Decimal("1.00")
                        if is_correct is True
                        else Decimal("0.00")
                        if is_correct is False
                        else None
                    ),
                    answered_at=submitted_at or started_at,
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
) -> UUID:
    with Session(engine) as db:
        card = Flashcard(
            user_id=user_id,
            lecture_id=lecture_id,
            front="Front",
            back="Back",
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
            title=f"Plan {uuid4()}",
            start_date=date(2026, 12, 20),
            end_date=date(2027, 1, 10),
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
            title=f"Task {uuid4()}",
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
    mastery_score: str,
    evidence_count: int,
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
            last_assessed_at=FIXED_NOW,
            updated_at=FIXED_NOW,
        )
        db.add(row)
        db.commit()
        return row.id


def _analytics(engine: Engine, user_id: UUID, **kwargs: object) -> object:
    with Session(engine) as db:
        return get_learning_analytics(db, user_id, **kwargs)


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


def test_quiz_metrics_only_count_submitted_graded_attempts_in_period(
    auth_engine: Engine,
) -> None:
    owner = _create_user(auth_engine)
    subject = _create_subject(auth_engine, owner, "Biology")
    lecture = _create_lecture(auth_engine, subject)
    quiz, questions = _add_quiz(
        auth_engine,
        user_id=owner,
        lecture_id=lecture,
        question_count=2,
    )
    q1, q2 = questions
    _add_attempt(
        auth_engine,
        quiz_id=quiz,
        user_id=owner,
        started_at=datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc),
        submitted_at=datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc),
        score=Decimal("1.00"),
        correct_count=1,
        question_count=2,
        answers=[(q1, True), (q2, False)],
    )
    _add_attempt(
        auth_engine,
        quiz_id=quiz,
        user_id=owner,
        started_at=datetime(2026, 12, 21, 11, 0, tzinfo=timezone.utc),
        submitted_at=datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc),
        score=Decimal("1.00"),
        correct_count=1,
        question_count=1,
        answers=[(q1, True)],
    )
    _add_attempt(
        auth_engine,
        quiz_id=quiz,
        user_id=owner,
        started_at=datetime(2026, 12, 22, 11, 0, tzinfo=timezone.utc),
        submitted_at=datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc),
        question_count=2,
        answers=[(q1, None)],
    )
    _add_attempt(
        auth_engine,
        quiz_id=quiz,
        user_id=owner,
        status="in_progress",
        started_at=datetime(2026, 12, 23, 11, 0, tzinfo=timezone.utc),
        submitted_at=None,
        question_count=2,
        answers=[(q1, True)],
    )
    _add_attempt(
        auth_engine,
        quiz_id=quiz,
        user_id=owner,
        status="expired",
        started_at=datetime(2026, 12, 24, 11, 0, tzinfo=timezone.utc),
        submitted_at=datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc),
        score=Decimal("1.00"),
        correct_count=1,
        question_count=1,
        answers=[(q1, True)],
    )
    _add_attempt(
        auth_engine,
        quiz_id=quiz,
        user_id=owner,
        started_at=datetime(2026, 11, 27, 23, 0, tzinfo=timezone.utc),
        submitted_at=datetime(2026, 11, 27, 23, 59, tzinfo=timezone.utc),
        score=Decimal("1.00"),
        correct_count=1,
        question_count=1,
        answers=[(q1, True)],
    )

    result = _analytics(auth_engine, owner, now=FIXED_NOW)
    summary = result.overall.quizzes
    assert summary.submitted_attempts == 3
    assert summary.graded_questions == 3
    assert summary.correct_answers == 2
    assert summary.accuracy_percentage == 66.67
    assert summary.average_quiz_percentage == 75.0

    subject_row = result.subjects[0]
    assert subject_row.quizzes == summary

    short_result = _analytics(
        auth_engine,
        owner,
        period_days=7,
        now=FIXED_NOW,
    )
    short_summary = short_result.overall.quizzes
    assert short_summary.submitted_attempts == 2
    assert short_summary.graded_questions == 1
    assert short_summary.correct_answers == 1
    assert short_summary.accuracy_percentage == 100.0
    assert short_summary.average_quiz_percentage == 100.0


def test_flashcard_reviews_ratings_distinct_and_due_counts(
    auth_engine: Engine,
) -> None:
    owner = _create_user(auth_engine)
    subject = _create_subject(auth_engine, owner, "Biology")
    lecture = _create_lecture(auth_engine, subject)
    card_one = _add_flashcard(
        auth_engine,
        user_id=owner,
        lecture_id=lecture,
        due_at=datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc),
    )
    card_two = _add_flashcard(
        auth_engine,
        user_id=owner,
        lecture_id=lecture,
        due_at=datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc),
    )
    card_three = _add_flashcard(
        auth_engine,
        user_id=owner,
        lecture_id=lecture,
        due_at=datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc),
    )
    card_four = _add_flashcard(
        auth_engine,
        user_id=owner,
        lecture_id=lecture,
        due_at=datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc),
    )
    unattributed = _add_flashcard(
        auth_engine,
        user_id=owner,
        lecture_id=None,
        due_at=datetime(2026, 12, 26, 8, 0, tzinfo=timezone.utc),
    )
    _add_review(
        auth_engine,
        user_id=owner,
        flashcard_id=card_one,
        rating="good",
        reviewed_at=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
    )
    _add_review(
        auth_engine,
        user_id=owner,
        flashcard_id=card_one,
        rating="easy",
        reviewed_at=datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc),
    )
    _add_review(
        auth_engine,
        user_id=owner,
        flashcard_id=card_two,
        rating="hard",
        reviewed_at=datetime(2026, 11, 27, 23, 59, tzinfo=timezone.utc),
    )
    _add_review(
        auth_engine,
        user_id=owner,
        flashcard_id=card_three,
        rating="again",
        reviewed_at=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
    )
    _add_review(
        auth_engine,
        user_id=owner,
        flashcard_id=unattributed,
        rating="good",
        reviewed_at=datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc),
    )

    other = _create_user(auth_engine)
    other_card = _add_flashcard(
        auth_engine,
        user_id=other,
        lecture_id=None,
        due_at=datetime(2026, 12, 26, 8, 0, tzinfo=timezone.utc),
    )
    _add_review(
        auth_engine,
        user_id=other,
        flashcard_id=other_card,
        rating="good",
        reviewed_at=datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc),
    )

    result = _analytics(auth_engine, owner, now=FIXED_NOW)
    summary = result.overall.flashcards
    assert summary.total_reviews == 4
    assert summary.rating_counts == {
        "again": 1,
        "hard": 0,
        "good": 2,
        "easy": 1,
    }
    assert summary.distinct_reviewed_flashcards == 3
    assert summary.due_flashcards == 4
    assert summary.overdue_flashcards == 3

    subject_flashcards = result.subjects[0].flashcards
    assert subject_flashcards.total_reviews == 3
    assert subject_flashcards.rating_counts == {
        "again": 1,
        "hard": 0,
        "good": 1,
        "easy": 1,
    }
    assert subject_flashcards.distinct_reviewed_flashcards == 2
    assert subject_flashcards.due_flashcards == 3
    assert subject_flashcards.overdue_flashcards == 2


def test_revision_task_progress_and_subject_filtering(
    auth_engine: Engine,
) -> None:
    owner = _create_user(auth_engine)
    zoology = _create_subject(auth_engine, owner, "Zoology")
    empty = _create_subject(auth_engine, owner, "Empty")
    algebra = _create_subject(auth_engine, owner, "Algebra")

    zoology_plan = _add_plan(
        auth_engine,
        user_id=owner,
        subject_id=zoology,
    )
    _add_task(auth_engine, plan_id=zoology_plan, status="pending", position=0)
    _add_task(
        auth_engine,
        plan_id=zoology_plan,
        status="completed",
        position=1,
        completed_at=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
    )
    _add_task(auth_engine, plan_id=zoology_plan, status="skipped", position=2)
    algebra_plan = _add_plan(
        auth_engine,
        user_id=owner,
        subject_id=algebra,
    )
    _add_task(
        auth_engine,
        plan_id=algebra_plan,
        status="completed",
        position=0,
        completed_at=datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc),
    )
    account_plan = _add_plan(
        auth_engine,
        user_id=owner,
        subject_id=None,
    )
    _add_task(auth_engine, plan_id=account_plan, status="pending", position=0)
    _add_task(auth_engine, plan_id=account_plan, status="pending", position=1)

    other = _create_user(auth_engine)
    other_subject = _create_subject(auth_engine, other, "Other")
    other_plan = _add_plan(
        auth_engine,
        user_id=other,
        subject_id=other_subject,
    )
    _add_task(
        auth_engine,
        plan_id=other_plan,
        status="completed",
        position=0,
        completed_at=FIXED_NOW,
    )

    result = _analytics(auth_engine, owner, now=FIXED_NOW)
    revision = result.overall.revision
    assert revision.total_tasks == 6
    assert revision.completed_tasks == 2
    assert revision.pending_tasks == 3
    assert revision.skipped_tasks == 1
    assert revision.completion_percentage == 33.33
    assert [row.subject_name for row in result.subjects] == [
        "Algebra",
        "Empty",
        "Zoology",
    ]
    by_name = {row.subject_name: row for row in result.subjects}
    assert by_name["Algebra"].revision.total_tasks == 1
    assert by_name["Algebra"].revision.completion_percentage == 100.0
    assert by_name["Empty"].subject_id == empty
    assert by_name["Empty"].revision.total_tasks == 0
    assert by_name["Empty"].revision.completion_percentage is None
    assert by_name["Zoology"].revision.total_tasks == 3
    assert by_name["Zoology"].revision.completed_tasks == 1
    assert by_name["Zoology"].revision.pending_tasks == 1
    assert by_name["Zoology"].revision.skipped_tasks == 1
    assert by_name["Zoology"].revision.completion_percentage == 33.33

    filtered = _analytics(
        auth_engine,
        owner,
        subject_id=algebra,
        now=FIXED_NOW,
    )
    assert filtered.overall.revision.total_tasks == 1
    assert filtered.overall.revision.completed_tasks == 1
    assert [row.subject_id for row in filtered.subjects] == [algebra]
    completed_buckets = [
        day
        for day in filtered.activity_timeline
        if day.completed_revision_tasks
    ]
    assert len(completed_buckets) == 1
    assert completed_buckets[0].activity_date == date(2026, 12, 25)
    assert completed_buckets[0].completed_revision_tasks == 1


def test_learning_gap_distribution_uses_existing_records_without_detection(
    auth_engine: Engine,
) -> None:
    owner = _create_user(auth_engine)
    subject = _create_subject(auth_engine, owner, "Biology")
    _add_topic(
        auth_engine,
        user_id=owner,
        subject_id=subject,
        mastery_score="0.499",
        evidence_count=2,
    )
    _add_topic(
        auth_engine,
        user_id=owner,
        subject_id=subject,
        mastery_score="0.500",
        evidence_count=2,
    )
    _add_topic(
        auth_engine,
        user_id=owner,
        subject_id=subject,
        mastery_score="0.749",
        evidence_count=2,
    )
    _add_topic(
        auth_engine,
        user_id=owner,
        subject_id=subject,
        mastery_score="0.750",
        evidence_count=2,
    )
    _add_topic(
        auth_engine,
        user_id=owner,
        subject_id=subject,
        mastery_score="0.900",
        evidence_count=1,
    )
    _add_topic(
        auth_engine,
        user_id=owner,
        subject_id=None,
        mastery_score="0.400",
        evidence_count=3,
    )
    other = _create_user(auth_engine)
    other_subject = _create_subject(auth_engine, other, "Other")
    _add_topic(
        auth_engine,
        user_id=other,
        subject_id=other_subject,
        mastery_score="0.200",
        evidence_count=5,
    )
    before = _snapshot(auth_engine)

    result = _analytics(auth_engine, owner, now=FIXED_NOW)
    gaps = result.learning_gaps
    assert gaps.weak == 2
    assert gaps.developing == 2
    assert gaps.strong == 1
    assert gaps.insufficient_evidence == 1
    assert gaps.total_topics == 6
    subject_gaps = result.subjects[0].learning_gaps
    assert subject_gaps.weak == 1
    assert subject_gaps.developing == 2
    assert subject_gaps.strong == 1
    assert subject_gaps.insufficient_evidence == 1
    assert subject_gaps.total_topics == 5

    filtered = _analytics(
        auth_engine,
        owner,
        subject_id=subject,
        now=FIXED_NOW,
    )
    assert filtered.learning_gaps == subject_gaps
    assert filtered.overall.quizzes.submitted_attempts == 0
    assert _snapshot(auth_engine) == before


def test_subject_breakdown_and_filter_use_only_reliable_owned_links(
    auth_engine: Engine,
) -> None:
    owner = _create_user(auth_engine)
    biology = _create_subject(auth_engine, owner, "Biology")
    math = _create_subject(auth_engine, owner, "Math")
    biology_lecture = _create_lecture(auth_engine, biology, "Cells")
    math_lecture = _create_lecture(auth_engine, math, "Algebra")
    other = _create_user(auth_engine)
    other_subject = _create_subject(auth_engine, other, "Other")
    other_lecture = _create_lecture(auth_engine, other_subject, "Other")

    bio_quiz, bio_questions = _add_quiz(
        auth_engine,
        user_id=owner,
        lecture_id=biology_lecture,
        question_count=1,
    )
    _add_attempt(
        auth_engine,
        quiz_id=bio_quiz,
        user_id=owner,
        started_at=datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc),
        submitted_at=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
        score=Decimal("1.00"),
        correct_count=1,
        question_count=1,
        answers=[(bio_questions[0], True)],
    )
    math_quiz, math_questions = _add_quiz(
        auth_engine,
        user_id=owner,
        lecture_id=math_lecture,
        question_count=1,
    )
    _add_attempt(
        auth_engine,
        quiz_id=math_quiz,
        user_id=owner,
        started_at=datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc),
        submitted_at=datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc),
        score=Decimal("0.00"),
        correct_count=0,
        question_count=1,
        answers=[(math_questions[0], False)],
    )
    bio_card = _add_flashcard(
        auth_engine,
        user_id=owner,
        lecture_id=biology_lecture,
        due_at=FIXED_NOW + timedelta(days=1),
    )
    math_card = _add_flashcard(
        auth_engine,
        user_id=owner,
        lecture_id=math_lecture,
        due_at=FIXED_NOW + timedelta(days=1),
    )
    _add_review(
        auth_engine,
        user_id=owner,
        flashcard_id=bio_card,
        rating="good",
        reviewed_at=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
    )
    _add_review(
        auth_engine,
        user_id=owner,
        flashcard_id=math_card,
        rating="hard",
        reviewed_at=datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc),
    )
    bio_plan = _add_plan(auth_engine, user_id=owner, subject_id=biology)
    _add_task(
        auth_engine,
        plan_id=bio_plan,
        status="completed",
        completed_at=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
    )
    math_plan = _add_plan(auth_engine, user_id=owner, subject_id=math)
    _add_task(auth_engine, plan_id=math_plan, status="pending")
    _add_topic(
        auth_engine,
        user_id=owner,
        subject_id=biology,
        mastery_score="0.400",
        evidence_count=3,
    )
    _add_topic(
        auth_engine,
        user_id=owner,
        subject_id=math,
        mastery_score="0.800",
        evidence_count=3,
    )

    unattributed_quiz, unattributed_questions = _add_quiz(
        auth_engine,
        user_id=owner,
        lecture_id=None,
        question_count=1,
    )
    _add_attempt(
        auth_engine,
        quiz_id=unattributed_quiz,
        user_id=owner,
        started_at=datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc),
        submitted_at=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
        score=Decimal("1.00"),
        correct_count=1,
        question_count=1,
        answers=[(unattributed_questions[0], True)],
    )
    unattributed_card = _add_flashcard(
        auth_engine,
        user_id=owner,
        lecture_id=None,
        due_at=FIXED_NOW + timedelta(days=1),
    )
    _add_review(
        auth_engine,
        user_id=owner,
        flashcard_id=unattributed_card,
        rating="easy",
        reviewed_at=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
    )
    unattributed_plan = _add_plan(
        auth_engine,
        user_id=owner,
        subject_id=None,
    )
    _add_task(auth_engine, plan_id=unattributed_plan, status="pending")
    _add_topic(
        auth_engine,
        user_id=owner,
        subject_id=None,
        mastery_score="0.300",
        evidence_count=3,
    )

    foreign_quiz, foreign_questions = _add_quiz(
        auth_engine,
        user_id=owner,
        lecture_id=other_lecture,
        question_count=1,
    )
    _add_attempt(
        auth_engine,
        quiz_id=foreign_quiz,
        user_id=owner,
        started_at=datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc),
        submitted_at=datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc),
        score=Decimal("1.00"),
        correct_count=1,
        question_count=1,
        answers=[(foreign_questions[0], True)],
    )
    foreign_card = _add_flashcard(
        auth_engine,
        user_id=owner,
        lecture_id=other_lecture,
        due_at=FIXED_NOW + timedelta(days=1),
    )
    _add_review(
        auth_engine,
        user_id=owner,
        flashcard_id=foreign_card,
        rating="good",
        reviewed_at=datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc),
    )
    foreign_plan = _add_plan(
        auth_engine,
        user_id=owner,
        subject_id=other_subject,
    )
    _add_task(auth_engine, plan_id=foreign_plan, status="pending")
    _add_topic(
        auth_engine,
        user_id=owner,
        subject_id=other_subject,
        mastery_score="0.200",
        evidence_count=3,
    )

    before = _snapshot(auth_engine)
    result = _analytics(auth_engine, owner, now=FIXED_NOW)
    assert [row.subject_name for row in result.subjects] == ["Biology", "Math"]
    biology_row, math_row = result.subjects
    assert biology_row.quizzes.submitted_attempts == 1
    assert biology_row.quizzes.accuracy_percentage == 100.0
    assert biology_row.quizzes.average_quiz_percentage == 100.0
    assert biology_row.flashcards.total_reviews == 1
    assert biology_row.flashcards.rating_counts == {
        "again": 0,
        "hard": 0,
        "good": 1,
        "easy": 0,
    }
    assert biology_row.flashcards.distinct_reviewed_flashcards == 1
    assert biology_row.revision.total_tasks == 1
    assert biology_row.revision.completed_tasks == 1
    assert biology_row.revision.completion_percentage == 100.0
    assert biology_row.learning_gaps.weak == 1
    assert biology_row.learning_gaps.total_topics == 1

    assert math_row.quizzes.submitted_attempts == 1
    assert math_row.quizzes.graded_questions == 1
    assert math_row.quizzes.correct_answers == 0
    assert math_row.quizzes.accuracy_percentage == 0.0
    assert math_row.quizzes.average_quiz_percentage == 0.0
    assert math_row.flashcards.total_reviews == 1
    assert math_row.flashcards.rating_counts["hard"] == 1
    assert math_row.revision.total_tasks == 1
    assert math_row.revision.pending_tasks == 1
    assert math_row.revision.completion_percentage == 0.0
    assert math_row.learning_gaps.strong == 1
    assert math_row.learning_gaps.total_topics == 1

    overall = result.overall
    assert overall.quizzes.submitted_attempts == 4
    assert overall.quizzes.graded_questions == 4
    assert overall.quizzes.correct_answers == 3
    assert overall.quizzes.accuracy_percentage == 75.0
    assert overall.quizzes.average_quiz_percentage == 75.0
    assert overall.flashcards.total_reviews == 4
    assert overall.flashcards.rating_counts == {
        "again": 0,
        "hard": 1,
        "good": 2,
        "easy": 1,
    }
    assert overall.flashcards.distinct_reviewed_flashcards == 4
    assert overall.revision.total_tasks == 4
    assert overall.revision.completed_tasks == 1
    assert overall.revision.pending_tasks == 3
    assert overall.revision.completion_percentage == 25.0
    assert result.learning_gaps.weak == 3
    assert result.learning_gaps.strong == 1
    assert result.learning_gaps.total_topics == 4

    filtered = _analytics(
        auth_engine,
        owner,
        subject_id=biology,
        now=FIXED_NOW,
    )
    assert [row.subject_id for row in filtered.subjects] == [biology]
    assert filtered.overall.quizzes.submitted_attempts == 1
    assert filtered.overall.flashcards.total_reviews == 1
    assert filtered.overall.revision.total_tasks == 1
    assert filtered.learning_gaps.total_topics == 1
    active_days = [
        day for day in filtered.activity_timeline if day.total_events
    ]
    assert len(active_days) == 1
    assert active_days[0].activity_date == date(2026, 12, 20)
    assert active_days[0].quiz_attempts == 1
    assert active_days[0].flashcard_reviews == 1
    assert active_days[0].completed_revision_tasks == 1

    for invalid_subject in (other_subject, uuid4()):
        with pytest.raises(AnalyticsScopeNotFound):
            _analytics(
                auth_engine,
                owner,
                subject_id=invalid_subject,
                now=FIXED_NOW,
            )
    assert _snapshot(auth_engine) == before


def test_timezone_period_boundaries_and_daily_timeline(
    auth_engine: Engine,
) -> None:
    now = datetime(2026, 12, 27, 23, 30, tzinfo=timezone.utc)
    owner = _create_user(auth_engine, timezone_name="Asia/Kolkata")
    subject = _create_subject(auth_engine, owner, "Biology")
    lecture = _create_lecture(auth_engine, subject)
    quiz, questions = _add_quiz(
        auth_engine,
        user_id=owner,
        lecture_id=lecture,
        question_count=1,
    )
    question = questions[0]
    _add_attempt(
        auth_engine,
        quiz_id=quiz,
        user_id=owner,
        started_at=datetime(
            2026, 12, 21, 18, 20, tzinfo=timezone.utc
        ),
        submitted_at=datetime(
            2026, 12, 21, 18, 30, tzinfo=timezone.utc
        ),
        score=Decimal("1.00"),
        correct_count=1,
        question_count=1,
        answers=[(question, True)],
    )
    _add_attempt(
        auth_engine,
        quiz_id=quiz,
        user_id=owner,
        started_at=datetime(
            2026, 12, 21, 18, 0, tzinfo=timezone.utc
        ),
        submitted_at=datetime(
            2026, 12, 21, 18, 29, 59, 999999, tzinfo=timezone.utc
        ),
        score=Decimal("1.00"),
        correct_count=1,
        question_count=1,
        answers=[(question, True)],
    )
    _add_attempt(
        auth_engine,
        quiz_id=quiz,
        user_id=owner,
        started_at=datetime(
            2026, 12, 28, 18, 0, tzinfo=timezone.utc
        ),
        submitted_at=datetime(
            2026, 12, 28, 18, 30, tzinfo=timezone.utc
        ),
        score=Decimal("1.00"),
        correct_count=1,
        question_count=1,
        answers=[(question, True)],
    )
    card = _add_flashcard(
        auth_engine,
        user_id=owner,
        lecture_id=lecture,
        due_at=now + timedelta(days=1),
    )
    _add_review(
        auth_engine,
        user_id=owner,
        flashcard_id=card,
        rating="good",
        reviewed_at=datetime(
            2026, 12, 22, 20, 0, tzinfo=timezone.utc
        ),
    )
    _add_review(
        auth_engine,
        user_id=owner,
        flashcard_id=card,
        rating="good",
        reviewed_at=datetime(
            2026, 12, 28, 18, 29, 59, 999999, tzinfo=timezone.utc
        ),
    )
    _add_review(
        auth_engine,
        user_id=owner,
        flashcard_id=card,
        rating="good",
        reviewed_at=datetime(
            2026, 12, 28, 18, 30, tzinfo=timezone.utc
        ),
    )
    plan = _add_plan(auth_engine, user_id=owner, subject_id=subject)
    _add_task(
        auth_engine,
        plan_id=plan,
        status="completed",
        position=0,
        completed_at=datetime(2026, 12, 25, 0, 0, tzinfo=timezone.utc),
    )
    _add_task(
        auth_engine,
        plan_id=plan,
        status="completed",
        position=1,
        completed_at=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
    )
    _add_task(
        auth_engine,
        plan_id=plan,
        status="completed",
        position=2,
        completed_at=datetime(
            2026, 12, 21, 18, 29, 59, tzinfo=timezone.utc
        ),
    )
    _add_task(auth_engine, plan_id=plan, status="pending", position=3)

    result = _analytics(
        auth_engine,
        owner,
        period_days=7,
        now=now,
    )
    assert result.period.period_days == 7
    assert result.period.start_date == date(2026, 12, 22)
    assert result.period.end_date == date(2026, 12, 28)
    assert result.period.start_at == datetime(
        2026, 12, 21, 18, 30, tzinfo=timezone.utc
    )
    assert result.period.end_at == datetime(
        2026, 12, 28, 18, 30, tzinfo=timezone.utc
    )
    assert result.period.timezone == "Asia/Kolkata"
    assert result.period.timezone_fallback is False

    timeline = result.activity_timeline
    assert [day.activity_date for day in timeline] == [
        date(2026, 12, 22) + timedelta(days=offset)
        for offset in range(7)
    ]
    counts = {
        day.activity_date: (
            day.quiz_attempts,
            day.flashcard_reviews,
            day.completed_revision_tasks,
            day.total_events,
        )
        for day in timeline
    }
    assert counts[date(2026, 12, 22)] == (1, 0, 0, 1)
    assert counts[date(2026, 12, 23)] == (0, 1, 1, 2)
    assert counts[date(2026, 12, 24)] == (0, 0, 0, 0)
    assert counts[date(2026, 12, 25)] == (0, 0, 1, 1)
    assert counts[date(2026, 12, 26)] == (0, 0, 0, 0)
    assert counts[date(2026, 12, 27)] == (0, 0, 0, 0)
    assert counts[date(2026, 12, 28)] == (0, 1, 0, 1)
    assert sum(day.total_events for day in timeline) == 5
    assert result.overall.quizzes.submitted_attempts == 1
    assert result.overall.flashcards.total_reviews == 2
    assert result.overall.revision.total_tasks == 4
    assert result.overall.revision.completed_tasks == 3
    assert result.overall.revision.completion_percentage == 75.0


def test_empty_dataset_invalid_timezone_fallback_and_determinism(
    auth_engine: Engine,
) -> None:
    owner = _create_user(auth_engine, timezone_name="Invalid/Timezone")
    _create_subject(auth_engine, owner, "Empty subject")
    before = _snapshot(auth_engine)

    result = _analytics(
        auth_engine,
        owner,
        period_days=7,
        now=FIXED_NOW,
    )
    assert result.period.start_date == date(2026, 12, 21)
    assert result.period.end_date == date(2026, 12, 27)
    assert result.period.start_at == datetime(
        2026, 12, 21, 0, 0, tzinfo=timezone.utc
    )
    assert result.period.end_at == datetime(
        2026, 12, 28, 0, 0, tzinfo=timezone.utc
    )
    assert result.period.timezone == "UTC"
    assert result.period.timezone_fallback is True
    assert result.overall.quizzes.submitted_attempts == 0
    assert result.overall.quizzes.graded_questions == 0
    assert result.overall.quizzes.correct_answers == 0
    assert result.overall.quizzes.accuracy_percentage is None
    assert result.overall.quizzes.average_quiz_percentage is None
    assert result.overall.flashcards.total_reviews == 0
    assert result.overall.flashcards.rating_counts == {
        "again": 0,
        "hard": 0,
        "good": 0,
        "easy": 0,
    }
    assert result.overall.flashcards.distinct_reviewed_flashcards == 0
    assert result.overall.flashcards.due_flashcards == 0
    assert result.overall.flashcards.overdue_flashcards == 0
    assert result.overall.revision.total_tasks == 0
    assert result.overall.revision.completion_percentage is None
    assert result.learning_gaps.total_topics == 0
    assert result.learning_gaps.weak == 0
    assert result.learning_gaps.developing == 0
    assert result.learning_gaps.strong == 0
    assert result.learning_gaps.insufficient_evidence == 0
    assert len(result.subjects) == 1
    subject = result.subjects[0]
    assert subject.subject_name == "Empty subject"
    assert subject.quizzes.accuracy_percentage is None
    assert subject.quizzes.average_quiz_percentage is None
    assert subject.flashcards.total_reviews == 0
    assert subject.revision.total_tasks == 0
    assert subject.revision.completion_percentage is None
    assert subject.learning_gaps.total_topics == 0
    assert len(result.activity_timeline) == 7
    assert all(day.total_events == 0 for day in result.activity_timeline)

    second = _analytics(
        auth_engine,
        owner,
        period_days=7,
        now=FIXED_NOW,
    )
    assert second == result
    assert _snapshot(auth_engine) == before

    for invalid_period in (0, 1, 14, 31, 91, True, "30", None):
        with pytest.raises(AnalyticsRequestError):
            _analytics(
                auth_engine,
                owner,
                period_days=invalid_period,  # type: ignore[arg-type]
                now=FIXED_NOW,
            )
    with pytest.raises(AnalyticsRequestError):
        _analytics(
            auth_engine,
            owner,
            now=datetime(2026, 12, 27, 10, 0),
        )


def test_cross_user_data_isolation_for_every_source_type(
    auth_engine: Engine,
) -> None:
    owner = _create_user(auth_engine)
    owner_subject = _create_subject(auth_engine, owner, "Owner subject")

    intruder = _create_user(auth_engine)
    intruder_subject = _create_subject(auth_engine, intruder, "Intruder")
    intruder_lecture = _create_lecture(auth_engine, intruder_subject)
    intruder_quiz, intruder_questions = _add_quiz(
        auth_engine,
        user_id=intruder,
        lecture_id=intruder_lecture,
        question_count=1,
    )
    _add_attempt(
        auth_engine,
        quiz_id=intruder_quiz,
        user_id=intruder,
        started_at=datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc),
        submitted_at=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
        score=Decimal("1.00"),
        correct_count=1,
        question_count=1,
        answers=[(intruder_questions[0], True)],
    )
    intruder_card = _add_flashcard(
        auth_engine,
        user_id=intruder,
        lecture_id=intruder_lecture,
        due_at=datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc),
    )
    _add_review(
        auth_engine,
        user_id=intruder,
        flashcard_id=intruder_card,
        rating="good",
        reviewed_at=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
    )
    intruder_plan = _add_plan(
        auth_engine,
        user_id=intruder,
        subject_id=intruder_subject,
    )
    _add_task(
        auth_engine,
        plan_id=intruder_plan,
        status="completed",
        completed_at=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
    )
    _add_topic(
        auth_engine,
        user_id=intruder,
        subject_id=intruder_subject,
        mastery_score="0.200",
        evidence_count=4,
    )

    intruder_result = _analytics(
        auth_engine,
        intruder,
        now=FIXED_NOW,
    )
    assert intruder_result.overall.quizzes.submitted_attempts == 1
    assert intruder_result.overall.flashcards.total_reviews == 1
    assert intruder_result.overall.revision.total_tasks == 1
    assert intruder_result.learning_gaps.weak == 1

    owner_result = _analytics(
        auth_engine,
        owner,
        now=FIXED_NOW,
    )
    assert owner_result.overall.quizzes.submitted_attempts == 0
    assert owner_result.overall.quizzes.graded_questions == 0
    assert owner_result.overall.quizzes.accuracy_percentage is None
    assert owner_result.overall.flashcards.total_reviews == 0
    assert owner_result.overall.flashcards.distinct_reviewed_flashcards == 0
    assert owner_result.overall.flashcards.due_flashcards == 0
    assert owner_result.overall.flashcards.overdue_flashcards == 0
    assert owner_result.overall.revision.total_tasks == 0
    assert owner_result.overall.revision.completion_percentage is None
    assert owner_result.learning_gaps.total_topics == 0
    assert [row.subject_id for row in owner_result.subjects] == [
        owner_subject
    ]
    assert all(day.total_events == 0 for day in owner_result.activity_timeline)
    with pytest.raises(AnalyticsScopeNotFound):
        _analytics(
            auth_engine,
            owner,
            subject_id=intruder_subject,
            now=FIXED_NOW,
        )
    with Session(auth_engine) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(FlashcardReview)
                .where(FlashcardReview.user_id == owner)
            )
            == 0
        )
