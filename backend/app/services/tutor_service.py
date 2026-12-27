from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Lecture, Subject, TutorConversation, TutorMessage
from app.models.types import utc_now
from app.schemas.tutor import MAX_TUTOR_QUESTION_CHARS
from app.services.ai_service import TextGenerationProvider
from app.services.rag_service import DEFAULT_TOP_K
from app.services.tutor_answer_service import (
    TutorAnswerResult,
    TutorQuestionError,
    answer_lecture_question_async,
)


class TutorLectureNotFound(Exception):
    pass


class TutorConversationNotFound(Exception):
    pass


class TutorPersistenceError(Exception):
    pass


@dataclass(frozen=True)
class TutorMessageExchange:
    user_message: TutorMessage
    assistant_message: TutorMessage
    has_relevant_context: bool


def create_tutor_conversation(
    db: Session,
    user_id: UUID,
    lecture_id: UUID,
    *,
    title: str | None = None,
    now: datetime | None = None,
) -> TutorConversation:
    current_time = now or utc_now()
    try:
        owned_lecture = db.scalar(
            select(Lecture.id)
            .join(Subject, Lecture.subject_id == Subject.id)
            .where(
                Lecture.id == lecture_id,
                Subject.user_id == user_id,
            )
        )
        if owned_lecture is None:
            raise TutorLectureNotFound
        conversation = TutorConversation(
            user_id=user_id,
            lecture_id=lecture_id,
            title=title,
            created_at=current_time,
            updated_at=current_time,
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
        return conversation
    except TutorLectureNotFound:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise TutorPersistenceError from None


def list_tutor_conversations(
    db: Session,
    user_id: UUID,
    *,
    lecture_id: UUID | None = None,
    limit: int,
    offset: int,
) -> tuple[list[TutorConversation], int]:
    try:
        if lecture_id is not None:
            owned_lecture = db.scalar(
                select(Lecture.id)
                .join(Subject, Lecture.subject_id == Subject.id)
                .where(
                    Lecture.id == lecture_id,
                    Subject.user_id == user_id,
                )
            )
            if owned_lecture is None:
                raise TutorLectureNotFound
        conditions = [TutorConversation.user_id == user_id]
        if lecture_id is not None:
            conditions.append(TutorConversation.lecture_id == lecture_id)
        total = db.scalar(
            select(func.count())
            .select_from(TutorConversation)
            .where(*conditions)
        ) or 0
        conversations = list(
            db.scalars(
                select(TutorConversation)
                .where(*conditions)
                .order_by(
                    TutorConversation.updated_at.desc(),
                    TutorConversation.id.desc(),
                )
                .offset(offset)
                .limit(limit)
            )
        )
    except TutorLectureNotFound:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise TutorPersistenceError from None
    return conversations, total


def get_tutor_conversation(
    db: Session,
    user_id: UUID,
    conversation_id: UUID,
) -> TutorConversation:
    try:
        conversation = db.scalar(
            select(TutorConversation).where(
                TutorConversation.id == conversation_id,
                TutorConversation.user_id == user_id,
            )
        )
    except SQLAlchemyError:
        db.rollback()
        raise TutorPersistenceError from None
    if conversation is None:
        raise TutorConversationNotFound
    return conversation


def _validate_submission_question(question: object) -> str:
    if not isinstance(question, str):
        raise TutorQuestionError
    cleaned = question.strip()
    if (
        not cleaned
        or "\x00" in cleaned
        or len(cleaned) > MAX_TUTOR_QUESTION_CHARS
    ):
        raise TutorQuestionError
    return cleaned


def _exchange_time(now: datetime | None) -> datetime:
    current_time = now or utc_now()
    if (
        not isinstance(current_time, datetime)
        or current_time.tzinfo is None
        or current_time.utcoffset() is None
    ):
        raise TutorPersistenceError
    return current_time.astimezone(timezone.utc)


def _persist_exchange(
    db: Session,
    *,
    user_id: UUID,
    conversation_id: UUID,
    question: str,
    answer_result: TutorAnswerResult,
    now: datetime | None,
) -> tuple[TutorMessage, TutorMessage]:
    current_time = _exchange_time(now)
    try:
        conversation = db.scalar(
            select(TutorConversation)
            .where(
                TutorConversation.id == conversation_id,
                TutorConversation.user_id == user_id,
            )
            .with_for_update()
        )
        if conversation is None:
            raise TutorConversationNotFound
        user_message = TutorMessage(
            conversation_id=conversation_id,
            role="user",
            content=question,
            source_refs=[],
            created_at=current_time,
        )
        assistant_message = TutorMessage(
            conversation_id=conversation_id,
            role="assistant",
            content=answer_result.answer,
            source_refs=[dict(ref) for ref in answer_result.source_refs],
            created_at=current_time + timedelta(microseconds=1),
        )
        conversation.updated_at = current_time
        db.add_all([user_message, assistant_message])
        db.commit()
        db.refresh(user_message)
        db.refresh(assistant_message)
        return user_message, assistant_message
    except TutorConversationNotFound:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise TutorPersistenceError from None


async def submit_tutor_message_async(
    db: Session,
    user_id: UUID,
    conversation_id: UUID,
    question: str,
    settings: Settings,
    *,
    top_k: int = DEFAULT_TOP_K,
    provider: TextGenerationProvider | None = None,
    now: datetime | None = None,
) -> TutorMessageExchange:
    cleaned_question = _validate_submission_question(question)
    conversation = get_tutor_conversation(db, user_id, conversation_id)
    lecture_id = conversation.lecture_id
    answer_result = await answer_lecture_question_async(
        db,
        user_id,
        lecture_id,
        cleaned_question,
        settings,
        top_k=top_k,
        provider=provider,
    )
    user_message, assistant_message = _persist_exchange(
        db,
        user_id=user_id,
        conversation_id=conversation_id,
        question=cleaned_question,
        answer_result=answer_result,
        now=now,
    )
    return TutorMessageExchange(
        user_message=user_message,
        assistant_message=assistant_message,
        has_relevant_context=answer_result.has_relevant_context,
    )


def submit_tutor_message(
    db: Session,
    user_id: UUID,
    conversation_id: UUID,
    question: str,
    settings: Settings,
    *,
    top_k: int = DEFAULT_TOP_K,
    provider: TextGenerationProvider | None = None,
    now: datetime | None = None,
) -> TutorMessageExchange:
    return asyncio.run(
        submit_tutor_message_async(
            db,
            user_id,
            conversation_id,
            question,
            settings,
            top_k=top_k,
            provider=provider,
            now=now,
        )
    )


def list_tutor_messages(
    db: Session,
    user_id: UUID,
    conversation_id: UUID,
    *,
    limit: int,
    offset: int,
) -> tuple[list[TutorMessage], int]:
    get_tutor_conversation(db, user_id, conversation_id)
    try:
        conditions = [TutorMessage.conversation_id == conversation_id]
        total = db.scalar(
            select(func.count())
            .select_from(TutorMessage)
            .where(*conditions)
        ) or 0
        messages = list(
            db.scalars(
                select(TutorMessage)
                .where(*conditions)
                .order_by(
                    TutorMessage.created_at.asc(),
                    TutorMessage.id.asc(),
                )
                .offset(offset)
                .limit(limit)
            )
        )
    except SQLAlchemyError:
        db.rollback()
        raise TutorPersistenceError from None
    return messages, total
