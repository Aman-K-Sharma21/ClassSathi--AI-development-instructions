"""Rule-based learning gap detection for Phase 13.1.

The existing schema does not store a topic taxonomy or a topic field on
questions, quizzes, or flashcards. The only reliable structured relation is
the owning lecture (``Quiz.lecture_id`` and ``Flashcard.lecture_id``). Each
owned lecture is therefore treated as one lecture-scoped topic with the key
``lecture:<lecture UUID hex>`` and the lecture title as its display name.

Evidence sources:

* Quiz answers from submitted, owner-scoped attempts with a persisted
  ``QuizAnswer.is_correct`` value. Each persisted answer is counted once.
* Flashcard review events from owner-scoped history. Each review is counted
  once. Ratings map to fixed scores: again=0.0, hard=0.5, good=0.75, easy=1.0.

Scoring (pure, deterministic, no AI calls):

* Quiz signal = correct answers / total counted quiz answers.
* Flashcard signal = mean rating score across counted review events.
* When both signals have evidence:
  mastery = 0.6 * quiz signal + 0.4 * flashcard signal.
* When only one signal has evidence, that signal is used alone. A missing
  signal never contributes zero.
* Mastery is rounded half-up to three decimal places.
* Classification needs at least two evidence observations in total:
  weak < 0.500, developing 0.500 to <0.750, strong >= 0.750, otherwise
  ``insufficient_evidence``.
* Only weak topics get a ``weak_reason``. Topics with no evidence produce no
  result and no persisted row.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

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
)
from app.models.types import utc_now

TOPIC_KEY_PREFIX = "lecture:"

CLASSIFICATION_WEAK = "weak"
CLASSIFICATION_DEVELOPING = "developing"
CLASSIFICATION_STRONG = "strong"
CLASSIFICATION_INSUFFICIENT = "insufficient_evidence"

WEAK_THRESHOLD = Decimal("0.500")
DEVELOPING_THRESHOLD = Decimal("0.750")
MIN_TOPIC_EVIDENCE = 2

QUIZ_SIGNAL_WEIGHT = Decimal("0.6")
FLASHCARD_SIGNAL_WEIGHT = Decimal("0.4")

MASTERY_QUANTUM = Decimal("0.001")

FLASHCARD_RATING_SCORES: dict[str, Decimal] = {
    "again": Decimal("0.0"),
    "hard": Decimal("0.5"),
    "good": Decimal("0.75"),
    "easy": Decimal("1.0"),
}

WEAK_REASON_QUIZ = "low_quiz_accuracy"
WEAK_REASON_FLASHCARD = "low_flashcard_recall"

_QUIZ_ATTEMPT_SUBMITTED = "submitted"


class GapDetectorRequestError(Exception):
    """Invalid detector input, such as a non-UTC timestamp."""


class GapDetectorScopeNotFound(Exception):
    """Requested subject or lecture filter is missing or not owned."""


class GapDetectorPersistenceError(Exception):
    """Database read or write failed during detection."""


@dataclass(frozen=True)
class TopicPerformanceResult:
    topic_key: str
    topic_name: str
    subject_id: UUID
    mastery_score: Decimal
    classification: str
    evidence_count: int
    quiz_evidence_count: int
    flashcard_evidence_count: int
    weak_reason: str | None
    last_assessed_at: datetime | None


@dataclass(frozen=True)
class StoredTopicPerformance:
    topic_key: str
    topic_name: str
    subject_id: UUID | None
    mastery_score: Decimal
    classification: str
    evidence_count: int
    weak_reason: str | None
    last_assessed_at: datetime | None


@dataclass(frozen=True)
class _QuizEvidenceRecord:
    answer_id: UUID
    lecture_id: UUID
    subject_id: UUID
    lecture_title: str
    is_correct: bool
    assessed_at: datetime


@dataclass(frozen=True)
class _FlashcardEvidenceRecord:
    review_id: UUID
    lecture_id: UUID
    subject_id: UUID
    lecture_title: str
    rating: str
    reviewed_at: datetime


@dataclass
class _TopicEvidence:
    lecture_id: UUID
    subject_id: UUID
    lecture_title: str
    quiz_correct: int = 0
    quiz_incorrect: int = 0
    flashcard_ratings: dict[str, int] = field(default_factory=dict)
    last_assessed_at: datetime | None = None


def lecture_topic_key(lecture_id: UUID) -> str:
    return f"{TOPIC_KEY_PREFIX}{lecture_id.hex}"


def _normalize_utc(value: datetime | None) -> datetime:
    if value is None:
        return utc_now().astimezone(timezone.utc)
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise GapDetectorRequestError
    return value.astimezone(timezone.utc)


def _record_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise GapDetectorPersistenceError
    return value.astimezone(timezone.utc)


def _classify(mastery_score: Decimal, evidence_count: int) -> str:
    if evidence_count < MIN_TOPIC_EVIDENCE:
        return CLASSIFICATION_INSUFFICIENT
    if mastery_score < WEAK_THRESHOLD:
        return CLASSIFICATION_WEAK
    if mastery_score < DEVELOPING_THRESHOLD:
        return CLASSIFICATION_DEVELOPING
    return CLASSIFICATION_STRONG


def score_topic_evidence(
    *,
    topic_key: str,
    topic_name: str,
    subject_id: UUID,
    quiz_correct: int = 0,
    quiz_incorrect: int = 0,
    flashcard_ratings: dict[str, int] | None = None,
    last_assessed_at: datetime | None = None,
) -> TopicPerformanceResult:
    """Calculate mastery and classification from counted evidence only."""

    if quiz_correct < 0 or quiz_incorrect < 0:
        raise GapDetectorRequestError
    ratings = flashcard_ratings or {}
    if any(
        rating not in FLASHCARD_RATING_SCORES or count < 0
        for rating, count in ratings.items()
    ):
        raise GapDetectorRequestError

    quiz_total = quiz_correct + quiz_incorrect
    flashcard_total = sum(ratings.values())

    quiz_score: Decimal | None = None
    flashcard_score: Decimal | None = None
    weighted_total = Decimal("0")
    weight_total = Decimal("0")

    if quiz_total > 0:
        quiz_score = Decimal(quiz_correct) / Decimal(quiz_total)
        weighted_total += quiz_score * QUIZ_SIGNAL_WEIGHT
        weight_total += QUIZ_SIGNAL_WEIGHT
    if flashcard_total > 0:
        flashcard_sum = sum(
            FLASHCARD_RATING_SCORES[rating] * Decimal(count)
            for rating, count in ratings.items()
        )
        flashcard_score = flashcard_sum / Decimal(flashcard_total)
        weighted_total += flashcard_score * FLASHCARD_SIGNAL_WEIGHT
        weight_total += FLASHCARD_SIGNAL_WEIGHT

    if weight_total > 0:
        mastery_score = (weighted_total / weight_total).quantize(
            MASTERY_QUANTUM,
            rounding=ROUND_HALF_UP,
        )
    else:
        mastery_score = Decimal("0.000")

    evidence_count = quiz_total + flashcard_total
    classification = _classify(mastery_score, evidence_count)

    weak_reason: str | None = None
    if classification == CLASSIFICATION_WEAK:
        if quiz_score is not None and flashcard_score is not None:
            weak_reason = (
                WEAK_REASON_QUIZ
                if quiz_score <= flashcard_score
                else WEAK_REASON_FLASHCARD
            )
        elif quiz_score is not None:
            weak_reason = WEAK_REASON_QUIZ
        else:
            weak_reason = WEAK_REASON_FLASHCARD

    normalized_assessed = (
        _normalize_utc(last_assessed_at) if last_assessed_at is not None else None
    )
    return TopicPerformanceResult(
        topic_key=topic_key,
        topic_name=topic_name,
        subject_id=subject_id,
        mastery_score=mastery_score,
        classification=classification,
        evidence_count=evidence_count,
        quiz_evidence_count=quiz_total,
        flashcard_evidence_count=flashcard_total,
        weak_reason=weak_reason,
        last_assessed_at=normalized_assessed,
    )


def _aggregate_topic_evidence(
    quiz_records: list[_QuizEvidenceRecord],
    flashcard_records: list[_FlashcardEvidenceRecord],
) -> list[_TopicEvidence]:
    topics: dict[tuple[UUID, UUID], _TopicEvidence] = {}

    def get_topic(
        lecture_id: UUID,
        subject_id: UUID,
        lecture_title: str,
    ) -> _TopicEvidence:
        key = (subject_id, lecture_id)
        topic = topics.get(key)
        if topic is None:
            topic = _TopicEvidence(
                lecture_id=lecture_id,
                subject_id=subject_id,
                lecture_title=lecture_title,
            )
            topics[key] = topic
        return topic

    for record in quiz_records:
        topic = get_topic(
            record.lecture_id,
            record.subject_id,
            record.lecture_title,
        )
        if record.is_correct:
            topic.quiz_correct += 1
        else:
            topic.quiz_incorrect += 1
        assessed = _record_utc(record.assessed_at)
        if topic.last_assessed_at is None or assessed > topic.last_assessed_at:
            topic.last_assessed_at = assessed

    for record in flashcard_records:
        if record.rating not in FLASHCARD_RATING_SCORES:
            continue
        topic = get_topic(
            record.lecture_id,
            record.subject_id,
            record.lecture_title,
        )
        topic.flashcard_ratings[record.rating] = (
            topic.flashcard_ratings.get(record.rating, 0) + 1
        )
        reviewed = _record_utc(record.reviewed_at)
        if topic.last_assessed_at is None or reviewed > topic.last_assessed_at:
            topic.last_assessed_at = reviewed

    return sorted(
        topics.values(),
        key=lambda topic: (
            str(topic.subject_id),
            lecture_topic_key(topic.lecture_id),
        ),
    )


def _validate_scope(
    db: Session,
    user_id: UUID,
    subject_id: UUID | None,
    lecture_id: UUID | None,
) -> None:
    if subject_id is not None:
        owned_subject = db.scalar(
            select(Subject.id).where(
                Subject.id == subject_id,
                Subject.user_id == user_id,
            )
        )
        if owned_subject is None:
            raise GapDetectorScopeNotFound
    if lecture_id is not None:
        row = db.execute(
            select(Lecture.subject_id)
            .join(Subject, Lecture.subject_id == Subject.id)
            .where(
                Lecture.id == lecture_id,
                Subject.user_id == user_id,
            )
        ).first()
        if row is None:
            raise GapDetectorScopeNotFound
        if subject_id is not None and row[0] != subject_id:
            raise GapDetectorScopeNotFound


def _load_quiz_evidence(
    db: Session,
    user_id: UUID,
    subject_id: UUID | None,
    lecture_id: UUID | None,
) -> list[_QuizEvidenceRecord]:
    conditions = [
        QuizAttempt.user_id == user_id,
        QuizAttempt.status == _QUIZ_ATTEMPT_SUBMITTED,
        Quiz.user_id == user_id,
        Subject.user_id == user_id,
        QuizAnswer.is_correct.is_not(None),
        Question.quiz_id == Quiz.id,
    ]
    if subject_id is not None:
        conditions.append(Lecture.subject_id == subject_id)
    if lecture_id is not None:
        conditions.append(Quiz.lecture_id == lecture_id)
    rows = db.execute(
        select(
            QuizAnswer.id,
            QuizAnswer.is_correct,
            QuizAnswer.answered_at,
            QuizAttempt.submitted_at,
            Lecture.id,
            Lecture.title,
            Lecture.subject_id,
        )
        .join(QuizAttempt, QuizAttempt.id == QuizAnswer.attempt_id)
        .join(Question, Question.id == QuizAnswer.question_id)
        .join(Quiz, Quiz.id == QuizAttempt.quiz_id)
        .join(Lecture, Lecture.id == Quiz.lecture_id)
        .join(Subject, Subject.id == Lecture.subject_id)
        .where(*conditions)
    ).all()
    records: dict[UUID, _QuizEvidenceRecord] = {}
    for (
        answer_id,
        is_correct,
        answered_at,
        submitted_at,
        row_lecture_id,
        lecture_title,
        row_subject_id,
    ) in rows:
        if is_correct is None or answer_id in records:
            continue
        assessed_at = submitted_at or answered_at
        records[answer_id] = _QuizEvidenceRecord(
            answer_id=answer_id,
            lecture_id=row_lecture_id,
            subject_id=row_subject_id,
            lecture_title=lecture_title,
            is_correct=bool(is_correct),
            assessed_at=assessed_at,
        )
    return list(records.values())


def _load_flashcard_evidence(
    db: Session,
    user_id: UUID,
    subject_id: UUID | None,
    lecture_id: UUID | None,
) -> list[_FlashcardEvidenceRecord]:
    conditions = [
        FlashcardReview.user_id == user_id,
        Flashcard.user_id == user_id,
        Subject.user_id == user_id,
    ]
    if subject_id is not None:
        conditions.append(Lecture.subject_id == subject_id)
    if lecture_id is not None:
        conditions.append(Flashcard.lecture_id == lecture_id)
    rows = db.execute(
        select(
            FlashcardReview.id,
            FlashcardReview.rating,
            FlashcardReview.reviewed_at,
            Lecture.id,
            Lecture.title,
            Lecture.subject_id,
        )
        .join(Flashcard, Flashcard.id == FlashcardReview.flashcard_id)
        .join(Lecture, Lecture.id == Flashcard.lecture_id)
        .join(Subject, Subject.id == Lecture.subject_id)
        .where(*conditions)
    ).all()
    records: dict[UUID, _FlashcardEvidenceRecord] = {}
    for (
        review_id,
        rating,
        reviewed_at,
        row_lecture_id,
        lecture_title,
        row_subject_id,
    ) in rows:
        if rating not in FLASHCARD_RATING_SCORES or review_id in records:
            continue
        records[review_id] = _FlashcardEvidenceRecord(
            review_id=review_id,
            lecture_id=row_lecture_id,
            subject_id=row_subject_id,
            lecture_title=lecture_title,
            rating=rating,
            reviewed_at=reviewed_at,
        )
    return list(records.values())


def detect_learning_gaps(
    db: Session,
    user_id: UUID,
    *,
    subject_id: UUID | None = None,
    lecture_id: UUID | None = None,
    now: datetime | None = None,
) -> list[TopicPerformanceResult]:
    """Detect lecture-scoped topic mastery and upsert TopicPerformance rows.

    Returns one result per owned lecture with at least one evidence record.
    All writes share one transaction. A failure rolls back every change.
    """

    current_time = _normalize_utc(now)
    try:
        _validate_scope(db, user_id, subject_id, lecture_id)
        quiz_records = _load_quiz_evidence(
            db,
            user_id,
            subject_id,
            lecture_id,
        )
        flashcard_records = _load_flashcard_evidence(
            db,
            user_id,
            subject_id,
            lecture_id,
        )
        topic_evidence = _aggregate_topic_evidence(
            quiz_records,
            flashcard_records,
        )
        results = [
            score_topic_evidence(
                topic_key=lecture_topic_key(topic.lecture_id),
                topic_name=topic.lecture_title,
                subject_id=topic.subject_id,
                quiz_correct=topic.quiz_correct,
                quiz_incorrect=topic.quiz_incorrect,
                flashcard_ratings=topic.flashcard_ratings,
                last_assessed_at=topic.last_assessed_at,
            )
            for topic in topic_evidence
        ]
        if not results:
            db.rollback()
            return []

        topic_keys = [result.topic_key for result in results]
        existing_rows = list(
            db.scalars(
                select(TopicPerformance)
                .where(
                    TopicPerformance.user_id == user_id,
                    TopicPerformance.topic_key.in_(topic_keys),
                )
                .with_for_update()
            )
        )
        existing_by_key = {
            (row.scope_key, row.topic_key): row for row in existing_rows
        }
        stored_results: list[TopicPerformanceResult] = []
        for result in results:
            scope_key = result.subject_id
            row = existing_by_key.get((scope_key, result.topic_key))
            if row is None:
                row = TopicPerformance(
                    user_id=user_id,
                    subject_id=result.subject_id,
                    scope_key=scope_key,
                    topic_key=result.topic_key,
                    mastery_score=result.mastery_score,
                    evidence_count=result.evidence_count,
                    weak_reason=result.weak_reason,
                    last_assessed_at=result.last_assessed_at,
                    updated_at=current_time,
                )
                db.add(row)
            else:
                row.subject_id = result.subject_id
                row.mastery_score = result.mastery_score
                row.evidence_count = result.evidence_count
                row.weak_reason = result.weak_reason
                if result.last_assessed_at is not None and (
                    row.last_assessed_at is None
                    or result.last_assessed_at > row.last_assessed_at
                ):
                    row.last_assessed_at = result.last_assessed_at
                row.updated_at = current_time
            stored_results.append(
                replace(
                    result,
                    last_assessed_at=(
                        row.last_assessed_at
                        if row.last_assessed_at is not None
                        else result.last_assessed_at
                    ),
                )
            )
        db.commit()
        return stored_results
    except GapDetectorRequestError:
        db.rollback()
        raise
    except GapDetectorScopeNotFound:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise GapDetectorPersistenceError from None


def _lecture_id_from_topic_key(topic_key: str) -> UUID | None:
    if not topic_key.startswith(TOPIC_KEY_PREFIX):
        return None
    raw = topic_key[len(TOPIC_KEY_PREFIX):]
    if len(raw) != 32:
        return None
    try:
        value = UUID(hex=raw)
    except ValueError:
        return None
    return value if value.hex == raw.lower() else None


def _classification_condition(classification: str):
    if classification == CLASSIFICATION_INSUFFICIENT:
        return TopicPerformance.evidence_count < MIN_TOPIC_EVIDENCE
    base = TopicPerformance.evidence_count >= MIN_TOPIC_EVIDENCE
    if classification == CLASSIFICATION_WEAK:
        return and_(base, TopicPerformance.mastery_score < WEAK_THRESHOLD)
    if classification == CLASSIFICATION_DEVELOPING:
        return and_(
            base,
            TopicPerformance.mastery_score >= WEAK_THRESHOLD,
            TopicPerformance.mastery_score < DEVELOPING_THRESHOLD,
        )
    if classification == CLASSIFICATION_STRONG:
        return and_(base, TopicPerformance.mastery_score >= DEVELOPING_THRESHOLD)
    raise GapDetectorRequestError


def _load_topic_titles(
    db: Session,
    user_id: UUID,
    rows: list[TopicPerformance],
) -> dict[UUID, str]:
    lecture_ids = {
        lecture_id
        for row in rows
        if (lecture_id := _lecture_id_from_topic_key(row.topic_key)) is not None
    }
    if not lecture_ids:
        return {}
    title_rows = db.execute(
        select(Lecture.id, Lecture.title)
        .join(Subject, Lecture.subject_id == Subject.id)
        .where(
            Lecture.id.in_(lecture_ids),
            Subject.user_id == user_id,
        )
    ).all()
    return {lecture_id: title for lecture_id, title in title_rows}


def list_topic_performance(
    db: Session,
    user_id: UUID,
    *,
    subject_id: UUID | None = None,
    classification: str | None = None,
    limit: int,
    offset: int,
) -> tuple[list[StoredTopicPerformance], int]:
    """Read persisted TopicPerformance rows for one owner only."""

    if limit < 1 or offset < 0:
        raise GapDetectorRequestError
    if classification is not None and classification not in {
        CLASSIFICATION_WEAK,
        CLASSIFICATION_DEVELOPING,
        CLASSIFICATION_STRONG,
        CLASSIFICATION_INSUFFICIENT,
    }:
        raise GapDetectorRequestError
    try:
        _validate_scope(db, user_id, subject_id, None)
        conditions = [TopicPerformance.user_id == user_id]
        if subject_id is not None:
            conditions.append(TopicPerformance.subject_id == subject_id)
        if classification is not None:
            conditions.append(_classification_condition(classification))
        total = db.scalar(
            select(func.count()).select_from(TopicPerformance).where(*conditions)
        ) or 0
        rows = list(
            db.scalars(
                select(TopicPerformance)
                .where(*conditions)
                .order_by(
                    TopicPerformance.mastery_score.asc(),
                    TopicPerformance.topic_key.asc(),
                    TopicPerformance.scope_key.asc(),
                    TopicPerformance.id.asc(),
                )
                .offset(offset)
                .limit(limit)
            )
        )
        titles = _load_topic_titles(db, user_id, rows)
        records = [
            StoredTopicPerformance(
                topic_key=row.topic_key,
                topic_name=titles.get(
                    _lecture_id_from_topic_key(row.topic_key),
                    row.topic_key,
                ),
                subject_id=row.subject_id,
                mastery_score=row.mastery_score,
                classification=_classify(
                    row.mastery_score,
                    row.evidence_count,
                ),
                evidence_count=row.evidence_count,
                weak_reason=row.weak_reason,
                last_assessed_at=row.last_assessed_at,
            )
            for row in rows
        ]
        return records, total
    except (GapDetectorRequestError, GapDetectorScopeNotFound):
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise GapDetectorPersistenceError from None
