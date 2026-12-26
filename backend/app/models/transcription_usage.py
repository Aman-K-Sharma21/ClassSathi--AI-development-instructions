from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.types import UUIDChar32, UTCDateTime, mysql_table_options, utc_now


class TranscriptionUsage(Base):
    __tablename__ = "transcription_usage"
    __table_args__ = (
        UniqueConstraint(
            "request_identifier",
            name="uq_transcription_usage_request_identifier",
        ),
        UniqueConstraint(
            "lecture_id",
            "processing_version",
            "provider",
            "chunk_index",
            "attempt_number",
            name="uq_transcription_usage_attempt",
        ),
        CheckConstraint(
            "outcome IN "
            "('reserved', 'succeeded', 'empty', 'rejected', 'failed', "
            "'uncertain', 'released')",
            name="ck_transcription_usage_outcome",
        ),
        CheckConstraint(
            "estimated_usage_units >= 0",
            name="ck_transcription_usage_estimate",
        ),
        CheckConstraint(
            "audio_duration_seconds > 0",
            name="ck_transcription_usage_audio_duration",
        ),
        CheckConstraint(
            "processing_version > 0 AND attempt_number > 0 AND chunk_index >= 0",
            name="ck_transcription_usage_attempt_values",
        ),
        Index("ix_transcription_usage_user_created", "user_id", "created_at"),
        Index(
            "ix_transcription_usage_provider_date",
            "provider",
            "usage_date",
            "outcome",
        ),
        Index(
            "ix_transcription_usage_lecture_version",
            "lecture_id",
            "processing_version",
        ),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    request_identifier: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        nullable=False,
        default=uuid4,
    )
    user_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    lecture_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("lectures.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    audio_duration_seconds: Mapped[Decimal] = mapped_column(
        Numeric(12, 3),
        nullable=False,
    )
    processing_version: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    usage_date: Mapped[date] = mapped_column(Date, nullable=False)
    usage_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    estimated_usage_units: Mapped[Decimal] = mapped_column(
        Numeric(14, 3),
        nullable=False,
    )
    actual_usage_units: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 3),
        nullable=True,
    )
    actual_usage_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    provider_request_id: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
    )
    outcome: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="reserved",
    )
    safe_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rate_limit_metadata: Mapped[dict[str, str | int | float]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )


class TranscriptionUsageBucket(Base):
    __tablename__ = "transcription_usage_buckets"
    __table_args__ = (
        UniqueConstraint(
            "scope_key",
            "provider",
            "usage_unit",
            "usage_date",
            name="uq_transcription_usage_bucket_scope",
        ),
        CheckConstraint("reserved_units >= 0", name="ck_usage_bucket_reserved"),
        CheckConstraint("consumed_units >= 0", name="ck_usage_bucket_consumed"),
        Index(
            "ix_transcription_usage_bucket_date",
            "provider",
            "usage_date",
        ),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    scope_key: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[UUID | None] = mapped_column(
        UUIDChar32(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    usage_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    usage_date: Mapped[date] = mapped_column(Date, nullable=False)
    reserved_units: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    consumed_units: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    blocked_until: Mapped[datetime | None] = mapped_column(
        UTCDateTime(),
        nullable=True,
    )
