from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.exceptions import APIError
from app.core.rate_limit import enforce_rate_limit
from app.database import get_db
from app.models import User
from app.schemas.revision import (
    RevisionPagination,
    RevisionPlanDetail,
    RevisionPlanDetailResponse,
    RevisionPlanGenerateResponse,
    RevisionPlanGeneratedData,
    RevisionPlanGenerationRequest,
    RevisionPlanListData,
    RevisionPlanListResponse,
    RevisionPlanStatus,
    RevisionPlanSummaryResponse,
    RevisionTaskResponse,
    RevisionTaskResponseEnvelope,
    RevisionTaskStatusUpdateRequest,
)
from app.services.revision_planner import (
    RevisionPlanNotFound,
    RevisionPlannerPersistenceError,
    RevisionPlannerRequestError,
    RevisionPlannerScopeNotFound,
    RevisionPlanResult,
    RevisionPlanSummaryResult,
    RevisionTaskNotFound,
    RevisionTaskResult,
    generate_revision_plan,
    get_revision_plan,
    list_revision_plans,
    update_revision_task_status,
)

router = APIRouter(tags=["Revision"], dependencies=[Depends(enforce_rate_limit)])


@router.post(
    "/revision/plans/generate",
    response_model=RevisionPlanGenerateResponse,
    summary="Generate or reuse an active revision plan",
)
def generate_revision_plan_route(
    payload: RevisionPlanGenerationRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> RevisionPlanGenerateResponse:
    request = payload or RevisionPlanGenerationRequest()
    try:
        result = generate_revision_plan(
            db,
            user.id,
            horizon_days=request.horizon_days,
            subject_id=request.subject_id,
            lecture_id=request.lecture_id,
        )
    except RevisionPlannerScopeNotFound:
        raise _revision_scope_not_found() from None
    except RevisionPlannerRequestError:
        raise _revision_validation_error() from None
    except RevisionPlannerPersistenceError:
        raise _revision_internal_error() from None
    return RevisionPlanGenerateResponse(data=_generated_data(result))


@router.get(
    "/revision/plans",
    response_model=RevisionPlanListResponse,
    summary="List caller-owned revision plans",
)
def list_revision_plans_route(
    status: RevisionPlanStatus | None = Query(default=None),
    subject_id: UUID | None = Query(default=None),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> RevisionPlanListResponse:
    try:
        plans, total = list_revision_plans(
            db,
            user.id,
            status=status,
            subject_id=subject_id,
            limit=limit,
            offset=offset,
        )
    except RevisionPlannerScopeNotFound:
        raise _revision_scope_not_found() from None
    except RevisionPlannerRequestError:
        raise _revision_validation_error() from None
    except RevisionPlannerPersistenceError:
        raise _revision_internal_error() from None
    return RevisionPlanListResponse(
        data=RevisionPlanListData(
            items=[_plan_summary(plan) for plan in plans],
            pagination=RevisionPagination(
                limit=limit,
                offset=offset,
                total=total,
            ),
        )
    )


@router.get(
    "/revision/plans/{plan_id}",
    response_model=RevisionPlanDetailResponse,
    summary="Get an owned revision plan and its tasks",
)
def get_revision_plan_route(
    plan_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> RevisionPlanDetailResponse:
    try:
        result = get_revision_plan(db, user.id, plan_id)
    except RevisionPlanNotFound:
        raise _revision_plan_not_found() from None
    except RevisionPlannerPersistenceError:
        raise _revision_internal_error() from None
    return RevisionPlanDetailResponse(data=_plan_detail(result))


@router.patch(
    "/revision/tasks/{task_id}",
    response_model=RevisionTaskResponseEnvelope,
    summary="Update completion status of an owned revision task",
)
def update_revision_task_status_route(
    task_id: UUID,
    payload: RevisionTaskStatusUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> RevisionTaskResponseEnvelope:
    try:
        task = update_revision_task_status(
            db,
            user.id,
            task_id,
            payload.status,
        )
    except RevisionTaskNotFound:
        raise _revision_task_not_found() from None
    except RevisionPlannerRequestError:
        raise _revision_validation_error() from None
    except RevisionPlannerPersistenceError:
        raise _revision_internal_error() from None
    return RevisionTaskResponseEnvelope(data=_task_response(task))


def _plan_fields(result: RevisionPlanResult) -> dict[str, object]:
    return {
        "id": result.plan_id,
        "subject_id": result.subject_id,
        "title": result.title,
        "start_date": result.start_date,
        "end_date": result.end_date,
        "target_date": result.target_date,
        "status": result.status,
        "total_tasks": result.total_tasks,
        "pending_tasks": result.pending_tasks,
        "completed_tasks": result.completed_tasks,
        "created_at": result.created_at,
        "updated_at": result.updated_at,
    }


def _plan_detail(result: RevisionPlanResult) -> RevisionPlanDetail:
    return RevisionPlanDetail(
        **_plan_fields(result),
        tasks=[_task_response(task) for task in result.tasks],
    )


def _generated_data(result: RevisionPlanResult) -> RevisionPlanGeneratedData:
    return RevisionPlanGeneratedData(
        **_plan_fields(result),
        tasks=[_task_response(task) for task in result.tasks],
        created_tasks=result.created_tasks,
    )


def _plan_summary(
    result: RevisionPlanSummaryResult,
) -> RevisionPlanSummaryResponse:
    return RevisionPlanSummaryResponse(
        id=result.plan_id,
        subject_id=result.subject_id,
        title=result.title,
        start_date=result.start_date,
        end_date=result.end_date,
        target_date=result.target_date,
        status=result.status,
        total_tasks=result.total_tasks,
        pending_tasks=result.pending_tasks,
        completed_tasks=result.completed_tasks,
        created_at=result.created_at,
        updated_at=result.updated_at,
    )


def _task_response(task: RevisionTaskResult) -> RevisionTaskResponse:
    return RevisionTaskResponse(
        id=task.id,
        title=task.title,
        task_type=task.task_type,
        priority=task.priority,
        description=task.description,
        scheduled_for=task.scheduled_for,
        status=task.status,
        position=task.position,
        completed_at=task.completed_at,
        lecture_id=task.lecture_id,
        lecture_title=task.lecture_title,
        topic_key=task.topic_key,
    )


def _revision_scope_not_found() -> APIError:
    return APIError(404, "not_found", "Subject or lecture not found.")


def _revision_plan_not_found() -> APIError:
    return APIError(404, "not_found", "Revision plan not found.")


def _revision_task_not_found() -> APIError:
    return APIError(404, "not_found", "Revision task not found.")


def _revision_validation_error() -> APIError:
    return APIError(422, "validation_error", "Request validation failed.")


def _revision_internal_error() -> APIError:
    return APIError(
        500,
        "internal_error",
        "The revision planner operation failed.",
    )
