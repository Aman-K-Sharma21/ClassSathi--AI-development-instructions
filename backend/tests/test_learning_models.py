from collections.abc import Generator
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import Base, create_database_engine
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


@pytest.fixture
def learning_engine() -> Generator[Engine, None, None]:
    engine = create_database_engine(
        Settings(database_url="sqlite+pysqlite:///:memory:")
    )
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def create_owner_tree(session: Session) -> tuple[User, Subject, Lecture]:
    user = User(
        email=f"{uuid4()}@example.com",
        password_hash="test-hash",
        display_name="Student",
    )
    subject = Subject(name="Biology")
    lecture = Lecture(title="Cell structure")
    user.subjects.append(subject)
    subject.lectures.append(lecture)
    session.add(user)
    session.flush()
    return user, subject, lecture


def assert_integrity_error(engine: Engine, record: object) -> None:
    with Session(engine) as session:
        session.add(record)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_quiz_questions_answers_and_multiple_attempts(
    learning_engine: Engine,
) -> None:
    with Session(learning_engine) as session:
        user, _, lecture = create_owner_tree(session)
        quiz = Quiz(
            user=user,
            lecture=lecture,
            title="Cell review",
            status="ready",
            generation_version=1,
        )
        question = Question(
            position=0,
            question_type="multiple_choice",
            prompt="What is the basic unit of life?",
            options=["Cell", "Organ", "Tissue"],
            correct_answer={"option": "Cell"},
        )
        first_attempt = QuizAttempt(user=user, status="in_progress")
        second_attempt = QuizAttempt(user=user, status="submitted")
        answer = QuizAnswer(
            question=question,
            answer={"option": "Cell"},
            is_correct=True,
            points_awarded=Decimal("1.00"),
        )

        quiz.questions.append(question)
        quiz.attempts.extend([first_attempt, second_attempt])
        first_attempt.answers.append(answer)
        session.add(quiz)
        session.flush()

        assert quiz.user is user
        assert quiz.lecture is lecture
        assert question.quiz is quiz
        assert len(quiz.attempts) == 2
        assert answer.attempt is first_attempt
        assert answer.question is question
        assert answer in question.answers


def test_flashcard_review_history_and_owner_relationship(
    learning_engine: Engine,
) -> None:
    with Session(learning_engine) as session:
        user, _, lecture = create_owner_tree(session)
        now = datetime.now(timezone.utc)
        card = Flashcard(
            user=user,
            lecture=lecture,
            front="Define a cell.",
            back="The basic unit of life.",
            source_refs=[{"lecture_id": str(lecture.id)}],
        )
        card.reviews.extend(
            [
                FlashcardReview(
                    user=user,
                    idempotency_key=str(uuid4()),
                    rating="good",
                    interval_days_after=1,
                    due_at_after=now + timedelta(days=1),
                ),
                FlashcardReview(
                    user=user,
                    idempotency_key=str(uuid4()),
                    rating="easy",
                    interval_days_after=3,
                    due_at_after=now + timedelta(days=3),
                ),
            ]
        )
        session.add(card)
        session.flush()

        assert card.user is user
        assert card.lecture is lecture
        assert card.interval_days == 0
        assert card.ease_factor == Decimal("2.50")
        assert len(card.reviews) == 2
        assert card.reviews[0].flashcard is card
        assert card.reviews[0].reviewed_at.utcoffset() == timedelta(0)


def test_topic_performance_and_revision_plan_tasks(
    learning_engine: Engine,
) -> None:
    with Session(learning_engine) as session:
        user, subject, lecture = create_owner_tree(session)
        performance = TopicPerformance(
            user=user,
            subject=subject,
            scope_key=subject.id,
            topic_key="cell_structure",
            mastery_score=Decimal("0.725"),
            evidence_count=4,
            last_assessed_at=datetime.now(timezone.utc),
        )
        plan = RevisionPlan(
            user=user,
            subject=subject,
            title="Biology revision",
            start_date=date(2026, 12, 25),
            end_date=date(2027, 1, 5),
            target_date=date(2027, 1, 5),
            status="active",
        )
        task = RevisionTask(
            topic_performance=performance,
            lecture=lecture,
            title="Review cell notes",
            task_type="review_notes",
            scheduled_for=date(2026, 12, 26),
            status="pending",
            position=0,
        )
        plan.tasks.append(task)
        session.add_all([performance, plan])
        session.flush()

        assert performance.user is user
        assert performance.subject is subject
        assert plan.user is user
        assert plan.subject is subject
        assert task.revision_plan is plan
        assert task.topic_performance is performance
        assert task.lecture is lecture
        assert plan.tasks == [task]


def test_foreign_keys_reject_missing_learning_parents(
    learning_engine: Engine,
) -> None:
    assert_integrity_error(
        learning_engine,
        Quiz(
            user_id=uuid4(),
            title="Invalid owner",
            status="ready",
            generation_version=1,
        ),
    )
    assert_integrity_error(
        learning_engine,
        Question(
            quiz_id=uuid4(),
            position=0,
            prompt="Question",
            correct_answer="answer",
        ),
    )
    assert_integrity_error(
        learning_engine,
        QuizAttempt(
            quiz_id=uuid4(),
            user_id=uuid4(),
            status="in_progress",
        ),
    )
    assert_integrity_error(
        learning_engine,
        QuizAnswer(
            attempt_id=uuid4(),
            question_id=uuid4(),
            answer="answer",
            is_correct=False,
            points_awarded=Decimal("0.00"),
        ),
    )
    assert_integrity_error(
        learning_engine,
        Flashcard(user_id=uuid4(), front="Front", back="Back"),
    )
    assert_integrity_error(
        learning_engine,
        FlashcardReview(
            flashcard_id=uuid4(),
            user_id=uuid4(),
            idempotency_key=str(uuid4()),
            rating="good",
            interval_days_after=1,
            due_at_after=datetime.now(timezone.utc),
        ),
    )
    assert_integrity_error(
        learning_engine,
        TopicPerformance(
            user_id=uuid4(),
            subject_id=uuid4(),
            scope_key=uuid4(),
            topic_key="topic",
            mastery_score=Decimal("0.500"),
        ),
    )
    assert_integrity_error(
        learning_engine,
        RevisionPlan(
            user_id=uuid4(),
            title="Invalid owner",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 2),
            status="active",
        ),
    )
    assert_integrity_error(
        learning_engine,
        RevisionTask(
            revision_plan_id=uuid4(),
            title="Invalid plan",
            task_type="review_notes",
            scheduled_for=date(2026, 1, 1),
            status="pending",
            position=0,
        ),
    )


def test_unique_learning_constraints_reject_duplicates(
    learning_engine: Engine,
) -> None:
    with Session(learning_engine) as session:
        user, subject, lecture = create_owner_tree(session)
        quiz = Quiz(
            user=user,
            lecture=lecture,
            title="Cell review",
            status="ready",
            generation_version=1,
        )
        question = Question(
            position=0,
            prompt="Question",
            correct_answer={"option": "A"},
            options=["A", "B"],
        )
        attempt = QuizAttempt(user=user, status="in_progress")
        card = Flashcard(user=user, lecture=lecture, front="Q", back="A")
        performance = TopicPerformance(
            user=user,
            subject=subject,
            scope_key=subject.id,
            topic_key="cell_structure",
            mastery_score=Decimal("0.500"),
        )
        quiz.questions.append(question)
        quiz.attempts.append(attempt)
        attempt.answers.append(
            QuizAnswer(
                question=question,
                answer={"option": "A"},
                is_correct=True,
                points_awarded=Decimal("1.00"),
            )
        )
        card.reviews.append(
            FlashcardReview(
                user=user,
                idempotency_key="same-key",
                rating="good",
                interval_days_after=1,
                due_at_after=datetime.now(timezone.utc),
            )
        )
        session.add_all([quiz, card, performance])
        session.flush()

        duplicates = [
            Question(
                quiz_id=quiz.id,
                position=0,
                prompt="Duplicate position",
                correct_answer={"option": "A"},
            ),
            QuizAnswer(
                attempt_id=attempt.id,
                question_id=question.id,
                answer={"option": "A"},
                is_correct=True,
                points_awarded=Decimal("1.00"),
            ),
            FlashcardReview(
                flashcard_id=card.id,
                user_id=user.id,
                idempotency_key="same-key",
                rating="good",
                interval_days_after=1,
                due_at_after=datetime.now(timezone.utc),
            ),
            TopicPerformance(
                user_id=user.id,
                subject_id=subject.id,
                scope_key=subject.id,
                topic_key="cell_structure",
                mastery_score=Decimal("0.600"),
            ),
        ]

        for duplicate in duplicates:
            with session.begin_nested():
                session.add(duplicate)
                with pytest.raises(IntegrityError):
                    session.flush()


def test_user_deletion_cascades_learning_records(
    learning_engine: Engine,
) -> None:
    with Session(learning_engine) as session:
        user, subject, lecture = create_owner_tree(session)
        quiz = Quiz(
            user=user,
            lecture=lecture,
            title="Cell review",
            status="ready",
            generation_version=1,
        )
        question = Question(
            position=0,
            prompt="Question",
            correct_answer={"option": "A"},
        )
        attempt = QuizAttempt(user=user, status="in_progress")
        attempt.answers.append(
            QuizAnswer(
                question=question,
                answer={"option": "A"},
                is_correct=True,
                points_awarded=Decimal("1.00"),
            )
        )
        quiz.questions.append(question)
        quiz.attempts.append(attempt)
        card = Flashcard(user=user, lecture=lecture, front="Q", back="A")
        card.reviews.append(
            FlashcardReview(
                user=user,
                idempotency_key=str(uuid4()),
                rating="good",
                interval_days_after=1,
                due_at_after=datetime.now(timezone.utc),
            )
        )
        performance = TopicPerformance(
            user=user,
            subject=subject,
            scope_key=subject.id,
            topic_key="cell_structure",
            mastery_score=Decimal("0.500"),
        )
        plan = RevisionPlan(
            user=user,
            subject=subject,
            title="Revision",
            start_date=date(2026, 12, 25),
            end_date=date(2026, 12, 26),
            status="active",
        )
        plan.tasks.append(
            RevisionTask(
                topic_performance=performance,
                lecture=lecture,
                title="Review",
                task_type="review_notes",
                scheduled_for=date(2026, 12, 25),
                status="pending",
                position=0,
            )
        )
        session.add_all([quiz, card, performance, plan])
        session.flush()

        session.delete(user)
        session.flush()

        for model in (
            User,
            Quiz,
            Question,
            QuizAttempt,
            QuizAnswer,
            Flashcard,
            FlashcardReview,
            TopicPerformance,
            RevisionPlan,
            RevisionTask,
        ):
            assert session.scalar(select(func.count()).select_from(model)) == 0


def test_lecture_delete_cascades_source_rows_and_nulls_task_reference(
    learning_engine: Engine,
) -> None:
    with Session(learning_engine) as session:
        user, _, lecture = create_owner_tree(session)
        quiz = Quiz(
            user=user,
            lecture=lecture,
            title="Cell review",
            status="ready",
            generation_version=1,
        )
        card = Flashcard(user=user, lecture=lecture, front="Q", back="A")
        plan = RevisionPlan(
            user=user,
            title="Revision",
            start_date=date(2026, 12, 25),
            end_date=date(2026, 12, 26),
            status="active",
        )
        task = RevisionTask(
            lecture=lecture,
            title="Review lecture",
            task_type="review_notes",
            scheduled_for=date(2026, 12, 25),
            status="pending",
            position=0,
        )
        plan.tasks.append(task)
        session.add_all([quiz, card, plan])
        session.flush()
        lecture_id = lecture.id
        task_id = task.id

        session.delete(lecture)
        session.flush()
        session.expire_all()

        assert session.scalar(select(func.count()).select_from(Quiz)) == 0
        assert session.scalar(select(func.count()).select_from(Flashcard)) == 0
        retained_task = session.get(RevisionTask, task_id)
        assert retained_task is not None
        assert retained_task.lecture_id is None
        assert session.get(User, user.id) is not None
        assert session.get(Lecture, lecture_id) is None
