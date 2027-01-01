from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.exceptions import APIError
from app.core.rate_limit import enforce_rate_limit
from app.database import get_db
from app.models import User
from app.schemas.analytics import (
    AnalyticsPeriodResponse,
    FlashcardAnalyticsResponse,
    FlashcardRatingCountsResponse,
    LearningActivityDayResponse,
    LearningAnalyticsData,
    LearningAnalyticsOverviewResponse,
    LearningGapDistributionResponse,
    OverallAnalyticsResponse,
    QuizAnalyticsResponse,
    RevisionProgressResponse,
    SubjectAnalyticsResponse,
)
from app.services.analytics_service import (
    DEFAULT_ANALYTICS_PERIOD_DAYS,
    VALID_ANALYTICS_PERIOD_DAYS,
    AnalyticsPeriodResult,
    AnalyticsPersistenceError,
    AnalyticsRequestError,
    AnalyticsScopeNotFound,
    FlashcardAnalyticsSummary,
    LearningActivityDay,
    LearningAnalyticsResult,
    LearningGapDistribution,
    OverallAnalyticsSummary,
    QuizAnalyticsSummary,
    RevisionProgressSummary,
    SubjectAnalyticsResult,
    get_learning_analytics,
)

router = APIRouter(tags=["Analytics"], dependencies=[Depends(enforce_rate_limit)])


@router.get(
    "/analytics/overview",
    response_model=LearningAnalyticsOverviewResponse,
    summary="Get caller-owned learning analytics overview",
)
def get_learning_analytics_overview_route(
    period_days: Annotated[int, Query()] = DEFAULT_ANALYTICS_PERIOD_DAYS,
    subject_id: UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> LearningAnalyticsOverviewResponse:
    if period_days not in VALID_ANALYTICS_PERIOD_DAYS:
        raise _analytics_validation_error()
    try:
        result = get_learning_analytics(
            db,
            user.id,
            period_days=period_days,
            subject_id=subject_id,
        )
    except AnalyticsScopeNotFound:
        raise _analytics_not_found() from None
    except AnalyticsRequestError:
        raise _analytics_validation_error() from None
    except AnalyticsPersistenceError:
        raise _analytics_internal_error() from None
    return LearningAnalyticsOverviewResponse(data=_overview_data(result))


def _quiz_response(
    summary: QuizAnalyticsSummary,
) -> QuizAnalyticsResponse:
    return QuizAnalyticsResponse(
        submitted_attempts=summary.submitted_attempts,
        graded_questions=summary.graded_questions,
        correct_answers=summary.correct_answers,
        accuracy_percentage=summary.accuracy_percentage,
        average_quiz_percentage=summary.average_quiz_percentage,
    )


def _flashcard_response(
    summary: FlashcardAnalyticsSummary,
) -> FlashcardAnalyticsResponse:
    return FlashcardAnalyticsResponse(
        total_reviews=summary.total_reviews,
        rating_counts=FlashcardRatingCountsResponse(
            again=summary.rating_counts["again"],
            hard=summary.rating_counts["hard"],
            good=summary.rating_counts["good"],
            easy=summary.rating_counts["easy"],
        ),
        distinct_reviewed_flashcards=summary.distinct_reviewed_flashcards,
        due_flashcards=summary.due_flashcards,
        overdue_flashcards=summary.overdue_flashcards,
    )


def _revision_response(
    summary: RevisionProgressSummary,
) -> RevisionProgressResponse:
    return RevisionProgressResponse(
        total_tasks=summary.total_tasks,
        completed_tasks=summary.completed_tasks,
        pending_tasks=summary.pending_tasks,
        skipped_tasks=summary.skipped_tasks,
        completion_percentage=summary.completion_percentage,
    )


def _gap_response(
    distribution: LearningGapDistribution,
) -> LearningGapDistributionResponse:
    return LearningGapDistributionResponse(
        weak=distribution.weak,
        developing=distribution.developing,
        strong=distribution.strong,
        insufficient_evidence=distribution.insufficient_evidence,
        total_topics=distribution.total_topics,
    )


def _period_response(
    period: AnalyticsPeriodResult,
) -> AnalyticsPeriodResponse:
    return AnalyticsPeriodResponse(
        period_days=period.period_days,
        start_date=period.start_date,
        end_date=period.end_date,
        start_at=period.start_at,
        end_at=period.end_at,
        timezone=period.timezone,
        timezone_fallback=period.timezone_fallback,
    )


def _overall_response(
    summary: OverallAnalyticsSummary,
) -> OverallAnalyticsResponse:
    return OverallAnalyticsResponse(
        quizzes=_quiz_response(summary.quizzes),
        flashcards=_flashcard_response(summary.flashcards),
        revision=_revision_response(summary.revision),
    )


def _subject_response(
    subject: SubjectAnalyticsResult,
) -> SubjectAnalyticsResponse:
    return SubjectAnalyticsResponse(
        subject_id=subject.subject_id,
        subject_name=subject.subject_name,
        quizzes=_quiz_response(subject.quizzes),
        flashcards=_flashcard_response(subject.flashcards),
        revision=_revision_response(subject.revision),
        learning_gaps=_gap_response(subject.learning_gaps),
    )


def _activity_day_response(
    day: LearningActivityDay,
) -> LearningActivityDayResponse:
    return LearningActivityDayResponse(
        activity_date=day.activity_date,
        quiz_attempts=day.quiz_attempts,
        flashcard_reviews=day.flashcard_reviews,
        completed_revision_tasks=day.completed_revision_tasks,
        total_events=day.total_events,
    )


def _overview_data(result: LearningAnalyticsResult) -> LearningAnalyticsData:
    return LearningAnalyticsData(
        period=_period_response(result.period),
        overall=_overall_response(result.overall),
        learning_gaps=_gap_response(result.learning_gaps),
        subjects=[_subject_response(subject) for subject in result.subjects],
        activity_timeline=[
            _activity_day_response(day) for day in result.activity_timeline
        ],
    )


def _analytics_not_found() -> APIError:
    return APIError(404, "not_found", "Subject not found.")


def _analytics_validation_error() -> APIError:
    return APIError(422, "validation_error", "Request validation failed.")


def _analytics_internal_error() -> APIError:
    return APIError(
        500,
        "internal_error",
        "The analytics operation failed.",
    )
