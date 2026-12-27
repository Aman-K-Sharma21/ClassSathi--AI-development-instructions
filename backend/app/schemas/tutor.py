from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

TutorMessageRole = Literal["user", "assistant"]
MAX_TUTOR_QUESTION_CHARS = 2000
MAX_TUTOR_ANSWER_CHARS = 4000
MAX_TUTOR_CITATIONS = 10


def _normalize_optional_title(value: object) -> object:
    if value is None:
        return None
    if isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            return None
        if "\x00" in normalized:
            raise ValueError("title must not contain null characters")
        return normalized
    return value


class TutorConversationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=200)

    @field_validator("title", mode="before")
    @classmethod
    def normalize_title(cls, value: object) -> object:
        return _normalize_optional_title(value)


class TutorConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    lecture_id: UUID
    title: str | None
    created_at: datetime
    updated_at: datetime


class TutorConversationResponseEnvelope(BaseModel):
    data: TutorConversationResponse


class TutorPagination(BaseModel):
    limit: int
    offset: int
    total: int


class TutorConversationListData(BaseModel):
    items: list[TutorConversationResponse]
    pagination: TutorPagination


class TutorConversationListResponse(BaseModel):
    data: TutorConversationListData


class TutorMessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    role: TutorMessageRole
    content: str
    source_refs: list[dict[str, object]] = Field(default_factory=list)
    created_at: datetime


class TutorMessageListData(BaseModel):
    items: list[TutorMessageResponse]
    pagination: TutorPagination


class TutorMessageListResponse(BaseModel):
    data: TutorMessageListData


class TutorMessageSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_TUTOR_QUESTION_CHARS)

    @field_validator("question", mode="before")
    @classmethod
    def normalize_question(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip()
            if not normalized:
                raise ValueError("question must not be blank")
            if "\x00" in normalized:
                raise ValueError("question must not contain null characters")
            return normalized
        return value


class TutorMessageExchangeData(BaseModel):
    user_message: TutorMessageResponse
    assistant_message: TutorMessageResponse
    has_relevant_context: bool


class TutorMessageExchangeResponse(BaseModel):
    data: TutorMessageExchangeData


class GeneratedTutorAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=MAX_TUTOR_ANSWER_CHARS)
    cited_passage_ids: list[str] = Field(max_length=MAX_TUTOR_CITATIONS)

    @field_validator("answer", mode="before")
    @classmethod
    def normalize_answer(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip()
            if not normalized:
                raise ValueError("answer must not be blank")
            if "\x00" in normalized:
                raise ValueError("answer must not contain null characters")
            return normalized
        return value

    @field_validator("cited_passage_ids", mode="before")
    @classmethod
    def normalize_cited_passage_ids(cls, value: object) -> object:
        if not isinstance(value, list):
            return value
        cleaned: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise ValueError("cited passage IDs must be strings")
            normalized = item.strip()
            if not normalized or "\x00" in normalized:
                raise ValueError("cited passage IDs must not be blank")
            cleaned.append(normalized)
        return cleaned
