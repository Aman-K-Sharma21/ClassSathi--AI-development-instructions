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

MIN_FLASHCARDS = 1
MAX_FLASHCARDS = 20
DEFAULT_FLASHCARDS = 10
MIN_FLASHCARD_SOURCE_REFS = 1
MAX_FLASHCARD_SOURCE_REFS = 10
MAX_FLASHCARD_FRONT_LENGTH = 500
MAX_FLASHCARD_BACK_LENGTH = 2000


def _normalize_required_text(value: object) -> object:
    if not isinstance(value, str):
        return value
    normalized = value.strip()
    if not normalized:
        raise ValueError("must not be blank")
    if "\x00" in normalized:
        raise ValueError("must not contain null characters")
    return normalized


def _comparison_key(value: str) -> str:
    without_punctuation = re.sub(r"[^\w\s]", " ", value.casefold())
    return " ".join(without_punctuation.split())


class GeneratedFlashcardSourceRef(BaseModel):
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
    def require_ordered_bounds(self) -> "GeneratedFlashcardSourceRef":
        if self.end_seconds <= self.start_seconds:
            raise ValueError("end_seconds must be greater than start_seconds")
        return self


class GeneratedFlashcard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    front: str = Field(min_length=1, max_length=MAX_FLASHCARD_FRONT_LENGTH)
    back: str = Field(min_length=1, max_length=MAX_FLASHCARD_BACK_LENGTH)
    source_refs: list[GeneratedFlashcardSourceRef] = Field(
        min_length=MIN_FLASHCARD_SOURCE_REFS,
        max_length=MAX_FLASHCARD_SOURCE_REFS,
    )

    @field_validator("front", "back", mode="before")
    @classmethod
    def normalize_text(cls, value: object) -> object:
        return _normalize_required_text(value)


class GeneratedFlashcards(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cards: list[GeneratedFlashcard] = Field(
        min_length=MIN_FLASHCARDS,
        max_length=MAX_FLASHCARDS,
    )

    @model_validator(mode="after")
    def reject_duplicate_cards(self) -> "GeneratedFlashcards":
        seen_fronts: set[str] = set()
        for card in self.cards:
            front_key = _comparison_key(card.front)
            if front_key in seen_fronts:
                raise ValueError("cards must not be duplicates")
            seen_fronts.add(front_key)
        return self


class FlashcardGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int = Field(
        default=DEFAULT_FLASHCARDS,
        ge=MIN_FLASHCARDS,
        le=MAX_FLASHCARDS,
    )

    @field_validator("count", mode="before")
    @classmethod
    def reject_boolean_count(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("count must be an integer")
        return value


class FlashcardSourceRefResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_seconds: float
    end_seconds: float


class FlashcardResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    lecture_id: UUID | None
    front: str
    back: str
    due_at: datetime
    source_refs: list[FlashcardSourceRefResponse]


class FlashcardResponseEnvelope(BaseModel):
    data: FlashcardResponse


class FlashcardPagination(BaseModel):
    limit: int
    offset: int
    total: int


class FlashcardListData(BaseModel):
    items: list[FlashcardResponse]
    pagination: FlashcardPagination


class FlashcardListResponse(BaseModel):
    data: FlashcardListData


class FlashcardGenerateData(BaseModel):
    items: list[FlashcardResponse]


class FlashcardGenerateResponse(BaseModel):
    data: FlashcardGenerateData


FlashcardReviewRating = Literal["again", "hard", "good", "easy"]


class FlashcardReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: FlashcardReviewRating


class FlashcardReviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_id: UUID
    flashcard_id: UUID
    rating: FlashcardReviewRating
    reviewed_at: datetime
    due_at: datetime
    interval_days: int = Field(ge=1)


class FlashcardReviewResponseEnvelope(BaseModel):
    data: FlashcardReviewResponse


class FlashcardReviewHistoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: FlashcardReviewRating
    reviewed_at: datetime
    interval_days_after: int = Field(ge=1)
    due_at_after: datetime


class FlashcardReviewHistoryData(BaseModel):
    items: list[FlashcardReviewHistoryItem]
    pagination: FlashcardPagination


class FlashcardReviewHistoryResponse(BaseModel):
    data: FlashcardReviewHistoryData


class FlashcardProgressSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_flashcards: int = Field(ge=0)
    due_flashcards: int = Field(ge=0)
    upcoming_flashcards: int = Field(ge=0)
    total_reviews: int = Field(ge=0)
    reviews_today: int = Field(ge=0)
    reviewed_flashcards: int = Field(ge=0)


class FlashcardProgressSummaryResponse(BaseModel):
    data: FlashcardProgressSummary
