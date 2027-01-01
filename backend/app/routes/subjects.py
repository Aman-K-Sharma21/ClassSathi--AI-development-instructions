from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.dependencies import get_audio_storage, get_current_user
from app.core.rate_limit import enforce_rate_limit
from app.core.exceptions import APIError
from app.database import get_db
from app.models import User
from app.services.file_service import AudioStorage
from app.schemas.subject import (
    SubjectCreateRequest,
    SubjectListData,
    SubjectListResponse,
    SubjectPagination,
    SubjectResponse,
    SubjectResponseEnvelope,
    SubjectUpdateRequest,
)
from app.services.subject_service import (
    SubjectNameConflict,
    SubjectNotFound,
    SubjectPersistenceError,
    SubjectStorageUnavailable,
    create_subject,
    delete_subject,
    get_subject,
    list_subjects,
    update_subject,
)

router = APIRouter(
    prefix="/subjects",
    tags=["Subjects"],
    dependencies=[Depends(enforce_rate_limit)],
)


@router.post(
    "",
    response_model=SubjectResponseEnvelope,
    status_code=201,
    summary="Create a subject",
)
def create_subject_route(
    payload: SubjectCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SubjectResponseEnvelope:
    try:
        subject = create_subject(
            db,
            user.id,
            name=payload.name,
            description=payload.description,
            color=payload.color,
        )
    except SubjectNameConflict:
        raise APIError(
            409,
            "subject_name_conflict",
            "A subject with this name already exists.",
        ) from None
    except SubjectPersistenceError:
        raise _internal_subject_error() from None
    return SubjectResponseEnvelope(data=SubjectResponse.model_validate(subject))


@router.get(
    "",
    response_model=SubjectListResponse,
    summary="List the current user's subjects",
)
def list_subjects_route(
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    _: None = Depends(enforce_rate_limit),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SubjectListResponse:
    try:
        subjects, total = list_subjects(
            db,
            user.id,
            limit=limit,
            offset=offset,
        )
    except SubjectPersistenceError:
        raise _internal_subject_error() from None
    return SubjectListResponse(
        data=SubjectListData(
            items=[SubjectResponse.model_validate(subject) for subject in subjects],
            pagination=SubjectPagination(limit=limit, offset=offset, total=total),
        )
    )


@router.get(
    "/{subject_id}",
    response_model=SubjectResponseEnvelope,
    summary="Get an owned subject",
)
def get_subject_route(
    subject_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SubjectResponseEnvelope:
    try:
        subject = get_subject(db, user.id, subject_id)
    except SubjectNotFound:
        raise _subject_not_found() from None
    except SubjectPersistenceError:
        raise _internal_subject_error() from None
    return SubjectResponseEnvelope(data=SubjectResponse.model_validate(subject))


@router.patch(
    "/{subject_id}",
    response_model=SubjectResponseEnvelope,
    summary="Update an owned subject",
)
def update_subject_route(
    subject_id: UUID,
    payload: SubjectUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SubjectResponseEnvelope:
    try:
        subject = update_subject(
            db,
            user.id,
            subject_id,
            payload.model_dump(exclude_unset=True),
        )
    except SubjectNotFound:
        raise _subject_not_found() from None
    except SubjectNameConflict:
        raise APIError(
            409,
            "subject_name_conflict",
            "A subject with this name already exists.",
        ) from None
    except SubjectPersistenceError:
        raise _internal_subject_error() from None
    return SubjectResponseEnvelope(data=SubjectResponse.model_validate(subject))


@router.delete(
    "/{subject_id}",
    status_code=204,
    response_model=None,
    responses={204: {"description": "No content"}},
    summary="Delete an owned subject",
)
def delete_subject_route(
    subject_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    storage: AudioStorage = Depends(get_audio_storage),
) -> Response:
    try:
        delete_subject(db, user.id, subject_id, storage=storage)
    except SubjectNotFound:
        raise _subject_not_found() from None
    except SubjectStorageUnavailable:
        raise APIError(
            503,
            "storage_unavailable",
            "Subject audio cleanup is temporarily unavailable.",
        ) from None
    except SubjectPersistenceError:
        raise _internal_subject_error() from None
    return Response(status_code=204)


def _subject_not_found() -> APIError:
    return APIError(404, "not_found", "Subject not found.")


def _internal_subject_error() -> APIError:
    return APIError(500, "internal_error", "The subject operation failed.")