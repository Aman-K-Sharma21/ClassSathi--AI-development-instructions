from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

LearningGapClassification = Literal[
    "weak",
    "developing",
    "strong",
    "insufficient_evidence",
]


class LearningGapDetectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_id: UUID | None = None
    lecture_id: UUID | None = None


class LearningGapItem(BaseModel):
    topic_key: str
    topic_name: str
    subject_id: UUID | None
    mastery_score: float = Field(ge=0, le=1)
    classification: LearningGapClassification
    evidence_count: int = Field(ge=0)
    quiz_evidence_count: int | None = Field(default=None, ge=0)
    flashcard_evidence_count: int | None = Field(default=None, ge=0)
    weak_reason: str | None
    last_assessed_at: datetime | None


class LearningGapDetectionData(BaseModel):
    items: list[LearningGapItem]


class LearningGapDetectionResponse(BaseModel):
    data: LearningGapDetectionData


class LearningPagination(BaseModel):
    limit: int
    offset: int
    total: int


class LearningGapListData(BaseModel):
    items: list[LearningGapItem]
    pagination: LearningPagination


class LearningGapListResponse(BaseModel):
    data: LearningGapListData
