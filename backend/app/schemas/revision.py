from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

MIN_REVISION_HORIZON_DAYS = 1
MAX_REVISION_HORIZON_DAYS = 30
DEFAULT_REVISION_HORIZON_DAYS = 7

RevisionPlanStatus = Literal["active", "completed", "archived"]
RevisionTaskStatus = Literal["pending", "completed", "skipped"]
RevisionTaskPriority = Literal["high", "normal"]


class RevisionPlanGenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_id: UUID | None = None
    lecture_id: UUID | None = None
    horizon_days: int = Field(
        default=DEFAULT_REVISION_HORIZON_DAYS,
        ge=MIN_REVISION_HORIZON_DAYS,
        le=MAX_REVISION_HORIZON_DAYS,
    )

    @field_validator("horizon_days", mode="before")
    @classmethod
    def require_integer_horizon(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("horizon_days must be an integer")
        return value


class RevisionTaskStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: RevisionTaskStatus


class RevisionTaskResponse(BaseModel):
    id: UUID
    title: str
    task_type: str
    priority: RevisionTaskPriority
    description: str
    scheduled_for: date
    status: RevisionTaskStatus
    position: int = Field(ge=0)
    completed_at: datetime | None
    lecture_id: UUID | None
    lecture_title: str | None
    topic_key: str | None


class RevisionPlanSummaryResponse(BaseModel):
    id: UUID
    subject_id: UUID | None
    title: str
    start_date: date
    end_date: date
    target_date: date | None
    status: RevisionPlanStatus
    total_tasks: int = Field(ge=0)
    pending_tasks: int = Field(ge=0)
    completed_tasks: int = Field(ge=0)
    created_at: datetime
    updated_at: datetime


class RevisionPlanDetail(RevisionPlanSummaryResponse):
    tasks: list[RevisionTaskResponse]


class RevisionPlanGeneratedData(RevisionPlanDetail):
    created_tasks: int = Field(ge=0)


class RevisionPlanGenerateResponse(BaseModel):
    data: RevisionPlanGeneratedData


class RevisionPlanDetailResponse(BaseModel):
    data: RevisionPlanDetail


class RevisionPagination(BaseModel):
    limit: int
    offset: int
    total: int


class RevisionPlanListData(BaseModel):
    items: list[RevisionPlanSummaryResponse]
    pagination: RevisionPagination


class RevisionPlanListResponse(BaseModel):
    data: RevisionPlanListData


class RevisionTaskResponseEnvelope(BaseModel):
    data: RevisionTaskResponse
