from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, Index, Integer, JSON, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UUIDChar32, UTCDateTime, mysql_table_options, utc_now

if TYPE_CHECKING:
    from app.models.lecture import Lecture, Transcript


class Note(Base):
    __tablename__ = "notes"
    __table_args__ = (
        UniqueConstraint(
            "lecture_id",
            "processing_version",
            name="uq_notes_lecture_version",
        ),
        Index("ix_notes_lecture_created_at", "lecture_id", "created_at"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    lecture_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("lectures.id", ondelete="CASCADE"),
        nullable=False,
    )
    transcript_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("transcripts.id", ondelete="CASCADE"),
        nullable=False,
    )
    processing_version: Mapped[int] = mapped_column(Integer, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    key_points: Mapped[list[object]] = mapped_column(JSON, nullable=False)
    definitions: Mapped[list[object]] = mapped_column(JSON, nullable=False)
    source_refs: Mapped[list[object]] = mapped_column(JSON, nullable=False)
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

    lecture: Mapped["Lecture"] = relationship(back_populates="notes")
    transcript: Mapped["Transcript"] = relationship(back_populates="notes")