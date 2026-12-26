from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

LectureProcessingStatus = Literal[
    "awaiting_upload",
    "queued",
    "transcribing",
    "generating_notes",
    "indexing",
    "ready",
    "failed",
]
LectureLanguage = Literal["en", "hi", "as"]


def _normalize_title(value: object) -> object:
    if isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            raise ValueError("title must not be blank")
        return normalized
    if value is None:
        raise ValueError("title must not be null")
    return value


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    return normalized or None


def _require_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("recorded_at must be a timezone-aware UTC timestamp")
    return value.astimezone(timezone.utc)


class LectureCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    recorded_at: datetime | None = None

    @field_validator("title", mode="before")
    @classmethod
    def normalize_title(cls, value: object) -> object:
        return _normalize_title(value)

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        return _normalize_optional_text(value)

    @field_validator("recorded_at")
    @classmethod
    def require_utc_recorded_at(cls, value: datetime | None) -> datetime | None:
        return _require_utc(value)


class LectureUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | SkipJsonSchema[None] = Field(
        default=None,
        min_length=1,
        max_length=200,
    )
    description: str | None = Field(default=None, max_length=5000)
    recorded_at: datetime | None = None

    @field_validator("title", mode="before")
    @classmethod
    def normalize_title(cls, value: object) -> object:
        return _normalize_title(value)

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        return _normalize_optional_text(value)

    @field_validator("recorded_at")
    @classmethod
    def require_utc_recorded_at(cls, value: datetime | None) -> datetime | None:
        return _require_utc(value)

    @model_validator(mode="after")
    def require_changes(self) -> "LectureUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("at least one lecture field must be provided")
        return self


class LectureResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    subject_id: UUID
    title: str
    description: str | None
    recorded_at: datetime | None
    processing_status: LectureProcessingStatus
    created_at: datetime
    updated_at: datetime


class LectureDetailResponse(LectureResponse):
    pass


class LectureResponseEnvelope(BaseModel):
    data: LectureResponse


class LectureDetailResponseEnvelope(BaseModel):
    data: LectureDetailResponse


class LecturePagination(BaseModel):
    limit: int
    offset: int
    total: int


class LectureListData(BaseModel):
    items: list[LectureResponse]
    pagination: LecturePagination


class LectureListResponse(BaseModel):
    data: LectureListData


class LectureAudioMetadataResponse(BaseModel):
    display_name: str
    content_type: str
    size_bytes: int
    duration_seconds: int | None
    uploaded_at: datetime


class LectureAudioUploadResponse(BaseModel):
    lecture_id: UUID
    audio: LectureAudioMetadataResponse
    processing_status: Literal["queued"]
    processing_stage: str
    processing_attempt: int
    status_url: str


class LectureAudioUploadResponseEnvelope(BaseModel):
    data: LectureAudioUploadResponse


class LectureProcessingErrorResponse(BaseModel):
    code: Literal["processing_failed"]
    message: str


class LectureProcessingResponse(BaseModel):
    lecture_id: UUID
    processing_status: LectureProcessingStatus
    processing_stage: str | None
    processing_attempt: int
    processing_updated_at: datetime | None
    error: LectureProcessingErrorResponse | None


class LectureProcessingResponseEnvelope(BaseModel):
    data: LectureProcessingResponse


class TranscriptSegmentResponse(BaseModel):
    start_seconds: float
    end_seconds: float
    text: str


class TranscriptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    lecture_id: UUID
    language: str | None
    text: str
    segments: list[TranscriptSegmentResponse]
    created_at: datetime


class TranscriptResponseEnvelope(BaseModel):
    data: TranscriptResponse