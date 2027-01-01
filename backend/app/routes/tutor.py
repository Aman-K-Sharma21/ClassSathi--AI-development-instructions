import math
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
from app.schemas.tutor import (
    TutorConversationCreateRequest,
    TutorConversationListData,
    TutorConversationListResponse,
    TutorConversationResponse,
    TutorConversationResponseEnvelope,
    TutorMessageExchangeData,
    TutorMessageExchangeResponse,
    TutorMessageListData,
    TutorMessageListResponse,
    TutorMessageResponse,
    TutorMessageSubmitRequest,
    TutorPagination,
)
from app.services.ai_service import (
    AIError,
    AIProviderNotConfigured,
    AIRateLimited,
    AITimeout,
    AIUsageLimitExceeded,
    AIUsageUnavailable,
)
from app.services.rag_service import RetrievalLectureNotFound
from app.services.tutor_answer_service import (
    TutorAnswerInvalid,
    TutorQuestionError,
)
from app.services.tutor_service import (
    TutorConversationNotFound,
    TutorLectureNotFound,
    TutorPersistenceError,
    create_tutor_conversation,
    get_tutor_conversation,
    list_tutor_conversations,
    list_tutor_messages,
    submit_tutor_message,
)

router = APIRouter(tags=["Tutor"], dependencies=[Depends(enforce_rate_limit)])


@router.post(
    "/lectures/{lecture_id}/tutor/conversations",
    response_model=TutorConversationResponseEnvelope,
    status_code=201,
    summary="Create an owned tutor conversation for a lecture",
)
def create_tutor_conversation_route(
    lecture_id: UUID,
    payload: TutorConversationCreateRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> TutorConversationResponseEnvelope:
    request = payload or TutorConversationCreateRequest()
    try:
        conversation = create_tutor_conversation(
            db,
            user.id,
            lecture_id,
            title=request.title,
        )
    except TutorLectureNotFound:
        raise _lecture_not_found() from None
    except TutorPersistenceError:
        raise _internal_tutor_error() from None
    return TutorConversationResponseEnvelope(
        data=TutorConversationResponse.model_validate(conversation)
    )


@router.get(
    "/tutor/conversations",
    response_model=TutorConversationListResponse,
    summary="List caller-owned tutor conversations",
)
def list_tutor_conversations_route(
    lecture_id: UUID | None = Query(default=None),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> TutorConversationListResponse:
    try:
        conversations, total = list_tutor_conversations(
            db,
            user.id,
            lecture_id=lecture_id,
            limit=limit,
            offset=offset,
        )
    except TutorLectureNotFound:
        raise _lecture_not_found() from None
    except TutorPersistenceError:
        raise _internal_tutor_error() from None
    return TutorConversationListResponse(
        data=TutorConversationListData(
            items=[
                TutorConversationResponse.model_validate(conversation)
                for conversation in conversations
            ],
            pagination=TutorPagination(
                limit=limit,
                offset=offset,
                total=total,
            ),
        )
    )


@router.get(
    "/tutor/conversations/{conversation_id}",
    response_model=TutorConversationResponseEnvelope,
    summary="Get an owned tutor conversation",
)
def get_tutor_conversation_route(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> TutorConversationResponseEnvelope:
    try:
        conversation = get_tutor_conversation(
            db,
            user.id,
            conversation_id,
        )
    except TutorConversationNotFound:
        raise _conversation_not_found() from None
    except TutorPersistenceError:
        raise _internal_tutor_error() from None
    return TutorConversationResponseEnvelope(
        data=TutorConversationResponse.model_validate(conversation)
    )


@router.get(
    "/tutor/conversations/{conversation_id}/messages",
    response_model=TutorMessageListResponse,
    summary="List messages in an owned tutor conversation",
)
def list_tutor_messages_route(
    conversation_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> TutorMessageListResponse:
    try:
        messages, total = list_tutor_messages(
            db,
            user.id,
            conversation_id,
            limit=limit,
            offset=offset,
        )
    except TutorConversationNotFound:
        raise _conversation_not_found() from None
    except TutorPersistenceError:
        raise _internal_tutor_error() from None
    return TutorMessageListResponse(
        data=TutorMessageListData(
            items=[
                TutorMessageResponse.model_validate(message)
                for message in messages
            ],
            pagination=TutorPagination(
                limit=limit,
                offset=offset,
                total=total,
            ),
        )
    )


@router.post(
    "/tutor/conversations/{conversation_id}/messages",
    response_model=TutorMessageExchangeResponse,
    status_code=201,
    summary="Submit a question and store a grounded tutor answer",
)
def submit_tutor_message_route(
    conversation_id: UUID,
    payload: TutorMessageSubmitRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> TutorMessageExchangeResponse:
    try:
        exchange = submit_tutor_message(
            db,
            user.id,
            conversation_id,
            payload.question,
            settings,
        )
    except TutorConversationNotFound:
        raise _conversation_not_found() from None
    except RetrievalLectureNotFound:
        raise _lecture_not_found() from None
    except TutorQuestionError:
        raise APIError(
            422,
            "validation_error",
            "Request validation failed.",
        ) from None
    except TutorAnswerInvalid:
        raise APIError(
            502,
            "provider_invalid_response",
            "The AI provider returned an invalid tutor answer.",
        ) from None
    except AIRateLimited as exc:
        headers = {}
        if exc.retry_after_seconds is not None:
            headers["Retry-After"] = str(
                max(0, math.ceil(exc.retry_after_seconds))
            )
        raise APIError(
            429,
            "rate_limited",
            "The AI provider rate limit was reached.",
            headers=headers,
        ) from None
    except AITimeout:
        raise APIError(
            504,
            "provider_timeout",
            "The AI provider timed out.",
        ) from None
    except AIUsageLimitExceeded as exc:
        headers = {}
        if exc.retry_after_seconds is not None:
            headers["Retry-After"] = str(
                max(1, math.ceil(exc.retry_after_seconds))
            )
        raise APIError(
            429,
            "ai_usage_limit_exceeded",
            "The AI usage limit was reached. Please try again later.",
            headers=headers,
        ) from None
    except AIUsageUnavailable:
        raise APIError(
            503,
            "ai_usage_unavailable",
            "AI usage accounting is temporarily unavailable.",
        ) from None
    except AIProviderNotConfigured:
        raise _provider_unavailable() from None
    except AIError:
        raise _provider_unavailable() from None
    except TutorPersistenceError:
        raise _internal_tutor_error() from None
    return TutorMessageExchangeResponse(
        data=TutorMessageExchangeData(
            user_message=TutorMessageResponse.model_validate(
                exchange.user_message
            ),
            assistant_message=TutorMessageResponse.model_validate(
                exchange.assistant_message
            ),
            has_relevant_context=exchange.has_relevant_context,
        )
    )


def _lecture_not_found() -> APIError:
    return APIError(404, "not_found", "Lecture not found.")


def _conversation_not_found() -> APIError:
    return APIError(404, "not_found", "Tutor conversation not found.")


def _provider_unavailable() -> APIError:
    return APIError(
        503,
        "provider_unavailable",
        "The AI provider is not available.",
    )


def _internal_tutor_error() -> APIError:
    return APIError(500, "internal_error", "The tutor operation failed.")
