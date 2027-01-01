from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.types import UUIDChar32, UTCDateTime, mysql_table_options, utc_now


class AiUsageReservation(Base):
    """One logical AI text-generation call reservation/attempt.

    Stores accounting metadata only; never stores prompts, transcripts,
    questions, generated answers or provider credentials.
    """

    __tablename__ = "ai_usage_reservations"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "operation",
            "idempotency_key",
            name="uq_ai_usage_reservation_attempt",
        ),
        CheckConstraint(
            "status IN ('reserved', 'submitted', 'settled', 'released', 'expired')",
            name="ck_ai_usage_reservation_status",
        ),
        CheckConstraint(
            "reserved_input_tokens >= 0 AND reserved_output_tokens >= 0 "
            "AND reserved_requests >= 0 AND reserved_slots >= 0",
            name="ck_ai_usage_reservation_reserved_nonnegative",
        ),
        CheckConstraint(
            "actual_input_tokens >= 0 AND actual_output_tokens >= 0",
            name="ck_ai_usage_reservation_actual_nonnegative",
        ),
        CheckConstraint(
            "lease_expires_at > created_at",
            name="ck_ai_usage_reservation_lease",
        ),
        Index("ix_ai_usage_reservations_user_created", "user_id", "created_at"),
        Index(
            "ix_ai_usage_reservations_status_lease",
            "status",
            "lease_expires_at",
        ),
        Index("ix_ai_usage_reservations_created", "created_at"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    operation: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    model: Mapped[str] = mapped_column(String(128), nullable=False, default="unknown")
    usage_date: Mapped[date] = mapped_column(Date, nullable=False)
    reserved_input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reserved_output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reserved_requests: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    reserved_slots: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    actual_input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    actual_output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    usage_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="reserved")
    safe_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class AiUsageBucket(Base):
    """Daily UTC quota counters and concurrency slots shared across instances."""

    __tablename__ = "ai_usage_buckets"
    __table_args__ = (
        UniqueConstraint(
            "scope_key",
            "usage_kind",
            "usage_date",
            name="uq_ai_usage_bucket_scope",
        ),
        CheckConstraint("reserved >= 0", name="ck_ai_usage_bucket_reserved"),
        CheckConstraint("consumed >= 0", name="ck_ai_usage_bucket_consumed"),
        Index("ix_ai_usage_buckets_date", "usage_kind", "usage_date"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    scope_key: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[UUID | None] = mapped_column(
        UUIDChar32(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    usage_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    usage_date: Mapped[date] = mapped_column(Date, nullable=False, default=lambda: utc_now().date())
    reserved: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    consumed: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )
    # Reserved for future time-window support; unused by daily quotas.
    expires_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=lambda: datetime(9999, 12, 31, tzinfo=utc_now().tzinfo),
        server_default=text("'9999-12-31 00:00:00'"),
    )
