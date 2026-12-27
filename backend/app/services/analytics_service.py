from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import case, distinct, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import (
    Flashcard,
    FlashcardReview,
    Lecture,
    Quiz,
    QuizAnswer,
    QuizAttempt,
    RevisionPlan,
    RevisionTask,
    Subject,
    TopicPerformance,
    User,
)
from app.models.types import utc_now
from app.services.gap_detector import (
    CLASSIFICATION_DEVELOPING,
    CLASSIFICATION_INSUFFICIENT,
    CLASSIFICATION_STRONG,
    CLASSIFICATION_WEAK,
    DEVELOPING_THRESHOLD,
    MIN_TOPIC_EVIDENCE,
    WEAK_THRESHOLD,
)

DEFAULT_ANALYTICS_PERIOD_DAYS = 30
VALID_ANALYTICS_PERIOD_DAYS = frozenset({7, 30, 90})
FLASHCARD_RATINGS = ("again", "hard", "good", "easy")
REVISION_TASK_STATUSES = ("pending", "completed", "skipped")
QUIZ_ATTEMPT_SUBMITTED = "submitted"
REVISION_TASK_COMPLETED = "completed"


class AnalyticsRequestError(Exception):
    pass


class AnalyticsScopeNotFound(Exception):
    pass


class AnalyticsPersistenceError(Exception):
    pass


@dataclass(frozen=True)
class AnalyticsPeriodResult:
    period_days: int
    start_date: date
    end_date: date
    start_at: datetime
    end_at: datetime
    timezone: str
    timezone_fallback: bool


@dataclass(frozen=True)
class QuizAnalyticsSummary:
    submitted_attempts: int
    graded_questions: int
    correct_answers: int
    accuracy_percentage: float | None
    average_quiz_percentage: float | None


@dataclass(frozen=True)
class FlashcardAnalyticsSummary:
    total_reviews: int
    rating_counts: dict[str, int]
    distinct_reviewed_flashcards: int
    due_flashcards: int
    overdue_flashcards: int


@dataclass(frozen=True)
class RevisionProgressSummary:
    total_tasks: int
    completed_tasks: int
    pending_tasks: int
    skipped_tasks: int
    completion_percentage: float | None


@dataclass(frozen=True)
class LearningGapDistribution:
    weak: int
    developing: int
    strong: int
    insufficient_evidence: int
    total_topics: int


@dataclass(frozen=True)
class OverallAnalyticsSummary:
    quizzes: QuizAnalyticsSummary
    flashcards: FlashcardAnalyticsSummary
    revision: RevisionProgressSummary


@dataclass(frozen=True)
class SubjectAnalyticsResult:
    subject_id: UUID
    subject_name: str
    quizzes: QuizAnalyticsSummary
    flashcards: FlashcardAnalyticsSummary
    revision: RevisionProgressSummary
    learning_gaps: LearningGapDistribution


@dataclass(frozen=True)
class LearningActivityDay:
    activity_date: date
    quiz_attempts: int
    flashcard_reviews: int
    completed_revision_tasks: int
    total_events: int


@dataclass(frozen=True)
class LearningAnalyticsResult:
    period: AnalyticsPeriodResult
    overall: OverallAnalyticsSummary
    learning_gaps: LearningGapDistribution
    subjects: list[SubjectAnalyticsResult]
    activity_timeline: list[LearningActivityDay]


def _resolve_timezone(
    stored_timezone: object,
) -> tuple[timezone | ZoneInfo, str, bool]:
    if isinstance(stored_timezone, str):
        cleaned = stored_timezone.strip()
        if cleaned:
            try:
                return ZoneInfo(cleaned), cleaned, False
            except (ZoneInfoNotFoundError, ValueError, TypeError):
                pass
    return timezone.utc, "UTC", True


def _normalize_now(value: datetime | None) -> datetime:
    if value is None:
        return utc_now().astimezone(timezone.utc)
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise AnalyticsRequestError
    return value.astimezone(timezone.utc)


def _validate_period_days(period_days: object) -> int:
    if (
        isinstance(period_days, bool)
        or not isinstance(period_days, int)
        or period_days not in VALID_ANALYTICS_PERIOD_DAYS
    ):
        raise AnalyticsRequestError
    return period_days


def _empty_rating_counts() -> dict[str, int]:
    return {rating: 0 for rating in FLASHCARD_RATINGS}


def _empty_gap_distribution() -> dict[str, int]:
    return {
        CLASSIFICATION_WEAK: 0,
        CLASSIFICATION_DEVELOPING: 0,
        CLASSIFICATION_STRONG: 0,
        CLASSIFICATION_INSUFFICIENT: 0,
    }


def _build_quiz_summary(
    attempt_row: object,
    answer_row: object,
) -> QuizAnalyticsSummary:
    submitted_attempts = int(attempt_row[0] or 0)
    graded_questions = int(answer_row[0] or 0)
    correct_answers = int(answer_row[1] or 0)
    accuracy = (
        round(correct_answers * 100.0 / graded_questions, 2)
        if graded_questions > 0
        else None
    )
    average = (
        round(float(attempt_row[1]), 2)
        if attempt_row[1] is not None
        else None
    )
    return QuizAnalyticsSummary(
        submitted_attempts=submitted_attempts,
        graded_questions=graded_questions,
        correct_answers=correct_answers,
        accuracy_percentage=accuracy,
        average_quiz_percentage=average,
    )


def _build_flashcard_summary(
    review_row: object,
    rating_rows: list[tuple[str, int]],
    due_row: object,
) -> FlashcardAnalyticsSummary:
    ratings = _empty_rating_counts()
    for rating, count in rating_rows:
        ratings[rating] = int(count or 0)
    return FlashcardAnalyticsSummary(
        total_reviews=int(review_row[0] or 0),
        rating_counts=ratings,
        distinct_reviewed_flashcards=int(review_row[1] or 0),
        due_flashcards=int(due_row[0] or 0),
        overdue_flashcards=int(due_row[1] or 0),
    )


def _build_revision_progress(
    rows: list[tuple[str, int]],
) -> RevisionProgressSummary:
    counts = {status: 0 for status in REVISION_TASK_STATUSES}
    total = 0
    for status, count in rows:
        value = int(count or 0)
        total += value
        if status in counts:
            counts[status] = value
    completion = (
        round(counts[REVISION_TASK_COMPLETED] * 100.0 / total, 2)
        if total > 0
        else None
    )
    return RevisionProgressSummary(
        total_tasks=total,
        completed_tasks=counts[REVISION_TASK_COMPLETED],
        pending_tasks=counts["pending"],
        skipped_tasks=counts["skipped"],
        completion_percentage=completion,
    )


def _build_gap_distribution(
    rows: list[tuple[str, int]],
) -> LearningGapDistribution:
    counts = _empty_gap_distribution()
    total = 0
    for classification, count in rows:
        value = int(count or 0)
        total += value
        if classification in counts:
            counts[classification] = value
    return LearningGapDistribution(
        weak=counts[CLASSIFICATION_WEAK],
        developing=counts[CLASSIFICATION_DEVELOPING],
        strong=counts[CLASSIFICATION_STRONG],
        insufficient_evidence=counts[CLASSIFICATION_INSUFFICIENT],
        total_topics=total,
    )


def _load_quiz_overall(
    db: Session,
    *,
    user_id: UUID,
    subject_id: UUID | None,
    start_at: datetime,
    end_at: datetime,
) -> tuple[object, object]:
    graded_attempt = (QuizAttempt.score.is_not(None)) & (
        QuizAttempt.question_count > 0
    )
    attempt_query = (
        select(
            func.count(QuizAttempt.id),
            func.avg(
                case(
                    (
                        graded_attempt,
                        QuizAttempt.score
                        * 100.0
                        / QuizAttempt.question_count,
                    ),
                    else_=None,
                )
            ),
        )
        .select_from(QuizAttempt)
        .join(Quiz, QuizAttempt.quiz_id == Quiz.id)
    )
    attempt_conditions = [
        QuizAttempt.user_id == user_id,
        Quiz.user_id == user_id,
        QuizAttempt.status == QUIZ_ATTEMPT_SUBMITTED,
        QuizAttempt.submitted_at.is_not(None),
        QuizAttempt.submitted_at >= start_at,
        QuizAttempt.submitted_at < end_at,
    ]
    answer_query = (
        select(
            func.count(QuizAnswer.id),
            func.coalesce(
                func.sum(
                    case((QuizAnswer.is_correct.is_(True), 1), else_=0)
                ),
                0,
            ),
        )
        .select_from(QuizAnswer)
        .join(QuizAttempt, QuizAnswer.attempt_id == QuizAttempt.id)
        .join(Quiz, QuizAttempt.quiz_id == Quiz.id)
    )
    answer_conditions = [
        QuizAttempt.user_id == user_id,
        Quiz.user_id == user_id,
        QuizAttempt.status == QUIZ_ATTEMPT_SUBMITTED,
        QuizAttempt.submitted_at.is_not(None),
        QuizAttempt.submitted_at >= start_at,
        QuizAttempt.submitted_at < end_at,
        QuizAnswer.is_correct.is_not(None),
    ]
    if subject_id is not None:
        attempt_query = attempt_query.join(
            Lecture, Quiz.lecture_id == Lecture.id
        ).join(Subject, Lecture.subject_id == Subject.id)
        answer_query = answer_query.join(
            Lecture, Quiz.lecture_id == Lecture.id
        ).join(Subject, Lecture.subject_id == Subject.id)
        subject_conditions = [Subject.user_id == user_id, Subject.id == subject_id]
        attempt_conditions.extend(subject_conditions)
        answer_conditions.extend(subject_conditions)
    attempt_row = db.execute(
        attempt_query.where(*attempt_conditions)
    ).one()
    answer_row = db.execute(answer_query.where(*answer_conditions)).one()
    return attempt_row, answer_row


def _load_quiz_by_subject(
    db: Session,
    *,
    user_id: UUID,
    subject_id: UUID | None,
    start_at: datetime,
    end_at: datetime,
) -> tuple[dict[UUID, object], dict[UUID, object]]:
    graded_attempt = (QuizAttempt.score.is_not(None)) & (
        QuizAttempt.question_count > 0
    )
    attempt_query = (
        select(
            Lecture.subject_id,
            func.count(QuizAttempt.id),
            func.avg(
                case(
                    (
                        graded_attempt,
                        QuizAttempt.score
                        * 100.0
                        / QuizAttempt.question_count,
                    ),
                    else_=None,
                )
            ),
        )
        .select_from(QuizAttempt)
        .join(Quiz, QuizAttempt.quiz_id == Quiz.id)
        .join(Lecture, Quiz.lecture_id == Lecture.id)
        .join(Subject, Lecture.subject_id == Subject.id)
        .where(
            QuizAttempt.user_id == user_id,
            Quiz.user_id == user_id,
            Subject.user_id == user_id,
            QuizAttempt.status == QUIZ_ATTEMPT_SUBMITTED,
            QuizAttempt.submitted_at.is_not(None),
            QuizAttempt.submitted_at >= start_at,
            QuizAttempt.submitted_at < end_at,
        )
        .group_by(Lecture.subject_id)
    )
    answer_query = (
        select(
            Lecture.subject_id,
            func.count(QuizAnswer.id),
            func.coalesce(
                func.sum(
                    case((QuizAnswer.is_correct.is_(True), 1), else_=0)
                ),
                0,
            ),
        )
        .select_from(QuizAnswer)
        .join(QuizAttempt, QuizAnswer.attempt_id == QuizAttempt.id)
        .join(Quiz, QuizAttempt.quiz_id == Quiz.id)
        .join(Lecture, Quiz.lecture_id == Lecture.id)
        .join(Subject, Lecture.subject_id == Subject.id)
        .where(
            QuizAttempt.user_id == user_id,
            Quiz.user_id == user_id,
            Subject.user_id == user_id,
            QuizAttempt.status == QUIZ_ATTEMPT_SUBMITTED,
            QuizAttempt.submitted_at.is_not(None),
            QuizAttempt.submitted_at >= start_at,
            QuizAttempt.submitted_at < end_at,
            QuizAnswer.is_correct.is_not(None),
        )
        .group_by(Lecture.subject_id)
    )
    if subject_id is not None:
        attempt_query = attempt_query.where(Subject.id == subject_id)
        answer_query = answer_query.where(Subject.id == subject_id)
    attempts = {
        row[0]: (row[1], row[2])
        for row in db.execute(attempt_query).all()
    }
    answers = {
        row[0]: (row[1], row[2])
        for row in db.execute(answer_query).all()
    }
    return attempts, answers


def _load_flashcard_overall(
    db: Session,
    *,
    user_id: UUID,
    subject_id: UUID | None,
    start_at: datetime,
    end_at: datetime,
    now_utc: datetime,
    current_day_start_utc: datetime,
) -> tuple[object, list[tuple[str, int]], object]:
    review_query = (
        select(
            func.count(FlashcardReview.id),
            func.count(distinct(FlashcardReview.flashcard_id)),
        )
        .select_from(FlashcardReview)
        .join(Flashcard, FlashcardReview.flashcard_id == Flashcard.id)
    )
    rating_query = (
        select(FlashcardReview.rating, func.count(FlashcardReview.id))
        .select_from(FlashcardReview)
        .join(Flashcard, FlashcardReview.flashcard_id == Flashcard.id)
    )
    review_conditions = [
        FlashcardReview.user_id == user_id,
        Flashcard.user_id == user_id,
        FlashcardReview.reviewed_at >= start_at,
        FlashcardReview.reviewed_at < end_at,
    ]
    due_query = select(
        func.coalesce(
            func.sum(
                case((Flashcard.due_at <= now_utc, 1), else_=0)
            ),
            0,
        ),
        func.coalesce(
            func.sum(
                case((Flashcard.due_at < current_day_start_utc, 1), else_=0)
            ),
            0,
        ),
    ).select_from(Flashcard)
    due_conditions = [Flashcard.user_id == user_id]
    if subject_id is not None:
        review_query = review_query.join(
            Lecture, Flashcard.lecture_id == Lecture.id
        ).join(Subject, Lecture.subject_id == Subject.id)
        rating_query = rating_query.join(
            Lecture, Flashcard.lecture_id == Lecture.id
        ).join(Subject, Lecture.subject_id == Subject.id)
        due_query = due_query.join(
            Lecture, Flashcard.lecture_id == Lecture.id
        ).join(Subject, Lecture.subject_id == Subject.id)
        subject_conditions = [Subject.user_id == user_id, Subject.id == subject_id]
        review_conditions.extend(subject_conditions)
        due_conditions.extend(subject_conditions)
    review_row = db.execute(
        review_query.where(*review_conditions)
    ).one()
    rating_rows = [
        (row[0], row[1])
        for row in db.execute(
            rating_query.where(*review_conditions).group_by(
                FlashcardReview.rating
            )
        ).all()
    ]
    due_row = db.execute(due_query.where(*due_conditions)).one()
    return review_row, rating_rows, due_row


def _load_flashcards_by_subject(
    db: Session,
    *,
    user_id: UUID,
    subject_id: UUID | None,
    start_at: datetime,
    end_at: datetime,
    now_utc: datetime,
    current_day_start_utc: datetime,
) -> tuple[
    dict[UUID, object],
    dict[UUID, list[tuple[str, int]]],
    dict[UUID, object],
]:
    review_query = (
        select(
            Lecture.subject_id,
            func.count(FlashcardReview.id),
            func.count(distinct(FlashcardReview.flashcard_id)),
        )
        .select_from(FlashcardReview)
        .join(Flashcard, FlashcardReview.flashcard_id == Flashcard.id)
        .join(Lecture, Flashcard.lecture_id == Lecture.id)
        .join(Subject, Lecture.subject_id == Subject.id)
        .where(
            FlashcardReview.user_id == user_id,
            Flashcard.user_id == user_id,
            Subject.user_id == user_id,
            FlashcardReview.reviewed_at >= start_at,
            FlashcardReview.reviewed_at < end_at,
        )
        .group_by(Lecture.subject_id)
    )
    rating_query = (
        select(
            Lecture.subject_id,
            FlashcardReview.rating,
            func.count(FlashcardReview.id),
        )
        .select_from(FlashcardReview)
        .join(Flashcard, FlashcardReview.flashcard_id == Flashcard.id)
        .join(Lecture, Flashcard.lecture_id == Lecture.id)
        .join(Subject, Lecture.subject_id == Subject.id)
        .where(
            FlashcardReview.user_id == user_id,
            Flashcard.user_id == user_id,
            Subject.user_id == user_id,
            FlashcardReview.reviewed_at >= start_at,
            FlashcardReview.reviewed_at < end_at,
        )
        .group_by(Lecture.subject_id, FlashcardReview.rating)
    )
    due_query = (
        select(
            Lecture.subject_id,
            func.coalesce(
                func.sum(
                    case((Flashcard.due_at <= now_utc, 1), else_=0)
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (Flashcard.due_at < current_day_start_utc, 1),
                        else_=0,
                    )
                ),
                0,
            ),
        )
        .select_from(Flashcard)
        .join(Lecture, Flashcard.lecture_id == Lecture.id)
        .join(Subject, Lecture.subject_id == Subject.id)
        .where(
            Flashcard.user_id == user_id,
            Subject.user_id == user_id,
        )
        .group_by(Lecture.subject_id)
    )
    if subject_id is not None:
        review_query = review_query.where(Subject.id == subject_id)
        rating_query = rating_query.where(Subject.id == subject_id)
        due_query = due_query.where(Subject.id == subject_id)
    reviews = {
        row[0]: (row[1], row[2])
        for row in db.execute(review_query).all()
    }
    ratings: dict[UUID, list[tuple[str, int]]] = {}
    for row in db.execute(rating_query).all():
        ratings.setdefault(row[0], []).append((row[1], row[2]))
    due = {
        row[0]: (row[1], row[2])
        for row in db.execute(due_query).all()
    }
    return reviews, ratings, due


def _load_revision_overall(
    db: Session,
    *,
    user_id: UUID,
    subject_id: UUID | None,
) -> list[tuple[str, int]]:
    query = (
        select(RevisionTask.status, func.count(RevisionTask.id))
        .select_from(RevisionTask)
        .join(RevisionPlan, RevisionTask.revision_plan_id == RevisionPlan.id)
        .where(RevisionPlan.user_id == user_id)
    )
    if subject_id is not None:
        query = query.join(
            Subject, RevisionPlan.subject_id == Subject.id
        ).where(
            Subject.user_id == user_id,
            Subject.id == subject_id,
        )
    return [
        (row[0], row[1])
        for row in db.execute(query.group_by(RevisionTask.status)).all()
    ]


def _load_revision_by_subject(
    db: Session,
    *,
    user_id: UUID,
    subject_id: UUID | None,
) -> dict[UUID, list[tuple[str, int]]]:
    query = (
        select(
            RevisionPlan.subject_id,
            RevisionTask.status,
            func.count(RevisionTask.id),
        )
        .select_from(RevisionTask)
        .join(RevisionPlan, RevisionTask.revision_plan_id == RevisionPlan.id)
        .join(Subject, RevisionPlan.subject_id == Subject.id)
        .where(
            RevisionPlan.user_id == user_id,
            Subject.user_id == user_id,
        )
    )
    if subject_id is not None:
        query = query.where(Subject.id == subject_id)
    grouped: dict[UUID, list[tuple[str, int]]] = {}
    for row in db.execute(
        query.group_by(RevisionPlan.subject_id, RevisionTask.status)
    ).all():
        grouped.setdefault(row[0], []).append((row[1], row[2]))
    return grouped


def _classification_expression() -> object:
    return case(
        (
            TopicPerformance.evidence_count < MIN_TOPIC_EVIDENCE,
            CLASSIFICATION_INSUFFICIENT,
        ),
        (
            TopicPerformance.mastery_score < WEAK_THRESHOLD,
            CLASSIFICATION_WEAK,
        ),
        (
            TopicPerformance.mastery_score < DEVELOPING_THRESHOLD,
            CLASSIFICATION_DEVELOPING,
        ),
        else_=CLASSIFICATION_STRONG,
    )


def _load_gaps_overall(
    db: Session,
    *,
    user_id: UUID,
    subject_id: UUID | None,
) -> list[tuple[str, int]]:
    expression = _classification_expression()
    query = select(expression, func.count(TopicPerformance.id)).where(
        TopicPerformance.user_id == user_id
    )
    if subject_id is not None:
        query = query.where(TopicPerformance.subject_id == subject_id)
    return [
        (row[0], row[1])
        for row in db.execute(query.group_by(expression)).all()
    ]


def _load_gaps_by_subject(
    db: Session,
    *,
    user_id: UUID,
    subject_id: UUID | None,
) -> dict[UUID, list[tuple[str, int]]]:
    expression = _classification_expression()
    query = (
        select(
            TopicPerformance.subject_id,
            expression,
            func.count(TopicPerformance.id),
        )
        .select_from(TopicPerformance)
        .join(Subject, TopicPerformance.subject_id == Subject.id)
        .where(
            TopicPerformance.user_id == user_id,
            Subject.user_id == user_id,
        )
    )
    if subject_id is not None:
        query = query.where(Subject.id == subject_id)
    grouped: dict[UUID, list[tuple[str, int]]] = {}
    for row in db.execute(
        query.group_by(TopicPerformance.subject_id, expression)
    ).all():
        grouped.setdefault(row[0], []).append((row[1], row[2]))
    return grouped


def _load_timeline(
    db: Session,
    *,
    user_id: UUID,
    subject_id: UUID | None,
    start_at: datetime,
    end_at: datetime,
    start_date: date,
    end_date: date,
    tz: timezone | ZoneInfo,
) -> list[LearningActivityDay]:
    buckets: dict[date, list[int]] = {}
    current = start_date
    while current <= end_date:
        buckets[current] = [0, 0, 0]
        current += timedelta(days=1)

    quiz_query = (
        select(QuizAttempt.submitted_at)
        .select_from(QuizAttempt)
        .join(Quiz, QuizAttempt.quiz_id == Quiz.id)
        .where(
            QuizAttempt.user_id == user_id,
            Quiz.user_id == user_id,
            QuizAttempt.status == QUIZ_ATTEMPT_SUBMITTED,
            QuizAttempt.submitted_at.is_not(None),
            QuizAttempt.submitted_at >= start_at,
            QuizAttempt.submitted_at < end_at,
        )
    )
    review_query = (
        select(FlashcardReview.reviewed_at)
        .select_from(FlashcardReview)
        .join(Flashcard, FlashcardReview.flashcard_id == Flashcard.id)
        .where(
            FlashcardReview.user_id == user_id,
            Flashcard.user_id == user_id,
            FlashcardReview.reviewed_at >= start_at,
            FlashcardReview.reviewed_at < end_at,
        )
    )
    task_query = (
        select(RevisionTask.completed_at)
        .select_from(RevisionTask)
        .join(RevisionPlan, RevisionTask.revision_plan_id == RevisionPlan.id)
        .where(
            RevisionPlan.user_id == user_id,
            RevisionTask.status == REVISION_TASK_COMPLETED,
            RevisionTask.completed_at.is_not(None),
            RevisionTask.completed_at >= start_at,
            RevisionTask.completed_at < end_at,
        )
    )
    if subject_id is not None:
        quiz_query = quiz_query.join(
            Lecture, Quiz.lecture_id == Lecture.id
        ).join(Subject, Lecture.subject_id == Subject.id).where(
            Subject.user_id == user_id,
            Subject.id == subject_id,
        )
        review_query = review_query.join(
            Lecture, Flashcard.lecture_id == Lecture.id
        ).join(Subject, Lecture.subject_id == Subject.id).where(
            Subject.user_id == user_id,
            Subject.id == subject_id,
        )
        task_query = task_query.where(RevisionPlan.subject_id == subject_id)

    for row in db.execute(quiz_query).all():
        local_date = row[0].astimezone(tz).date()
        bucket = buckets.get(local_date)
        if bucket is not None:
            bucket[0] += 1
    for row in db.execute(review_query).all():
        local_date = row[0].astimezone(tz).date()
        bucket = buckets.get(local_date)
        if bucket is not None:
            bucket[1] += 1
    for row in db.execute(task_query).all():
        local_date = row[0].astimezone(tz).date()
        bucket = buckets.get(local_date)
        if bucket is not None:
            bucket[2] += 1

    return [
        LearningActivityDay(
            activity_date=activity_date,
            quiz_attempts=counts[0],
            flashcard_reviews=counts[1],
            completed_revision_tasks=counts[2],
            total_events=counts[0] + counts[1] + counts[2],
        )
        for activity_date, counts in buckets.items()
    ]


def get_learning_analytics(
    db: Session,
    user_id: UUID,
    *,
    period_days: int = DEFAULT_ANALYTICS_PERIOD_DAYS,
    subject_id: UUID | None = None,
    now: datetime | None = None,
) -> LearningAnalyticsResult:
    """Build owner-scoped read-only learning analytics for a bounded period."""

    try:
        validated_days = _validate_period_days(period_days)
        now_utc = _normalize_now(now)
        stored_timezone = db.scalar(
            select(User.timezone).where(User.id == user_id)
        )
        tz, timezone_name, timezone_fallback = _resolve_timezone(
            stored_timezone
        )
        if subject_id is not None:
            owned_subject = db.scalar(
                select(Subject.id).where(
                    Subject.id == subject_id,
                    Subject.user_id == user_id,
                )
            )
            if owned_subject is None:
                raise AnalyticsScopeNotFound

        end_local_date = now_utc.astimezone(tz).date()
        start_local_date = end_local_date - timedelta(days=validated_days - 1)
        start_at = datetime.combine(
            start_local_date,
            time.min,
            tzinfo=tz,
        ).astimezone(timezone.utc)
        end_at = datetime.combine(
            end_local_date + timedelta(days=1),
            time.min,
            tzinfo=tz,
        ).astimezone(timezone.utc)
        current_day_start_utc = datetime.combine(
            end_local_date,
            time.min,
            tzinfo=tz,
        ).astimezone(timezone.utc)

        period = AnalyticsPeriodResult(
            period_days=validated_days,
            start_date=start_local_date,
            end_date=end_local_date,
            start_at=start_at,
            end_at=end_at,
            timezone=timezone_name,
            timezone_fallback=timezone_fallback,
        )

        quiz_attempt_row, quiz_answer_row = _load_quiz_overall(
            db,
            user_id=user_id,
            subject_id=subject_id,
            start_at=start_at,
            end_at=end_at,
        )
        quiz_by_subject, answers_by_subject = _load_quiz_by_subject(
            db,
            user_id=user_id,
            subject_id=subject_id,
            start_at=start_at,
            end_at=end_at,
        )

        (
            review_row,
            rating_rows,
            due_row,
        ) = _load_flashcard_overall(
            db,
            user_id=user_id,
            subject_id=subject_id,
            start_at=start_at,
            end_at=end_at,
            now_utc=now_utc,
            current_day_start_utc=current_day_start_utc,
        )
        (
            reviews_by_subject,
            ratings_by_subject,
            due_by_subject,
        ) = _load_flashcards_by_subject(
            db,
            user_id=user_id,
            subject_id=subject_id,
            start_at=start_at,
            end_at=end_at,
            now_utc=now_utc,
            current_day_start_utc=current_day_start_utc,
        )

        revision_rows = _load_revision_overall(
            db,
            user_id=user_id,
            subject_id=subject_id,
        )
        revision_by_subject = _load_revision_by_subject(
            db,
            user_id=user_id,
            subject_id=subject_id,
        )
        gap_rows = _load_gaps_overall(
            db,
            user_id=user_id,
            subject_id=subject_id,
        )
        gaps_by_subject = _load_gaps_by_subject(
            db,
            user_id=user_id,
            subject_id=subject_id,
        )

        overall = OverallAnalyticsSummary(
            quizzes=_build_quiz_summary(
                quiz_attempt_row,
                quiz_answer_row,
            ),
            flashcards=_build_flashcard_summary(
                review_row,
                rating_rows,
                due_row,
            ),
            revision=_build_revision_progress(revision_rows),
        )
        learning_gaps = _build_gap_distribution(gap_rows)

        subject_query = select(Subject.id, Subject.name).where(
            Subject.user_id == user_id
        )
        if subject_id is not None:
            subject_query = subject_query.where(Subject.id == subject_id)
        subject_rows = db.execute(
            subject_query.order_by(Subject.name.asc(), Subject.id.asc())
        ).all()
        subjects = [
            SubjectAnalyticsResult(
                subject_id=row[0],
                subject_name=row[1],
                quizzes=_build_quiz_summary(
                    quiz_by_subject.get(row[0], (0, None)),
                    answers_by_subject.get(row[0], (0, 0)),
                ),
                flashcards=_build_flashcard_summary(
                    reviews_by_subject.get(row[0], (0, 0)),
                    ratings_by_subject.get(row[0], []),
                    due_by_subject.get(row[0], (0, 0)),
                ),
                revision=_build_revision_progress(
                    revision_by_subject.get(row[0], [])
                ),
                learning_gaps=_build_gap_distribution(
                    gaps_by_subject.get(row[0], [])
                ),
            )
            for row in subject_rows
        ]
        activity_timeline = _load_timeline(
            db,
            user_id=user_id,
            subject_id=subject_id,
            start_at=start_at,
            end_at=end_at,
            start_date=start_local_date,
            end_date=end_local_date,
            tz=tz,
        )
        return LearningAnalyticsResult(
            period=period,
            overall=overall,
            learning_gaps=learning_gaps,
            subjects=subjects,
            activity_timeline=activity_timeline,
        )
    except (AnalyticsRequestError, AnalyticsScopeNotFound):
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise AnalyticsPersistenceError from None
