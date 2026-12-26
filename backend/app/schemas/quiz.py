import math
import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

QuizDifficulty = Literal["easy", "medium", "hard", "mixed"]
QuizQuestionType = Literal["multiple_choice"]

MIN_QUIZ_QUESTIONS = 1
MAX_QUIZ_QUESTIONS = 20
DEFAULT_QUIZ_QUESTIONS = 5
MIN_QUIZ_OPTIONS = 2
MAX_QUIZ_OPTIONS = 6


def _normalize_required_text(value: object) -> object:
    if not isinstance(value, str):
        return value
    normalized = value.strip()
    if not normalized:
        raise ValueError("must not be blank")
    if "\x00" in normalized:
        raise ValueError("must not contain null characters")
    return normalized


def _normalize_optional_text(value: object) -> object:
    if value is None:
        return None
    if not isinstance(value, str):
        return value
    normalized = value.strip()
    if not normalized:
        return None
    if "\x00" in normalized:
        raise ValueError("must not contain null characters")
    return normalized


def _comparison_key(value: str) -> str:
    return " ".join(value.casefold().split())


def _prompt_key(value: str) -> str:
    without_punctuation = re.sub(r"[^\w\s]", " ", value.casefold())
    return " ".join(without_punctuation.split())


class GeneratedQuizSourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)

    @field_validator("start_seconds", "end_seconds")
    @classmethod
    def require_finite_numbers(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("timestamp must be finite")
        return float(value)

    @model_validator(mode="after")
    def require_ordered_bounds(self) -> "GeneratedQuizSourceRef":
        if self.end_seconds <= self.start_seconds:
            raise ValueError("end_seconds must be greater than start_seconds")
        return self


class GeneratedQuizQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1, max_length=2000)
    options: list[str] = Field(
        min_length=MIN_QUIZ_OPTIONS,
        max_length=MAX_QUIZ_OPTIONS,
    )
    correct_answer: str = Field(min_length=1, max_length=300)
    explanation: str | None = Field(default=None, max_length=2000)
    source_refs: list[GeneratedQuizSourceRef] = Field(
        min_length=1,
        max_length=10,
    )

    @field_validator("prompt", "correct_answer", mode="before")
    @classmethod
    def normalize_required_text(cls, value: object) -> object:
        return _normalize_required_text(value)

    @field_validator("explanation", mode="before")
    @classmethod
    def normalize_explanation(cls, value: object) -> object:
        return _normalize_optional_text(value)

    @field_validator("options")
    @classmethod
    def normalize_options(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        for value in values:
            option = _normalize_required_text(value)
            if not isinstance(option, str) or len(option) > 300:
                raise ValueError("option must be a valid bounded string")
            normalized.append(option)
        return normalized

    @model_validator(mode="after")
    def require_unique_options_and_one_correct_answer(
        self,
    ) -> "GeneratedQuizQuestion":
        option_keys = [_comparison_key(option) for option in self.options]
        if len(set(option_keys)) != len(option_keys):
            raise ValueError("options must be unique")
        correct_key = _comparison_key(self.correct_answer)
        matches = [
            option
            for option, option_key in zip(self.options, option_keys, strict=True)
            if option_key == correct_key
        ]
        if len(matches) != 1:
            raise ValueError("correct_answer must match exactly one option")
        self.correct_answer = matches[0]
        return self


class GeneratedQuiz(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: list[GeneratedQuizQuestion] = Field(
        min_length=MIN_QUIZ_QUESTIONS,
        max_length=MAX_QUIZ_QUESTIONS,
    )

    @model_validator(mode="after")
    def reject_duplicate_questions(self) -> "GeneratedQuiz":
        seen: set[str] = set()
        for question in self.questions:
            key = _prompt_key(question.prompt)
            if key in seen:
                raise ValueError("questions must not be duplicates")
            seen.add(key)
        return self


class QuizGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    question_count: int = Field(
        default=DEFAULT_QUIZ_QUESTIONS,
        ge=MIN_QUIZ_QUESTIONS,
        le=MAX_QUIZ_QUESTIONS,
    )
    difficulty: QuizDifficulty = "mixed"
    question_types: list[QuizQuestionType] = Field(
        default_factory=lambda: ["multiple_choice"],
        min_length=1,
        max_length=1,
    )

    @field_validator("title", mode="before")
    @classmethod
    def normalize_title(cls, value: object) -> object:
        return _normalize_required_text(value)

    @field_validator("question_count", mode="before")
    @classmethod
    def reject_boolean_question_count(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("question_count must be an integer")
        return value


class QuizQuestionResponse(BaseModel):
    """Student-facing quiz content. No answer key or explanation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    position: int
    question_type: QuizQuestionType
    prompt: str
    options: list[str] | None


class QuizResponse(BaseModel):
    """Student-facing quiz content. No answer keys or explanations."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    questions: list[QuizQuestionResponse]


class QuizResponseEnvelope(BaseModel):
    data: QuizResponse


class QuizListItemResponse(BaseModel):
    id: UUID
    lecture_id: UUID | None
    title: str
    question_count: int
    created_at: datetime


class QuizPagination(BaseModel):
    limit: int
    offset: int
    total: int


class QuizListData(BaseModel):
    items: list[QuizListItemResponse]
    pagination: QuizPagination


class QuizListResponse(BaseModel):
    data: QuizListData


QuizAttemptStatus = Literal["in_progress", "submitted", "expired"]


class QuizAttemptStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QuizAnswerSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: UUID
    answer: str = Field(min_length=1, max_length=300)

    @field_validator("answer", mode="before")
    @classmethod
    def normalize_answer(cls, value: object) -> object:
        return _normalize_required_text(value)


class QuizAttemptSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: list[QuizAnswerSubmission] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def reject_duplicate_question_ids(self) -> "QuizAttemptSubmitRequest":
        question_ids = [answer.question_id for answer in self.answers]
        if len(set(question_ids)) != len(question_ids):
            raise ValueError("duplicate question_id values are not allowed")
        return self


class QuizAttemptStartResponse(BaseModel):
    id: UUID
    quiz_id: UUID
    status: QuizAttemptStatus
    started_at: datetime
    question_count: int | None


class QuizAttemptStartResponseEnvelope(BaseModel):
    data: QuizAttemptStartResponse


class QuizAttemptSummaryResponse(BaseModel):
    id: UUID
    quiz_id: UUID
    status: QuizAttemptStatus
    score: float | None
    correct_count: int | None
    question_count: int | None
    started_at: datetime
    submitted_at: datetime | None


class QuizAttemptAnswerResponse(BaseModel):
    question_id: UUID
    answer: str
    is_correct: bool | None
    points_awarded: float | None
    explanation: str | None


class QuizAttemptResponse(QuizAttemptSummaryResponse):
    answers: list[QuizAttemptAnswerResponse]


class QuizAttemptResponseEnvelope(BaseModel):
    data: QuizAttemptResponse


class QuizAttemptListData(BaseModel):
    items: list[QuizAttemptSummaryResponse]
    pagination: QuizPagination


class QuizAttemptListResponse(BaseModel):
    data: QuizAttemptListData
