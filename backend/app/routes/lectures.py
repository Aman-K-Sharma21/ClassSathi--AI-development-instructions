from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.dependencies import get_audio_storage, get_current_user, validate_audio_multipart
from app.core.rate_limit import enforce_rate_limit
from app.core.exceptions import APIError
from app.database import get_db
from app.models import Lecture, User
from app.services.file_service import (
    AudioDurationLimitExceeded,
    AudioExtensionContentTypeMismatch,
    AudioStorage,
    AudioStorageError,
    AudioUploadTooLarge,
    InvalidAudioFile,
    UnsupportedAudioFormat,
)
from app.schemas.lecture import (
    LectureAudioMetadataResponse,
    LectureAudioUploadResponse,
    LectureAudioUploadResponseEnvelope,
    LectureCreateRequest,
    LectureDetailResponse,
    LectureDetailResponseEnvelope,
    LectureListData,
    LectureListResponse,
    LecturePagination,
    LectureLanguage,
    LectureProcessingErrorResponse,
    LectureProcessingResponse,
    LectureProcessingResponseEnvelope,
    LectureResponse,
    LectureResponseEnvelope,
    LectureUpdateRequest,
    TranscriptResponse,
    TranscriptResponseEnvelope,
)
from app.services.lecture_service import (
    LectureNotFound,
    LecturePersistenceError,
    LectureProcessingConflict,
    LectureRetryConflict,
    LectureStorageUnavailable,
    LectureTranscriptNotFound,
    LectureTranscriptNotReady,
    create_lecture,
    delete_lecture,
    get_lecture,
    get_lecture_transcript,
    list_lectures,
    retry_failed_lecture,
    update_lecture,
    upload_lecture_audio,
)

router = APIRouter(tags=["Lectures"], dependencies=[Depends(enforce_rate_limit)])


@router.post(
    "/subjects/{subject_id}/lectures",
    response_model=LectureResponseEnvelope,
    status_code=201,
    summary="Create a lecture in an owned subject",
)
def create_lecture_route(
    subject_id: UUID,
    payload: LectureCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> LectureResponseEnvelope:
    try:
        lecture = create_lecture(
            db,
            user.id,
            subject_id,
            title=payload.title,
            description=payload.description,
            recorded_at=payload.recorded_at,
        )
    except LectureNotFound:
        raise _lecture_not_found() from None
    except LecturePersistenceError:
        raise _internal_lecture_error() from None
    return LectureResponseEnvelope(data=LectureResponse.model_validate(lecture))


@router.get(
    "/subjects/{subject_id}/lectures",
    response_model=LectureListResponse,
    summary="List lectures in an owned subject",
)
def list_lectures_route(
    subject_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> LectureListResponse:
    try:
        lectures, total = list_lectures(
            db,
            user.id,
            subject_id,
            limit=limit,
            offset=offset,
        )
    except LectureNotFound:
        raise _lecture_not_found() from None
    except LecturePersistenceError:
        raise _internal_lecture_error() from None
    return LectureListResponse(
        data=LectureListData(
            items=[LectureResponse.model_validate(lecture) for lecture in lectures],
            pagination=LecturePagination(limit=limit, offset=offset, total=total),
        )
    )


@router.get(
    "/lectures/{lecture_id}",
    response_model=LectureDetailResponseEnvelope,
    summary="Get an owned lecture",
)
def get_lecture_route(
    lecture_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> LectureDetailResponseEnvelope:
    try:
        lecture = get_lecture(db, user.id, lecture_id)
    except LectureNotFound:
        raise _lecture_not_found() from None
    except LecturePersistenceError:
        raise _internal_lecture_error() from None
    return LectureDetailResponseEnvelope(
        data=LectureDetailResponse.model_validate(lecture),
    )


@router.get(
    "/lectures/{lecture_id}/processing",
    response_model=LectureProcessingResponseEnvelope,
    summary="Get an owned lecture's processing status",
)
def get_lecture_processing_route(
    lecture_id: UUID,
    request: Request,
    _: None = Depends(enforce_rate_limit),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> LectureProcessingResponseEnvelope:
    try:
        lecture = get_lecture(db, user.id, lecture_id)
    except LectureNotFound:
        raise _lecture_not_found() from None
    except LecturePersistenceError:
        raise _internal_lecture_error() from None
    return LectureProcessingResponseEnvelope(data=_processing_response(lecture))


@router.get(
    "/lectures/{lecture_id}/transcript",
    response_model=TranscriptResponseEnvelope,
    summary="Get the latest transcript for an owned lecture",
)
def get_lecture_transcript_route(
    lecture_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> TranscriptResponseEnvelope:
    try:
        transcript = get_lecture_transcript(db, user.id, lecture_id)
    except LectureTranscriptNotFound:
        raise APIError(404, "not_found", "Transcript not found.") from None
    except LectureTranscriptNotReady:
        raise APIError(
            409,
            "processing_not_complete",
            "Lecture processing is not complete.",
        ) from None
    except LecturePersistenceError:
        raise _internal_lecture_error() from None
    return TranscriptResponseEnvelope(
        data=TranscriptResponse.model_validate(transcript),
    )


@router.patch(
    "/lectures/{lecture_id}",
    response_model=LectureResponseEnvelope,
    summary="Update owned lecture metadata",
)
def update_lecture_route(
    lecture_id: UUID,
    payload: LectureUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> LectureResponseEnvelope:
    try:
        lecture = update_lecture(
            db,
            user.id,
            lecture_id,
            payload.model_dump(exclude_unset=True),
        )
    except LectureNotFound:
        raise _lecture_not_found() from None
    except LectureProcessingConflict:
        raise APIError(
            409,
            "lecture_processing",
            "Lecture metadata cannot be changed during active processing.",
        ) from None
    except LecturePersistenceError:
        raise _internal_lecture_error() from None
    return LectureResponseEnvelope(data=LectureResponse.model_validate(lecture))


@router.delete(
    "/lectures/{lecture_id}",
    status_code=204,
    response_model=None,
    responses={204: {"description": "No content"}},
    summary="Delete an owned lecture",
)
def delete_lecture_route(
    lecture_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    storage: AudioStorage = Depends(get_audio_storage),
) -> Response:
    try:
        delete_lecture(db, user.id, lecture_id, storage=storage)
    except LectureNotFound:
        raise _lecture_not_found() from None
    except LectureStorageUnavailable:
        raise APIError(
            503,
            "storage_unavailable",
            "Lecture audio cleanup is temporarily unavailable.",
        ) from None
    except LecturePersistenceError:
        raise _internal_lecture_error() from None
    return Response(status_code=204)


@router.post(
    "/lectures/{lecture_id}/audio",
    response_model=LectureAudioUploadResponseEnvelope,
    status_code=202,
    summary="Upload or replace audio for an owned lecture",
)
def upload_lecture_audio_route(
    lecture_id: UUID,
    request: Request,
    _multipart_check: None = Depends(validate_audio_multipart),
    _: None = Depends(enforce_rate_limit),
    file: UploadFile = File(...),
    language: LectureLanguage | None = Form(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    storage: AudioStorage = Depends(get_audio_storage),
    settings: Settings = Depends(get_settings),
) -> LectureAudioUploadResponseEnvelope:
    try:
        lecture, stored = upload_lecture_audio(
            db,
            user.id,
            lecture_id,
            file.file,
            filename=file.filename or "",
            content_type=file.content_type or "",
            storage=storage,
            language=language,
        )
    except LectureNotFound:
        raise _lecture_not_found() from None
    except LectureProcessingConflict:
        raise APIError(
            409,
            "processing_in_progress",
            "Lecture audio cannot be replaced during active processing.",
        ) from None
    except AudioUploadTooLarge:
        raise APIError(
            413,
            "payload_too_large",
            "The audio file exceeds the configured size limit.",
        ) from None
    except AudioDurationLimitExceeded:
        raise APIError(
            413,
            "audio_duration_limit_exceeded",
            "The audio file exceeds the configured duration limit.",
        ) from None
    except UnsupportedAudioFormat:
        raise APIError(
            415,
            "unsupported_media_type",
            "The audio file format is not supported.",
        ) from None
    except AudioExtensionContentTypeMismatch:
        raise APIError(
            422,
            "extension_content_type_mismatch",
            "The file extension and content type do not match.",
        ) from None
    except InvalidAudioFile:
        raise APIError(
            422,
            "validation_error",
            "The uploaded file is empty, malformed, or does not contain supported audio.",
        ) from None
    except AudioStorageError:
        raise APIError(
            503,
            "storage_unavailable",
            "Audio storage or media inspection is temporarily unavailable.",
        ) from None
    except LecturePersistenceError:
        raise _internal_lecture_error() from None

    uploaded_at = lecture.processing_updated_at or lecture.updated_at
    return LectureAudioUploadResponseEnvelope(
        data=LectureAudioUploadResponse(
            lecture_id=lecture.id,
            audio=LectureAudioMetadataResponse(
                display_name=stored.display_name,
                content_type=stored.content_type,
                size_bytes=stored.size_bytes,
                duration_seconds=stored.duration_seconds,
                uploaded_at=uploaded_at,
            ),
            processing_status="queued",
            processing_stage=lecture.processing_stage or "queued",
            processing_attempt=lecture.processing_attempt,
            status_url=(
                f"{settings.api_v1_prefix}/lectures/{lecture.id}/processing"
            ),
        )
    )


@router.post(
    "/lectures/{lecture_id}/processing/retry",
    response_model=LectureProcessingResponseEnvelope,
    status_code=202,
    summary="Retry a failed lecture transcription",
)
def retry_lecture_processing_route(
    lecture_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    storage: AudioStorage = Depends(get_audio_storage),
    settings: Settings = Depends(get_settings),
) -> LectureProcessingResponseEnvelope:
    try:
        lecture = retry_failed_lecture(
            db,
            user.id,
            lecture_id,
            storage=storage,
            retry_delay_seconds=settings.transcription_retry_delay_seconds,
        )
    except LectureNotFound:
        raise _lecture_not_found() from None
    except LectureRetryConflict:
        raise APIError(
            409,
            "processing_not_retryable",
            "This lecture cannot be retried yet.",
        ) from None
    except LectureStorageUnavailable:
        raise APIError(
            503,
            "storage_unavailable",
            "Lecture audio storage is temporarily unavailable.",
        ) from None
    except LecturePersistenceError:
        raise _internal_lecture_error() from None
    return LectureProcessingResponseEnvelope(
        data=_processing_response(lecture),
    )


def _processing_response(lecture: Lecture) -> LectureProcessingResponse:
    error = None
    if lecture.processing_status == "failed":
        error = LectureProcessingErrorResponse(
            code="processing_failed",
            message="Lecture processing failed.",
        )
    return LectureProcessingResponse(
        lecture_id=lecture.id,
        processing_status=lecture.processing_status,
        processing_stage=lecture.processing_stage,
        processing_attempt=lecture.processing_attempt,
        processing_updated_at=lecture.processing_updated_at,
        error=error,
    )


def _lecture_not_found() -> APIError:
    return APIError(404, "not_found", "Lecture not found.")


def _internal_lecture_error() -> APIError:
    return APIError(500, "internal_error", "The lecture operation failed.")