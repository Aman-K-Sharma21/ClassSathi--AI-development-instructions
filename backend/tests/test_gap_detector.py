from collections.abc import Generator
from datetime import datetime, timedelta, timezone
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
    GapDetectorRequestError,
    GapDetectorScopeNotFound,
    detect_learning_gaps,
    lecture_topic_key,
    score_topic_evidence,
)

T0 = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)
T2 = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def gap_engine() -> Generator[Engine, None, None]:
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


def _create_user(db: Session, tag: str = "student") -> User:
    user = User(
        email=f"{tag}-{uuid4()}@example.com",
        password_hash="test-hash",
        display_name="Student",
    )
    db.add(user)
    db.flush()
    return user


def _create_subject(db: Session, user: User, name: str | None = None) -> Subject:
    subject = Subject(
        user_id=user.id,
        name=name or f"Subject {uuid4()}",
    )
    db.add(subject)
    db.flush()
    return subject


def _create_lecture(
    db: Session,
    subject: Subject,
    title: str,
) -> Lecture:
    lecture = Lecture(
        subject_id=subject.id,
        title=title,
        processing_status="ready",
        processing_version=1,
    )
    db.add(lecture)
    db.flush()
    return lecture


def _owner_id(value: User | UUID) -> UUID:
    return value if isinstance(value, UUID) else value.id


def _add_quiz(
    db: Session,
    *,
    user: User | UUID,
    lecture: Lecture | None,
    outcomes: list[bool | None],
    attempt_status: str = "submitted",
    quiz_owner: User | None = None,
    answered_at: datetime = T0,
) -> Quiz:
    quiz = Quiz(
        user_id=_owner_id(quiz_owner or user),
        lecture_id=lecture.id if lecture is not None else None,
        title="Quiz",
        status="ready",
        generation_version=1,
    )
    db.add(quiz)
    db.flush()
    graded = [
        outcome for outcome in outcomes if outcome is not None
    ]
    attempt = QuizAttempt(
        quiz_id=quiz.id,
        user_id=_owner_id(user),
        status=attempt_status,
        started_at=answered_at,
        submitted_at=answered_at if attempt_status == "submitted" else None,
        score=(
            Decimal("1.00") * len([o for o in graded if o])
            if attempt_status == "submitted" and len(graded) == len(outcomes)
            else None
        ),
        correct_count=(
            len([o for o in graded if o])
            if attempt_status == "submitted" and len(graded) == len(outcomes)
            else None
        ),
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
                    Decimal("1.00")
                    if outcome is True
                    else Decimal("0.00") if outcome is False else None
                ),
                answered_at=answered_at,
            )
        )
    db.flush()
    return quiz


def _add_flashcard_reviews(
    db: Session,
    *,
    user: User | UUID,
    lecture: Lecture | None,
    ratings: list[str],
    reviewed_times: list[datetime] | None = None,
    card_owner: User | None = None,
    due_at: datetime = T2,
) -> Flashcard:
    card = Flashcard(
        user_id=_owner_id(card_owner or user),
        lecture_id=lecture.id if lecture is not None else None,
        front=f"Front {uuid4()}",
        back="Back",
        due_at=due_at,
        created_at=T0,
        updated_at=T0,
    )
    db.add(card)
    db.flush()
    for index, rating in enumerate(ratings):
        reviewed_at = (
            reviewed_times[index]
            if reviewed_times is not None
            else T0 + timedelta(minutes=index)
        )
        db.add(
            FlashcardReview(
                flashcard_id=card.id,
                user_id=_owner_id(user),
                idempotency_key=str(uuid4()),
                rating=rating,
                reviewed_at=reviewed_at,
                interval_days_after=1,
                due_at_after=due_at,
            )
        )
    db.flush()
    return card


def _performance_rows(
    engine: Engine,
) -> list[TopicPerformance]:
    with Session(engine) as db:
        return list(
            db.scalars(
                select(TopicPerformance).order_by(TopicPerformance.topic_key)
            )
        )


def test_score_thresholds_weights_and_insufficient_evidence() -> None:
    subject_id = uuid4()

    weak = score_topic_evidence(
        topic_key="k",
        topic_name="Topic",
        subject_id=subject_id,
        quiz_correct=2,
        quiz_incorrect=3,
    )
    assert weak.mastery_score == Decimal("0.400")
    assert weak.classification == "weak"
    assert weak.weak_reason == "low_quiz_accuracy"
    assert weak.evidence_count == 5

    developing = score_topic_evidence(
        topic_key="k",
        topic_name="Topic",
        subject_id=subject_id,
        quiz_correct=1,
        quiz_incorrect=1,
    )
    assert developing.mastery_score == Decimal("0.500")
    assert developing.classification == "developing"
    assert developing.weak_reason is None

    strong = score_topic_evidence(
        topic_key="k",
        topic_name="Topic",
        subject_id=subject_id,
        quiz_correct=3,
        quiz_incorrect=1,
    )
    assert strong.mastery_score == Decimal("0.750")
    assert strong.classification == "strong"
    assert strong.weak_reason is None

    insufficient = score_topic_evidence(
        topic_key="k",
        topic_name="Topic",
        subject_id=subject_id,
        quiz_correct=1,
    )
    assert insufficient.mastery_score == Decimal("1.000")
    assert insufficient.classification == "insufficient_evidence"
    assert insufficient.weak_reason is None

    flashcard_weak = score_topic_evidence(
        topic_key="k",
        topic_name="Topic",
        subject_id=subject_id,
        flashcard_ratings={"again": 2},
    )
    assert flashcard_weak.mastery_score == Decimal("0.000")
    assert flashcard_weak.classification == "weak"
    assert flashcard_weak.weak_reason == "low_flashcard_recall"

    no_evidence = score_topic_evidence(
        topic_key="k",
        topic_name="Topic",
        subject_id=subject_id,
    )
    assert no_evidence.classification == "insufficient_evidence"
    assert no_evidence.evidence_count == 0
    assert no_evidence.last_assessed_at is None


def test_multiple_topics_are_scored_independently(
    gap_engine: Engine,
) -> None:
    with Session(gap_engine) as db:
        user = _create_user(db)
        subject = _create_subject(db, user, "Biology")
        lecture_a = _create_lecture(db, subject, "Topic A")
        lecture_b = _create_lecture(db, subject, "Topic B")
        _add_quiz(db, user=user, lecture=lecture_a, outcomes=[True, True])
        _add_quiz(db, user=user, lecture=lecture_b, outcomes=[False, False])
        db.commit()
        user_id = user.id
        subject_id = subject.id
        lecture_a_id = lecture_a.id
        lecture_b_id = lecture_b.id

    with Session(gap_engine) as db:
        results = detect_learning_gaps(db, user_id)

    by_key = {result.topic_key: result for result in results}
    assert set(by_key) == {
        lecture_topic_key(lecture_a_id),
        lecture_topic_key(lecture_b_id),
    }
    topic_a = by_key[lecture_topic_key(lecture_a_id)]
    topic_b = by_key[lecture_topic_key(lecture_b_id)]
    assert topic_a.topic_name == "Topic A"
    assert topic_a.mastery_score == Decimal("1.000")
    assert topic_a.classification == "strong"
    assert topic_a.quiz_evidence_count == 2
    assert topic_a.evidence_count == 2
    assert topic_a.subject_id == subject_id
    assert topic_b.mastery_score == Decimal("0.000")
    assert topic_b.classification == "weak"
    assert topic_b.weak_reason == "low_quiz_accuracy"

    rows = _performance_rows(gap_engine)
    assert len(rows) == 2
    assert all(row.user_id == user_id for row in rows)
    assert all(row.subject_id == subject_id for row in rows)
    assert all(row.scope_key == subject_id for row in rows)


def test_quiz_and_flashcard_weighting_and_missing_signals(
    gap_engine: Engine,
) -> None:
    with Session(gap_engine) as db:
        user = _create_user(db)
        subject = _create_subject(db, user, "Biology")
        both = _create_lecture(db, subject, "Both signals")
        quiz_only = _create_lecture(db, subject, "Quiz only")
        cards_only = _create_lecture(db, subject, "Cards only")
        _add_quiz(db, user=user, lecture=both, outcomes=[True, True])
        _add_flashcard_reviews(
            db,
            user=user,
            lecture=both,
            ratings=["again", "again"],
        )
        _add_quiz(db, user=user, lecture=quiz_only, outcomes=[True, True])
        _add_flashcard_reviews(
            db,
            user=user,
            lecture=cards_only,
            ratings=["easy", "good"],
        )
        db.commit()
        user_id = user.id
        both_id = both.id
        quiz_only_id = quiz_only.id
        cards_only_id = cards_only.id

    with Session(gap_engine) as db:
        results = detect_learning_gaps(db, user_id)

    by_key = {result.topic_key: result for result in results}
    combined = by_key[lecture_topic_key(both_id)]
    assert combined.mastery_score == Decimal("0.600")
    assert combined.classification == "developing"
    assert combined.quiz_evidence_count == 2
    assert combined.flashcard_evidence_count == 2
    assert combined.evidence_count == 4

    quiz_alone = by_key[lecture_topic_key(quiz_only_id)]
    assert quiz_alone.mastery_score == Decimal("1.000")
    assert quiz_alone.classification == "strong"
    assert quiz_alone.flashcard_evidence_count == 0

    cards_alone = by_key[lecture_topic_key(cards_only_id)]
    assert cards_alone.mastery_score == Decimal("0.875")
    assert cards_alone.classification == "strong"
    assert cards_alone.quiz_evidence_count == 0


def test_flashcard_review_history_uses_all_ratings(
    gap_engine: Engine,
) -> None:
    with Session(gap_engine) as db:
        user = _create_user(db)
        subject = _create_subject(db, user, "Biology")
        lecture = _create_lecture(db, subject, "Membrane")
        review_times = [
            T0 + timedelta(days=1),
            T0 + timedelta(days=2),
            T0 + timedelta(days=3),
            T0 + timedelta(days=4),
        ]
        _add_flashcard_reviews(
            db,
            user=user,
            lecture=lecture,
            ratings=["again", "hard", "good", "easy"],
            reviewed_times=review_times,
            due_at=T2 + timedelta(days=30),
        )
        db.commit()
        user_id = user.id
        lecture_id = lecture.id

    with Session(gap_engine) as db:
        results = detect_learning_gaps(db, user_id)

    assert len(results) == 1
    result = results[0]
    assert result.topic_key == lecture_topic_key(lecture_id)
    assert result.flashcard_evidence_count == 4
    assert result.evidence_count == 4
    assert result.mastery_score == Decimal("0.563")
    assert result.classification == "developing"
    assert result.last_assessed_at == review_times[-1]
    assert result.last_assessed_at.utcoffset() == timedelta(0)


def test_single_observation_is_insufficient_evidence(
    gap_engine: Engine,
) -> None:
    with Session(gap_engine) as db:
        user = _create_user(db)
        subject = _create_subject(db, user, "Biology")
        lecture = _create_lecture(db, subject, "Cell structure")
        _add_quiz(db, user=user, lecture=lecture, outcomes=[True])
        db.commit()
        user_id = user.id

    with Session(gap_engine) as db:
        results = detect_learning_gaps(db, user_id)

    assert len(results) == 1
    result = results[0]
    assert result.mastery_score == Decimal("1.000")
    assert result.classification == "insufficient_evidence"
    assert result.evidence_count == 1
    assert result.weak_reason is None
    rows = _performance_rows(gap_engine)
    assert len(rows) == 1
    assert rows[0].weak_reason is None
    assert rows[0].evidence_count == 1


def test_unsubmitted_and_ungraded_attempts_are_excluded(
    gap_engine: Engine,
) -> None:
    with Session(gap_engine) as db:
        user = _create_user(db)
        subject = _create_subject(db, user, "Biology")
        lecture = _create_lecture(db, subject, "Cell structure")
        unstarted = _create_lecture(db, subject, "In progress only")
        _add_quiz(db, user=user, lecture=lecture, outcomes=[True, True])
        _add_quiz(
            db,
            user=user,
            lecture=lecture,
            outcomes=[False, False],
            attempt_status="in_progress",
        )
        _add_quiz(db, user=user, lecture=lecture, outcomes=[None, None])
        _add_quiz(
            db,
            user=user,
            lecture=unstarted,
            outcomes=[False, False],
            attempt_status="in_progress",
        )
        db.commit()
        user_id = user.id
        lecture_id = lecture.id

    with Session(gap_engine) as db:
        results = detect_learning_gaps(db, user_id)

    assert len(results) == 1
    result = results[0]
    assert result.topic_key == lecture_topic_key(lecture_id)
    assert result.quiz_evidence_count == 2
    assert result.mastery_score == Decimal("1.000")
    assert result.classification == "strong"


def test_each_persisted_answer_and_review_counted_once(
    gap_engine: Engine,
) -> None:
    with Session(gap_engine) as db:
        user = _create_user(db)
        subject = _create_subject(db, user, "Biology")
        lecture = _create_lecture(db, subject, "Cell structure")
        _add_quiz(db, user=user, lecture=lecture, outcomes=[True, False])
        _add_flashcard_reviews(
            db,
            user=user,
            lecture=lecture,
            ratings=["good"],
        )
        db.commit()
        user_id = user.id

    with Session(gap_engine) as db:
        first = detect_learning_gaps(db, user_id)
    with Session(gap_engine) as db:
        second = detect_learning_gaps(db, user_id)

    assert len(first) == 1
    assert first[0].evidence_count == 3
    assert first[0].quiz_evidence_count == 2
    assert first[0].flashcard_evidence_count == 1
    assert second[0].evidence_count == 3
    assert len(_performance_rows(gap_engine)) == 1


def test_owner_scoping_cross_user_isolation_and_filters(
    gap_engine: Engine,
) -> None:
    with Session(gap_engine) as db:
        user_a = _create_user(db, "a")
        user_b = _create_user(db, "b")
        subject_a = _create_subject(db, user_a, "A subject")
        subject_b = _create_subject(db, user_b, "B subject")
        lecture_a = _create_lecture(db, subject_a, "A topic")
        lecture_b = _create_lecture(db, subject_b, "B topic")
        _add_quiz(db, user=user_a, lecture=lecture_a, outcomes=[True, True])
        _add_quiz(db, user=user_b, lecture=lecture_b, outcomes=[False, False])
        db.commit()
        user_a_id = user_a.id
        user_b_id = user_b.id
        subject_a_id = subject_a.id
        subject_b_id = subject_b.id
        lecture_a_id = lecture_a.id
        lecture_b_id = lecture_b.id

    with Session(gap_engine) as db:
        results_a = detect_learning_gaps(db, user_a_id)
        assert [r.topic_key for r in results_a] == [
            lecture_topic_key(lecture_a_id)
        ]
        assert results_a[0].mastery_score == Decimal("1.000")

        results_b = detect_learning_gaps(db, user_b_id)
        assert [r.topic_key for r in results_b] == [
            lecture_topic_key(lecture_b_id)
        ]
        assert results_b[0].mastery_score == Decimal("0.000")

        filtered = detect_learning_gaps(db, user_a_id, subject_id=subject_a_id)
        assert [r.topic_key for r in filtered] == [
            lecture_topic_key(lecture_a_id)
        ]
        lecture_filtered = detect_learning_gaps(
            db,
            user_b_id,
            lecture_id=lecture_b_id,
        )
        assert [r.topic_key for r in lecture_filtered] == [
            lecture_topic_key(lecture_b_id)
        ]

        with pytest.raises(GapDetectorScopeNotFound):
            detect_learning_gaps(db, user_a_id, subject_id=subject_b_id)
        with pytest.raises(GapDetectorScopeNotFound):
            detect_learning_gaps(db, user_a_id, lecture_id=lecture_b_id)
        with pytest.raises(GapDetectorScopeNotFound):
            detect_learning_gaps(
                db,
                user_a_id,
                subject_id=subject_b_id,
                lecture_id=lecture_a_id,
            )

    rows = _performance_rows(gap_engine)
    assert len(rows) == 2
    assert {row.user_id for row in rows} == {user_a_id, user_b_id}
    row_a = next(row for row in rows if row.user_id == user_a_id)
    assert row_a.subject_id == subject_a_id
    assert row_a.mastery_score == Decimal("1.000")


def test_lectureless_records_are_not_attributed(
    gap_engine: Engine,
) -> None:
    with Session(gap_engine) as db:
        user = _create_user(db)
        subject = _create_subject(db, user, "Biology")
        _create_lecture(db, subject, "Unused")
        _add_quiz(db, user=user, lecture=None, outcomes=[False, False])
        _add_flashcard_reviews(
            db,
            user=user,
            lecture=None,
            ratings=["again", "again"],
        )
        db.commit()
        user_id = user.id

    with Session(gap_engine) as db:
        assert detect_learning_gaps(db, user_id) == []
    assert _performance_rows(gap_engine) == []


def test_repeated_detection_updates_existing_rows(
    gap_engine: Engine,
) -> None:
    with Session(gap_engine) as db:
        user = _create_user(db)
        subject = _create_subject(db, user, "Biology")
        lecture = _create_lecture(db, subject, "Cell structure")
        _add_quiz(db, user=user, lecture=lecture, outcomes=[True, True])
        db.commit()
        user_id = user.id
        lecture_id = lecture.id

    with Session(gap_engine) as db:
        first = detect_learning_gaps(db, user_id, now=T0)
    rows = _performance_rows(gap_engine)
    assert len(rows) == 1
    row_id = rows[0].id
    assert first[0].mastery_score == Decimal("1.000")

    with Session(gap_engine) as db:
        second = detect_learning_gaps(db, user_id, now=T1)
    rows = _performance_rows(gap_engine)
    assert len(rows) == 1
    assert rows[0].id == row_id
    assert rows[0].mastery_score == Decimal("1.000")
    assert rows[0].evidence_count == 2
    assert rows[0].last_assessed_at == T0
    assert rows[0].updated_at == T1
    assert second[0].last_assessed_at == T0

    with Session(gap_engine) as db:
        _add_quiz(
            db,
            user=user_id,
            lecture=db.get(Lecture, lecture_id),
            outcomes=[False, False],
            answered_at=T1,
        )
        db.commit()

    with Session(gap_engine) as db:
        third = detect_learning_gaps(db, user_id, now=T2)
    rows = _performance_rows(gap_engine)
    assert len(rows) == 1
    assert rows[0].id == row_id
    assert rows[0].mastery_score == Decimal("0.500")
    assert rows[0].evidence_count == 4
    assert rows[0].weak_reason is None
    assert rows[0].last_assessed_at == T1
    assert rows[0].updated_at == T2
    assert third[0].classification == "developing"


def test_utc_timestamp_handling(gap_engine: Engine) -> None:
    with Session(gap_engine) as db:
        user = _create_user(db)
        subject = _create_subject(db, user, "Biology")
        lecture = _create_lecture(db, subject, "Cell structure")
        _add_quiz(
            db,
            user=user,
            lecture=lecture,
            outcomes=[True, True],
            answered_at=T0,
        )
        db.commit()
        user_id = user.id

    shifted_now = datetime(
        2026,
        12,
        27,
        15,
        0,
        tzinfo=timezone(timedelta(hours=5, minutes=30)),
    )
    with Session(gap_engine) as db:
        results = detect_learning_gaps(db, user_id, now=shifted_now)
    assert results[0].last_assessed_at == T0
    assert results[0].last_assessed_at.utcoffset() == timedelta(0)

    rows = _performance_rows(gap_engine)
    assert rows[0].last_assessed_at == T0
    assert rows[0].updated_at == datetime(
        2026,
        12,
        27,
        9,
        30,
        tzinfo=timezone.utc,
    )
    assert rows[0].updated_at.utcoffset() == timedelta(0)

    with Session(gap_engine) as db:
        with pytest.raises(GapDetectorRequestError):
            detect_learning_gaps(
                db,
                user_id,
                now=datetime(2026, 12, 27, 10, 0),
            )


def test_empty_learning_history_returns_no_results(
    gap_engine: Engine,
) -> None:
    with Session(gap_engine) as db:
        user = _create_user(db)
        db.commit()
        user_id = user.id

    with Session(gap_engine) as db:
        assert detect_learning_gaps(db, user_id) == []
    assert _performance_rows(gap_engine) == []


def test_persistence_failure_rolls_back_all_changes(
    gap_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with Session(gap_engine) as db:
        user = _create_user(db)
        subject = _create_subject(db, user, "Biology")
        lecture = _create_lecture(db, subject, "Cell structure")
        _add_quiz(db, user=user, lecture=lecture, outcomes=[True, True])
        db.commit()
        user_id = user.id
        lecture_id = lecture.id

    def fail_commit() -> None:
        raise SQLAlchemyError("simulated commit failure")

    with Session(gap_engine) as db:
        monkeypatch.setattr(db, "commit", fail_commit)
        with pytest.raises(GapDetectorPersistenceError):
            detect_learning_gaps(db, user_id)
    assert _performance_rows(gap_engine) == []

    with Session(gap_engine) as db:
        detect_learning_gaps(db, user_id)
    rows = _performance_rows(gap_engine)
    assert len(rows) == 1
    original_id = rows[0].id

    with Session(gap_engine) as db:
        _add_quiz(
            db,
            user=user_id,
            lecture=db.get(Lecture, lecture_id),
            outcomes=[False, False],
            answered_at=T1,
        )
        db.commit()

    with Session(gap_engine) as db:
        monkeypatch.setattr(db, "commit", fail_commit)
        with pytest.raises(GapDetectorPersistenceError):
            detect_learning_gaps(db, user_id, now=T2)

    rows = _performance_rows(gap_engine)
    assert len(rows) == 1
    assert rows[0].id == original_id
    assert rows[0].mastery_score == Decimal("1.000")
    assert rows[0].evidence_count == 2
    assert rows[0].updated_at != T2
