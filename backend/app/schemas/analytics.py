from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

AnalyticsPeriodDays = Literal[7, 30, 90]


class AnalyticsPeriodResponse(BaseModel):
    period_days: AnalyticsPeriodDays
    start_date: date
    end_date: date
    start_at: datetime
    end_at: datetime
    timezone: str
    timezone_fallback: bool


class QuizAnalyticsResponse(BaseModel):
    submitted_attempts: int = Field(ge=0)
    graded_questions: int = Field(ge=0)
    correct_answers: int = Field(ge=0)
    accuracy_percentage: float | None
    average_quiz_percentage: float | None


class FlashcardRatingCountsResponse(BaseModel):
    again: int = Field(ge=0)
    hard: int = Field(ge=0)
    good: int = Field(ge=0)
    easy: int = Field(ge=0)


class FlashcardAnalyticsResponse(BaseModel):
    total_reviews: int = Field(ge=0)
    rating_counts: FlashcardRatingCountsResponse
    distinct_reviewed_flashcards: int = Field(ge=0)
    due_flashcards: int = Field(ge=0)
    overdue_flashcards: int = Field(ge=0)


class RevisionProgressResponse(BaseModel):
    total_tasks: int = Field(ge=0)
    completed_tasks: int = Field(ge=0)
    pending_tasks: int = Field(ge=0)
    skipped_tasks: int = Field(ge=0)
    completion_percentage: float | None


class LearningGapDistributionResponse(BaseModel):
    weak: int = Field(ge=0)
    developing: int = Field(ge=0)
    strong: int = Field(ge=0)
    insufficient_evidence: int = Field(ge=0)
    total_topics: int = Field(ge=0)


class OverallAnalyticsResponse(BaseModel):
    quizzes: QuizAnalyticsResponse
    flashcards: FlashcardAnalyticsResponse
    revision: RevisionProgressResponse


class SubjectAnalyticsResponse(BaseModel):
    subject_id: UUID
    subject_name: str
    quizzes: QuizAnalyticsResponse
    flashcards: FlashcardAnalyticsResponse
    revision: RevisionProgressResponse
    learning_gaps: LearningGapDistributionResponse


class LearningActivityDayResponse(BaseModel):
    activity_date: date
    quiz_attempts: int = Field(ge=0)
    flashcard_reviews: int = Field(ge=0)
    completed_revision_tasks: int = Field(ge=0)
    total_events: int = Field(ge=0)


class LearningAnalyticsData(BaseModel):
    period: AnalyticsPeriodResponse
    overall: OverallAnalyticsResponse
    learning_gaps: LearningGapDistributionResponse
    subjects: list[SubjectAnalyticsResponse]
    activity_timeline: list[LearningActivityDayResponse]


class LearningAnalyticsOverviewResponse(BaseModel):
    data: LearningAnalyticsData
