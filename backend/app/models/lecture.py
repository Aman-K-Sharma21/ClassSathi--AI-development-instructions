from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UUIDChar32, UTCDateTime, mysql_table_options, utc_now

if TYPE_CHECKING:
    from app.models.flashcard import Flashcard
    from app.models.note import Note
    from app.models.progress import RevisionTask
    from app.models.quiz import Quiz
    from app.models.subject import Subject
    from app.models.tutor import TutorConversation


class Lecture(Base):
    __tablename__ = "lectures"
    __table_args__ = (
        CheckConstraint(
            "processing_status IN "
            "('awaiting_upload', 'queued', 'transcribing', 'generating_notes', "
            "'indexing', 'ready', 'failed')",
            name="ck_lectures_processing_status",
        ),
        CheckConstraint(
            "audio_size_bytes IS NULL OR "
            "(audio_size_bytes > 0 AND audio_size_bytes <= 100000000)",
            name="ck_lectures_audio_size_bytes",
        ),
        CheckConstraint(
            "audio_duration_seconds IS NULL OR audio_duration_seconds > 0",
            name="ck_lectures_audio_duration_seconds",
        ),
        UniqueConstraint("audio_object_key", name="uq_lectures_audio_object_key"),
        Index("ix_lectures_subject_created_at", "subject_id", "created_at"),
        Index(
            "ix_lectures_processing_status_updated",
            "processing_status",
            "processing_updated_at",
        ),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    subject_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    audio_object_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    audio_content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    audio_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    audio_duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    processing_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    processing_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="awaiting_upload",
        server_default="awaiting_upload",
    )
    processing_stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    processing_attempt: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    processing_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    processing_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    processing_updated_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(),
        nullable=True,
    )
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

    subject: Mapped["Subject"] = relationship(back_populates="lectures")
    transcripts: Mapped[list["Transcript"]] = relationship(
        back_populates="lecture",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    notes: Mapped[list["Note"]] = relationship(
        back_populates="lecture",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    quizzes: Mapped[list["Quiz"]] = relationship(
        back_populates="lecture",
        passive_deletes="all",
    )
    flashcards: Mapped[list["Flashcard"]] = relationship(
        back_populates="lecture",
        passive_deletes="all",
    )
    revision_tasks: Mapped[list["RevisionTask"]] = relationship(
        back_populates="lecture",
        passive_deletes="all",
    )
    tutor_conversations: Mapped[list["TutorConversation"]] = relationship(
        back_populates="lecture",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Transcript(Base):
    __tablename__ = "transcripts"
    __table_args__ = (
        UniqueConstraint(
            "lecture_id",
            "processing_version",
            name="uq_transcripts_lecture_version",
        ),
        Index("ix_transcripts_lecture_created_at", "lecture_id", "created_at"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    lecture_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("lectures.id", ondelete="CASCADE"),
        nullable=False,
    )
    processing_version: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    segments: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False)
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    include_definitions: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )

    lecture: Mapped["Lecture"] = relationship(back_populates="transcripts")
    notes: Mapped[list["Note"]] = relationship(
        back_populates="transcript",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )