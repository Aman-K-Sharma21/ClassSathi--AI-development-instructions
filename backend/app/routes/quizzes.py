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
from app.models import Quiz, QuizAttempt, User
from app.schemas.quiz import (
    QuizAttemptAnswerResponse,
    QuizAttemptListData,
    QuizAttemptListResponse,
    QuizAttemptResponse,
    QuizAttemptResponseEnvelope,
    QuizAttemptStartRequest,
    QuizAttemptStartResponse,
    QuizAttemptStartResponseEnvelope,
    QuizAttemptSubmitRequest,
    QuizAttemptSummaryResponse,
    QuizGenerateRequest,
    QuizListItemResponse,
    QuizListData,
    QuizListResponse,
    QuizPagination,
    QuizQuestionResponse,
    QuizResponse,
    QuizResponseEnvelope,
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
from app.services.quiz_service import (
    QuizAttemptAlreadySubmitted,
    QuizAttemptNotFound,
    QuizLectureNotFound,
    QuizNotFound,
    QuizPersistenceError,
    QuizRequestError,
    QuizSourceNotReady,
    QuizSubmissionError,
    QuizUnavailable,
    generate_quiz,
    get_quiz,
    get_quiz_attempt,
    list_quiz_attempts,
    list_quizzes,
    start_quiz_attempt,
    submit_quiz_attempt,
)
from app.services.quiz_grading_service import QuizGradingError

router = APIRouter(tags=["Quizzes"], dependencies=[Depends(enforce_rate_limit)])


@router.post(
    "/lectures/{lecture_id}/quizzes",
    response_model=QuizResponseEnvelope,
    status_code=201,
    summary="Generate a quiz from an owned lecture transcript",
)
def generate_quiz_route(
    lecture_id: UUID,
    payload: QuizGenerateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> QuizResponseEnvelope:
    try:
        quiz = generate_quiz(
            db,
            user.id,
            lecture_id,
            settings,
            title=payload.title,
            question_count=payload.question_count,
            difficulty=payload.difficulty,
            question_types=payload.question_types,
        )
    except QuizLectureNotFound:
        raise _lecture_not_found() from None
    except QuizSourceNotReady:
        raise APIError(
            409,
            "source_not_ready",
            "Lecture transcript is not ready for quiz generation.",
        ) from None
    except QuizRequestError:
        raise APIError(
            422,
            "validation_error",
            "Request validation failed.",
        ) from None
    except AIInvalidOutput:
        raise APIError(
            502,
            "provider_invalid_response",
            "The AI provider returned invalid quiz content.",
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
    except QuizPersistenceError:
        raise _internal_quiz_error() from None
    return QuizResponseEnvelope(data=_student_quiz_response(quiz))


@router.get(
    "/quizzes",
    response_model=QuizListResponse,
    summary="List caller-owned quizzes",
)
def list_quizzes_route(
    lecture_id: UUID | None = Query(default=None),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> QuizListResponse:
    try:
        quizzes, total = list_quizzes(
            db,
            user.id,
            lecture_id=lecture_id,
            limit=limit,
            offset=offset,
        )
    except QuizLectureNotFound:
        raise _lecture_not_found() from None
    except QuizPersistenceError:
        raise _internal_quiz_error() from None
    return QuizListResponse(
        data=QuizListData(
            items=[
                QuizListItemResponse(
                    id=quiz.id,
                    lecture_id=quiz.lecture_id,
                    title=quiz.title,
                    question_count=question_count,
                    created_at=quiz.created_at,
                )
                for quiz, question_count in quizzes
            ],
            pagination=QuizPagination(limit=limit, offset=offset, total=total),
        )
    )


@router.get(
    "/quizzes/{quiz_id}",
    response_model=QuizResponseEnvelope,
    summary="Get an owned quiz",
)
def get_quiz_route(
    quiz_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> QuizResponseEnvelope:
    try:
        quiz = get_quiz(db, user.id, quiz_id)
    except QuizNotFound:
        raise _quiz_not_found() from None
    except QuizPersistenceError:
        raise _internal_quiz_error() from None
    return QuizResponseEnvelope(data=_student_quiz_response(quiz))


@router.post(
    "/quizzes/{quiz_id}/attempts",
    response_model=QuizAttemptStartResponseEnvelope,
    status_code=201,
    summary="Start a quiz attempt",
)
def start_quiz_attempt_route(
    quiz_id: UUID,
    payload: QuizAttemptStartRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> QuizAttemptStartResponseEnvelope:
    del payload
    try:
        attempt = start_quiz_attempt(db, user.id, quiz_id)
    except QuizNotFound:
        raise _quiz_not_found() from None
    except QuizUnavailable:
        raise APIError(
            409,
            "quiz_unavailable",
            "This quiz is not available.",
        ) from None
    except QuizPersistenceError:
        raise _internal_quiz_error() from None
    return QuizAttemptStartResponseEnvelope(
        data=QuizAttemptStartResponse(
            id=attempt.id,
            quiz_id=attempt.quiz_id,
            status=attempt.status,
            started_at=attempt.started_at,
            question_count=attempt.question_count,
        )
    )


@router.get(
    "/quizzes/{quiz_id}/attempts",
    response_model=QuizAttemptListResponse,
    summary="List caller-owned attempts for an owned quiz",
)
def list_quiz_attempts_route(
    quiz_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> QuizAttemptListResponse:
    try:
        attempts, total = list_quiz_attempts(
            db,
            user.id,
            quiz_id,
            limit=limit,
            offset=offset,
        )
    except QuizNotFound:
        raise _quiz_not_found() from None
    except QuizPersistenceError:
        raise _internal_quiz_error() from None
    return QuizAttemptListResponse(
        data=QuizAttemptListData(
            items=[_attempt_summary(attempt) for attempt in attempts],
            pagination=QuizPagination(limit=limit, offset=offset, total=total),
        )
    )


@router.get(
    "/quiz-attempts/{attempt_id}",
    response_model=QuizAttemptResponseEnvelope,
    summary="Get an owned quiz attempt",
)
def get_quiz_attempt_route(
    attempt_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> QuizAttemptResponseEnvelope:
    try:
        attempt = get_quiz_attempt(db, user.id, attempt_id)
    except QuizAttemptNotFound:
        raise _attempt_not_found() from None
    except QuizPersistenceError:
        raise _internal_quiz_error() from None
    return QuizAttemptResponseEnvelope(
        data=_student_attempt_response(attempt)
    )


@router.post(
    "/quiz-attempts/{attempt_id}/submit",
    response_model=QuizAttemptResponseEnvelope,
    summary="Submit answers for an owned quiz attempt",
)
def submit_quiz_attempt_route(
    attempt_id: UUID,
    payload: QuizAttemptSubmitRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> QuizAttemptResponseEnvelope:
    try:
        attempt = submit_quiz_attempt(db, user.id, attempt_id, payload)
    except QuizAttemptNotFound:
        raise _attempt_not_found() from None
    except QuizAttemptAlreadySubmitted:
        raise APIError(
            409,
            "attempt_already_submitted",
            "This quiz attempt is already submitted.",
        ) from None
    except QuizSubmissionError:
        raise APIError(
            422,
            "validation_error",
            "Request validation failed.",
        ) from None
    except (QuizGradingError, QuizPersistenceError):
        raise _internal_quiz_error() from None
    return QuizAttemptResponseEnvelope(
        data=_student_attempt_response(attempt)
    )


def _answer_text(value: object) -> str:
    if isinstance(value, dict):
        option = value.get("option")
        return option if isinstance(option, str) else ""
    return value if isinstance(value, str) else ""


def _attempt_summary(attempt: QuizAttempt) -> QuizAttemptSummaryResponse:
    submitted = attempt.status == "submitted"
    return QuizAttemptSummaryResponse(
        id=attempt.id,
        quiz_id=attempt.quiz_id,
        status=attempt.status,
        score=(
            float(attempt.score)
            if submitted and attempt.score is not None
            else None
        ),
        correct_count=attempt.correct_count if submitted else None,
        question_count=attempt.question_count,
        started_at=attempt.started_at,
        submitted_at=attempt.submitted_at,
    )


def _student_attempt_response(attempt: QuizAttempt) -> QuizAttemptResponse:
    ordered_answers = sorted(
        attempt.answers,
        key=lambda answer: (
            answer.question.position if answer.question is not None else 10**9,
            str(answer.question_id),
        ),
    )
    graded = (
        attempt.status == "submitted"
        and attempt.score is not None
        and attempt.correct_count is not None
    )
    answers: list[QuizAttemptAnswerResponse] = []
    for answer in ordered_answers:
        scored = (
            graded
            and answer.is_correct is not None
            and answer.points_awarded is not None
        )
        answers.append(
            QuizAttemptAnswerResponse(
                question_id=answer.question_id,
                answer=_answer_text(answer.answer),
                is_correct=answer.is_correct if scored else None,
                points_awarded=(
                    float(answer.points_awarded) if scored else None
                ),
                explanation=(
                    answer.question.explanation
                    if scored and answer.question is not None
                    else None
                ),
            )
        )
    summary = _attempt_summary(attempt)
    return QuizAttemptResponse(
        **summary.model_dump(),
        answers=answers,
    )


def _student_quiz_response(quiz: Quiz) -> QuizResponse:
    ordered_questions = sorted(
        quiz.questions,
        key=lambda question: (question.position, str(question.id)),
    )
    return QuizResponse(
        id=quiz.id,
        title=quiz.title,
        questions=[
            QuizQuestionResponse(
                id=question.id,
                position=question.position,
                question_type=question.question_type,
                prompt=question.prompt,
                options=question.options,
            )
            for question in ordered_questions
        ],
    )


def _lecture_not_found() -> APIError:
    return APIError(404, "not_found", "Lecture not found.")


def _quiz_not_found() -> APIError:
    return APIError(404, "not_found", "Quiz not found.")


def _attempt_not_found() -> APIError:
    return APIError(404, "not_found", "Quiz attempt not found.")


def _provider_unavailable() -> APIError:
    return APIError(
        503,
        "provider_unavailable",
        "The AI provider is not available.",
    )


def _internal_quiz_error() -> APIError:
    return APIError(500, "internal_error", "The quiz operation failed.")
