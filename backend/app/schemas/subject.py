from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema


def _normalize_name(value: object) -> object:
    if isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            raise ValueError("name must not be blank")
        return normalized
    if value is None:
        raise ValueError("name must not be null")
    return value


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    return normalized or None


class SubjectCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=5000)
    color: str | None = Field(default=None, max_length=16)

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, value: object) -> object:
        return _normalize_name(value)

    @field_validator("description", "color")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        return _normalize_optional_text(value)


class SubjectUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | SkipJsonSchema[None] = Field(
        default=None,
        min_length=1,
        max_length=120,
    )
    description: str | None = Field(default=None, max_length=5000)
    color: str | None = Field(default=None, max_length=16)

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, value: object) -> object:
        return _normalize_name(value)

    @field_validator("description", "color")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        return _normalize_optional_text(value)

    @model_validator(mode="after")
    def require_changes(self) -> "SubjectUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("at least one subject field must be provided")
        return self


class SubjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None
    color: str | None
    created_at: datetime
    updated_at: datetime


class SubjectResponseEnvelope(BaseModel):
    data: SubjectResponse


class SubjectPagination(BaseModel):
    limit: int
    offset: int
    total: int


class SubjectListData(BaseModel):
    items: list[SubjectResponse]
    pagination: SubjectPagination


class SubjectListResponse(BaseModel):
    data: SubjectListData