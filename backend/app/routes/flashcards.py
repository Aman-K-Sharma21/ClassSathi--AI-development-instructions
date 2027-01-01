import math
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.dependencies import get_current_user
from app.core.exceptions import APIError
from app.core.rate_limit import enforce_rate_limit
from app.database import get_db
from app.models import Flashcard, FlashcardReview, User
from app.schemas.flashcard import (
    FlashcardGenerateRequest,
    FlashcardGenerateData,
    FlashcardGenerateResponse,
    FlashcardListData,
    FlashcardListResponse,
    FlashcardPagination,
    FlashcardResponse,
    FlashcardResponseEnvelope,
    FlashcardProgressSummaryResponse,
    FlashcardReviewHistoryData,
    FlashcardReviewHistoryItem,
    FlashcardReviewHistoryResponse,
    FlashcardReviewRequest,
    FlashcardReviewResponse,
    FlashcardReviewResponseEnvelope,
    FlashcardSourceRefResponse,
)
from app.services.ai_service import (
    AIError,
    AIInvalidOutput,
    AIProviderNotConfigured,
    AIRateLimited,
    AITimeout,
    AIUsageLimitExceeded,
    AIUsageUnavailable,
)
from app.services.flashcard_service import (
    FlashcardIdempotencyConflict,
    FlashcardLectureNotFound,
    FlashcardNotFound,
    FlashcardPersistenceError,
    FlashcardRequestError,
    FlashcardSourceNotReady,
    generate_flashcards,
    get_flashcard,
    get_flashcard_progress_summary,
    list_flashcard_reviews,
    list_flashcards,
    submit_flashcard_review,
)

router = APIRouter(
    tags=["Flashcards"],
    dependencies=[Depends(enforce_rate_limit)],
)


@router.post(
    "/lectures/{lecture_id}/flashcards/generate",
    response_model=FlashcardGenerateResponse,
    status_code=201,
    summary="Generate flashcards from an owned lecture transcript",
)
def generate_flashcards_route(
    lecture_id: UUID,
    payload: FlashcardGenerateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> FlashcardGenerateResponse:
    try:
        cards = generate_flashcards(
            db,
            user.id,
            lecture_id,
            settings,
            count=payload.count,
        )
    except FlashcardLectureNotFound:
        raise _lecture_not_found() from None
    except FlashcardSourceNotReady:
        raise APIError(
            409,
            "source_not_ready",
            "Lecture transcript is not ready for flashcard generation.",
        ) from None
    except FlashcardRequestError:
        raise APIError(
            422,
            "validation_error",
            "Request validation failed.",
        ) from None
    except AIInvalidOutput:
        raise APIError(
            502,
            "provider_invalid_response",
            "The AI provider returned invalid flashcard content.",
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
    except FlashcardPersistenceError:
        raise _internal_flashcard_error() from None
    return FlashcardGenerateResponse(
        data=FlashcardGenerateData(
            items=[_flashcard_response(card) for card in cards],
        )
    )


@router.get(
    "/flashcards",
    response_model=FlashcardListResponse,
    summary="List caller-owned flashcards",
)
def list_flashcards_route(
    lecture_id: UUID | None = Query(default=None),
    due_before: AwareDatetime | None = Query(default=None),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlashcardListResponse:
    try:
        cards, total = list_flashcards(
            db,
            user.id,
            lecture_id=lecture_id,
            due_before=due_before,
            limit=limit,
            offset=offset,
        )
    except FlashcardLectureNotFound:
        raise _lecture_not_found() from None
    except FlashcardRequestError:
        raise APIError(
            422,
            "validation_error",
            "Request validation failed.",
        ) from None
    except FlashcardPersistenceError:
        raise _internal_flashcard_error() from None
    return FlashcardListResponse(
        data=FlashcardListData(
            items=[_flashcard_response(card) for card in cards],
            pagination=FlashcardPagination(
                limit=limit,
                offset=offset,
                total=total,
            ),
        )
    )


@router.get(
    "/flashcards/progress/summary",
    response_model=FlashcardProgressSummaryResponse,
    summary="Get caller-owned flashcard progress summary",
)
def get_flashcard_progress_summary_route(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlashcardProgressSummaryResponse:
    try:
        summary = get_flashcard_progress_summary(db, user.id)
    except FlashcardPersistenceError:
        raise _internal_flashcard_error() from None
    return FlashcardProgressSummaryResponse(data=summary)


@router.get(
    "/flashcards/{flashcard_id}",
    response_model=FlashcardResponseEnvelope,
    summary="Get an owned flashcard",
)
def get_flashcard_route(
    flashcard_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlashcardResponseEnvelope:
    try:
        card = get_flashcard(db, user.id, flashcard_id)
    except FlashcardNotFound:
        raise _flashcard_not_found() from None
    except FlashcardPersistenceError:
        raise _internal_flashcard_error() from None
    return FlashcardResponseEnvelope(data=_flashcard_response(card))


@router.get(
    "/flashcards/{flashcard_id}/reviews",
    response_model=FlashcardReviewHistoryResponse,
    summary="List caller-owned flashcard review history",
)
def list_flashcard_reviews_route(
    flashcard_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlashcardReviewHistoryResponse:
    try:
        reviews, total = list_flashcard_reviews(
            db,
            user.id,
            flashcard_id,
            limit=limit,
            offset=offset,
        )
    except FlashcardNotFound:
        raise _flashcard_not_found() from None
    except FlashcardPersistenceError:
        raise _internal_flashcard_error() from None
    return FlashcardReviewHistoryResponse(
        data=FlashcardReviewHistoryData(
            items=[_review_history_item(review) for review in reviews],
            pagination=FlashcardPagination(
                limit=limit,
                offset=offset,
                total=total,
            ),
        )
    )


@router.post(
    "/flashcards/{flashcard_id}/reviews",
    response_model=FlashcardReviewResponseEnvelope,
    status_code=201,
    summary="Submit a review and update the flashcard schedule",
)
def submit_flashcard_review_route(
    flashcard_id: UUID,
    payload: FlashcardReviewRequest,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlashcardReviewResponseEnvelope:
    try:
        review = submit_flashcard_review(
            db,
            user.id,
            flashcard_id,
            payload,
            idempotency_key=str(idempotency_key),
        )
    except FlashcardNotFound:
        raise _flashcard_not_found() from None
    except FlashcardIdempotencyConflict:
        raise APIError(
            409,
            "idempotency_key_reused",
            "This idempotency key was already used with a different review request.",
        ) from None
    except FlashcardRequestError:
        raise APIError(
            422,
            "validation_error",
            "Request validation failed.",
        ) from None
    except FlashcardPersistenceError:
        raise _internal_flashcard_error() from None
    return FlashcardReviewResponseEnvelope(data=_review_response(review))


def _review_history_item(
    review: FlashcardReview,
) -> FlashcardReviewHistoryItem:
    return FlashcardReviewHistoryItem(
        rating=review.rating,
        reviewed_at=review.reviewed_at,
        interval_days_after=review.interval_days_after,
        due_at_after=review.due_at_after,
    )


def _review_response(review: FlashcardReview) -> FlashcardReviewResponse:
    return FlashcardReviewResponse(
        review_id=review.id,
        flashcard_id=review.flashcard_id,
        rating=review.rating,
        reviewed_at=review.reviewed_at,
        due_at=review.due_at_after,
        interval_days=review.interval_days_after,
    )


def _source_refs_response(
    source_refs: object,
) -> list[FlashcardSourceRefResponse]:
    if not isinstance(source_refs, list):
        return []
    refs: list[FlashcardSourceRefResponse] = []
    for value in source_refs:
        if not isinstance(value, dict):
            continue
        start = value.get("start_seconds")
        end = value.get("end_seconds")
        if (
            isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, (int, float))
            or not isinstance(end, (int, float))
        ):
            continue
        start_seconds = float(start)
        end_seconds = float(end)
        if (
            not math.isfinite(start_seconds)
            or not math.isfinite(end_seconds)
            or start_seconds < 0
            or end_seconds <= start_seconds
        ):
            continue
        refs.append(
            FlashcardSourceRefResponse(
                start_seconds=start_seconds,
                end_seconds=end_seconds,
            )
        )
    return refs


def _flashcard_response(card: Flashcard) -> FlashcardResponse:
    return FlashcardResponse(
        id=card.id,
        lecture_id=card.lecture_id,
        front=card.front,
        back=card.back,
        due_at=card.due_at,
        source_refs=_source_refs_response(card.source_refs),
    )


def _lecture_not_found() -> APIError:
    return APIError(404, "not_found", "Lecture not found.")


def _flashcard_not_found() -> APIError:
    return APIError(404, "not_found", "Flashcard not found.")


def _provider_unavailable() -> APIError:
    return APIError(
        503,
        "provider_unavailable",
        "The AI provider is not available.",
    )


def _internal_flashcard_error() -> APIError:
    return APIError(500, "internal_error", "The flashcard operation failed.")
