from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UUIDChar32, UTCDateTime, mysql_table_options, utc_now

if TYPE_CHECKING:
    from app.models.lecture import Lecture
    from app.models.user import User


class Quiz(Base):
    __tablename__ = "quizzes"
    __table_args__ = (
        Index("ix_quizzes_user_created_at", "user_id", "created_at"),
        Index("ix_quizzes_lecture_created_at", "lecture_id", "created_at"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    lecture_id: Mapped[UUID | None] = mapped_column(
        UUIDChar32(),
        ForeignKey("lectures.id", ondelete="CASCADE"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    generation_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    user: Mapped["User"] = relationship(back_populates="quizzes")
    lecture: Mapped["Lecture | None"] = relationship(back_populates="quizzes")
    questions: Mapped[list["Question"]] = relationship(
        back_populates="quiz",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    attempts: Mapped[list["QuizAttempt"]] = relationship(
        back_populates="quiz",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (
        CheckConstraint("position >= 0", name="ck_questions_position"),
        CheckConstraint(
            "question_type = 'multiple_choice'",
            name="ck_questions_question_type",
        ),
        UniqueConstraint("quiz_id", "position", name="uq_questions_quiz_position"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    quiz_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("quizzes.id", ondelete="CASCADE"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    question_type: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="multiple_choice",
        server_default="multiple_choice",
    )
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[list[object] | None] = mapped_column(JSON, nullable=True)
    correct_answer: Mapped[object] = mapped_column(JSON, nullable=False)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_refs: Mapped[list[object] | None] = mapped_column(JSON, nullable=True)

    quiz: Mapped["Quiz"] = relationship(back_populates="questions")
    answers: Mapped[list["QuizAnswer"]] = relationship(
        back_populates="question",
        passive_deletes="all",
    )


class QuizAttempt(Base):
    __tablename__ = "quiz_attempts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('in_progress', 'submitted', 'expired')",
            name="ck_quiz_attempts_status",
        ),
        Index("ix_quiz_attempts_user_started_at", "user_id", "started_at"),
        Index("ix_quiz_attempts_quiz_started_at", "quiz_id", "started_at"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    quiz_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("quizzes.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    correct_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    question_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    quiz: Mapped["Quiz"] = relationship(back_populates="attempts")
    user: Mapped["User"] = relationship(back_populates="quiz_attempts")
    answers: Mapped[list["QuizAnswer"]] = relationship(
        back_populates="attempt",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class QuizAnswer(Base):
    __tablename__ = "quiz_answers"
    __table_args__ = (
        UniqueConstraint(
            "attempt_id",
            "question_id",
            name="uq_quiz_answers_attempt_question",
        ),
        Index("ix_quiz_answers_question_correct", "question_id", "is_correct"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    attempt_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("quiz_attempts.id", ondelete="CASCADE"),
        nullable=False,
    )
    question_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("questions.id", ondelete="CASCADE"),
        nullable=False,
    )
    answer: Mapped[object] = mapped_column(JSON, nullable=False)
    is_correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    points_awarded: Mapped[Decimal | None] = mapped_column(
        Numeric(6, 2),
        nullable=True,
    )
    answered_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )

    attempt: Mapped["QuizAttempt"] = relationship(back_populates="answers")
    question: Mapped["Question"] = relationship(back_populates="answers")