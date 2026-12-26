import math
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


def _normalize_required_text(value: object) -> object:
    if not isinstance(value, str):
        return value
    normalized = value.strip()
    if not normalized:
        raise ValueError("must not be blank")
    if "\x00" in normalized:
        raise ValueError("must not contain null characters")
    return normalized


class GeneratedNoteDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    term: str = Field(min_length=1, max_length=200)
    definition: str = Field(min_length=1, max_length=1000)

    @field_validator("term", "definition", mode="before")
    @classmethod
    def normalize_text(cls, value: object) -> object:
        return _normalize_required_text(value)


class GeneratedNoteSourceRef(BaseModel):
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
    def require_ordered_bounds(self) -> "GeneratedNoteSourceRef":
        if self.end_seconds <= self.start_seconds:
            raise ValueError("end_seconds must be greater than start_seconds")
        return self


class GeneratedNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=10_000)
    key_points: list[str] = Field(min_length=1, max_length=50)
    definitions: list[GeneratedNoteDefinition] = Field(
        default_factory=list,
        max_length=50,
    )
    source_refs: list[GeneratedNoteSourceRef] = Field(
        default_factory=list,
        max_length=100,
    )

    @field_validator("summary", mode="before")
    @classmethod
    def normalize_summary(cls, value: object) -> object:
        return _normalize_required_text(value)

    @field_validator("key_points")
    @classmethod
    def normalize_key_points(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        for item in value:
            text = _normalize_required_text(item)
            if not isinstance(text, str) or len(text) > 1000:
                raise ValueError("key point must be a valid bounded string")
            normalized.append(text)
        return normalized


class NoteDefinitionResponse(BaseModel):
    term: str
    definition: str


class NoteSourceRefResponse(BaseModel):
    start_seconds: float
    end_seconds: float


class NoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    lecture_id: UUID
    summary: str
    key_points: list[str]
    definitions: list[NoteDefinitionResponse]
    source_refs: list[NoteSourceRefResponse]
    created_at: datetime


class NoteResponseEnvelope(BaseModel):
    data: NoteResponse


class NotePagination(BaseModel):
    limit: int
    offset: int
    total: int


class NoteListData(BaseModel):
    items: list[NoteResponse]
    pagination: NotePagination


class NoteListResponse(BaseModel):
    data: NoteListData


class NoteGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_definitions: bool = True


class NoteGenerateResponse(BaseModel):
    lecture_id: UUID
    status: Literal["queued"]
    status_url: str


class NoteGenerateResponseEnvelope(BaseModel):
    data: NoteGenerateResponse
