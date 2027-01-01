from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.rate_limit import enforce_rate_limit
from app.core.exceptions import APIError
from app.database import get_db
from app.models import User
from app.schemas.learning import (
    LearningGapClassification,
    LearningGapDetectionData,
    LearningGapDetectionRequest,
    LearningGapDetectionResponse,
    LearningGapItem,
    LearningGapListData,
    LearningGapListResponse,
    LearningPagination,
)
from app.services.gap_detector import (
    GapDetectorPersistenceError,
    GapDetectorRequestError,
    GapDetectorScopeNotFound,
    StoredTopicPerformance,
    TopicPerformanceResult,
    detect_learning_gaps,
    list_topic_performance,
)

router = APIRouter(tags=["Learning"], dependencies=[Depends(enforce_rate_limit)])


@router.post(
    "/learning/gaps/detect",
    response_model=LearningGapDetectionResponse,
    summary="Recalculate learning gaps from quiz and flashcard evidence",
)
def detect_learning_gaps_route(
    request: Request,
    _: None = Depends(enforce_rate_limit),
    payload: LearningGapDetectionRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> LearningGapDetectionResponse:
    request_body = payload or LearningGapDetectionRequest()
    try:
        results = detect_learning_gaps(
            db,
            user.id,
            subject_id=request_body.subject_id,
            lecture_id=request_body.lecture_id,
        )
    except GapDetectorScopeNotFound:
        raise _gap_scope_not_found() from None
    except GapDetectorRequestError:
        raise _gap_validation_error() from None
    except GapDetectorPersistenceError:
        raise _gap_internal_error() from None
    return LearningGapDetectionResponse(
        data=LearningGapDetectionData(
            items=[_detection_item(result) for result in results]
        )
    )


@router.get(
    "/learning/gaps",
    response_model=LearningGapListResponse,
    summary="List caller-owned persisted learning gaps",
)
def list_learning_gaps_route(
    subject_id: UUID | None = Query(default=None),
    classification: LearningGapClassification | None = Query(default=None),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> LearningGapListResponse:
    try:
        records, total = list_topic_performance(
            db,
            user.id,
            subject_id=subject_id,
            classification=classification,
            limit=limit,
            offset=offset,
        )
    except GapDetectorScopeNotFound:
        raise _gap_scope_not_found() from None
    except GapDetectorRequestError:
        raise _gap_validation_error() from None
    except GapDetectorPersistenceError:
        raise _gap_internal_error() from None
    return LearningGapListResponse(
        data=LearningGapListData(
            items=[_stored_item(record) for record in records],
            pagination=LearningPagination(
                limit=limit,
                offset=offset,
                total=total,
            ),
        )
    )


def _detection_item(result: TopicPerformanceResult) -> LearningGapItem:
    return LearningGapItem(
        topic_key=result.topic_key,
        topic_name=result.topic_name,
        subject_id=result.subject_id,
        mastery_score=float(result.mastery_score),
        classification=result.classification,
        evidence_count=result.evidence_count,
        quiz_evidence_count=result.quiz_evidence_count,
        flashcard_evidence_count=result.flashcard_evidence_count,
        weak_reason=result.weak_reason,
        last_assessed_at=result.last_assessed_at,
    )


def _stored_item(record: StoredTopicPerformance) -> LearningGapItem:
    return LearningGapItem(
        topic_key=record.topic_key,
        topic_name=record.topic_name,
        subject_id=record.subject_id,
        mastery_score=float(record.mastery_score),
        classification=record.classification,
        evidence_count=record.evidence_count,
        quiz_evidence_count=None,
        flashcard_evidence_count=None,
        weak_reason=record.weak_reason,
        last_assessed_at=record.last_assessed_at,
    )


def _gap_scope_not_found() -> APIError:
    return APIError(404, "not_found", "Subject or lecture not found.")


def _gap_validation_error() -> APIError:
    return APIError(422, "validation_error", "Request validation failed.")


def _gap_internal_error() -> APIError:
    return APIError(500, "internal_error", "The learning gap operation failed.")
