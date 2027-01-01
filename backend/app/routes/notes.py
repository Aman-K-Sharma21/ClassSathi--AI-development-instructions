from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.dependencies import get_current_user
from app.core.exceptions import APIError
from app.core.rate_limit import enforce_rate_limit
from app.database import get_db
from app.models import User
from app.schemas.note import (
    NoteGenerateRequest,
    NoteGenerateResponse,
    NoteGenerateResponseEnvelope,
    NoteListData,
    NoteListResponse,
    NotePagination,
    NoteResponse,
    NoteResponseEnvelope,
)
from app.services.notes_service import (
    NoteNotFound,
    NotePersistenceError,
    NotesLectureNotFound,
    NotesProcessingConflict,
    TranscriptNotReady,
    get_note,
    list_notes,
    request_notes_regeneration,
)

router = APIRouter(tags=["Notes"], dependencies=[Depends(enforce_rate_limit)])


@router.get(
    "/lectures/{lecture_id}/notes",
    response_model=NoteListResponse,
    summary="List notes versions for an owned lecture",
)
def list_notes_route(
    lecture_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> NoteListResponse:
    try:
        notes, total = list_notes(
            db,
            user.id,
            lecture_id,
            limit=limit,
            offset=offset,
        )
    except NotesLectureNotFound:
        raise _lecture_not_found() from None
    except NotePersistenceError:
        raise _internal_note_error() from None
    return NoteListResponse(
        data=NoteListData(
            items=[NoteResponse.model_validate(note) for note in notes],
            pagination=NotePagination(limit=limit, offset=offset, total=total),
        )
    )


@router.get(
    "/notes/{note_id}",
    response_model=NoteResponseEnvelope,
    summary="Get an owned note",
)
def get_note_route(
    note_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> NoteResponseEnvelope:
    try:
        note = get_note(db, user.id, note_id)
    except NoteNotFound:
        raise _note_not_found() from None
    except NotePersistenceError:
        raise _internal_note_error() from None
    return NoteResponseEnvelope(data=NoteResponse.model_validate(note))


@router.post(
    "/lectures/{lecture_id}/notes/generate",
    response_model=NoteGenerateResponseEnvelope,
    status_code=202,
    summary="Request notes regeneration from the latest transcript",
)
def generate_notes_route(
    lecture_id: UUID,
    payload: NoteGenerateRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> NoteGenerateResponseEnvelope:
    request = payload or NoteGenerateRequest()
    try:
        lecture = request_notes_regeneration(
            db,
            user.id,
            lecture_id,
            include_definitions=request.include_definitions,
        )
    except NotesLectureNotFound:
        raise _lecture_not_found() from None
    except TranscriptNotReady:
        raise APIError(
            409,
            "transcript_not_ready",
            "A valid transcript is required before notes can be generated.",
        ) from None
    except NotesProcessingConflict:
        raise APIError(
            409,
            "processing_in_progress",
            "Lecture processing is already in progress.",
        ) from None
    except NotePersistenceError:
        raise _internal_note_error() from None
    return NoteGenerateResponseEnvelope(
        data=NoteGenerateResponse(
            lecture_id=lecture.id,
            status="queued",
            status_url=(
                f"{settings.api_v1_prefix}/lectures/{lecture.id}/processing"
            ),
        )
    )


def _lecture_not_found() -> APIError:
    return APIError(404, "not_found", "Lecture not found.")


def _note_not_found() -> APIError:
    return APIError(404, "not_found", "Note not found.")


def _internal_note_error() -> APIError:
    return APIError(500, "internal_error", "The notes operation failed.")
