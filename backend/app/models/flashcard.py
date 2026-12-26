from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UUIDChar32, UTCDateTime, mysql_table_options, utc_now

if TYPE_CHECKING:
    from app.models.lecture import Lecture
    from app.models.user import User


class Flashcard(Base):
    __tablename__ = "flashcards"
    __table_args__ = (
        Index("ix_flashcards_user_due_at", "user_id", "due_at"),
        Index("ix_flashcards_lecture_created_at", "lecture_id", "created_at"),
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
    front: Mapped[str] = mapped_column(Text, nullable=False)
    back: Mapped[str] = mapped_column(Text, nullable=False)
    source_refs: Mapped[list[object] | None] = mapped_column(JSON, nullable=True)
    interval_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    ease_factor: Mapped[Decimal] = mapped_column(
        Numeric(4, 2),
        nullable=False,
        default=Decimal("2.50"),
        server_default=text("2.50"),
    )
    due_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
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

    user: Mapped["User"] = relationship(back_populates="flashcards")
    lecture: Mapped["Lecture | None"] = relationship(back_populates="flashcards")
    reviews: Mapped[list["FlashcardReview"]] = relationship(
        back_populates="flashcard",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class FlashcardReview(Base):
    __tablename__ = "flashcard_reviews"
    __table_args__ = (
        CheckConstraint(
            "rating IN ('again', 'hard', 'good', 'easy')",
            name="ck_flashcard_reviews_rating",
        ),
        UniqueConstraint(
            "user_id",
            "idempotency_key",
            name="uq_flashcard_reviews_user_idempotency",
        ),
        Index("ix_flashcard_reviews_user_reviewed_at", "user_id", "reviewed_at"),
        Index("ix_flashcard_reviews_card_reviewed_at", "flashcard_id", "reviewed_at"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    flashcard_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("flashcards.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    rating: Mapped[str] = mapped_column(String(16), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )
    interval_days_after: Mapped[int] = mapped_column(Integer, nullable=False)
    due_at_after: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)

    flashcard: Mapped["Flashcard"] = relationship(back_populates="reviews")
    user: Mapped["User"] = relationship(back_populates="flashcard_reviews")