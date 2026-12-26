"""add transcription usage accounting and lecture language

Revision ID: 4ef7cabe9d26
Revises: 7ee61eab24c0
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.models.types import UTCDateTime, UUIDChar32

revision: str = "4ef7cabe9d26"
down_revision: Union[str, None] = "7ee61eab24c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "lectures",
        sa.Column("processing_language", sa.String(length=16), nullable=True),
    )
    op.create_table(
        "transcription_usage",
        sa.Column("id", UUIDChar32(length=32), nullable=False),
        sa.Column("request_identifier", UUIDChar32(length=32), nullable=False),
        sa.Column("user_id", UUIDChar32(length=32), nullable=False),
        sa.Column("lecture_id", UUIDChar32(length=32), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=True),
        sa.Column("audio_duration_seconds", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("processing_version", sa.Integer(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("usage_unit", sa.String(length=32), nullable=False),
        sa.Column("estimated_usage_units", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("actual_usage_units", sa.Numeric(precision=14, scale=3), nullable=True),
        sa.Column("actual_usage_source", sa.String(length=32), nullable=True),
        sa.Column("provider_request_id", sa.String(length=128), nullable=True),
        sa.Column("outcome", sa.String(length=24), nullable=False),
        sa.Column("safe_error_code", sa.String(length=64), nullable=True),
        sa.Column("rate_limit_metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.CheckConstraint(
            "outcome IN "
            "('reserved', 'succeeded', 'empty', 'rejected', 'failed', "
            "'uncertain', 'released')",
            name="ck_transcription_usage_outcome",
        ),
        sa.CheckConstraint(
            "estimated_usage_units >= 0",
            name="ck_transcription_usage_estimate",
        ),
        sa.CheckConstraint(
            "audio_duration_seconds > 0",
            name="ck_transcription_usage_audio_duration",
        ),
        sa.CheckConstraint(
            "processing_version > 0 AND attempt_number > 0 AND chunk_index >= 0",
            name="ck_transcription_usage_attempt_values",
        ),
        sa.ForeignKeyConstraint(["lecture_id"], ["lectures.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "request_identifier",
            name="uq_transcription_usage_request_identifier",
        ),
        sa.UniqueConstraint(
            "lecture_id",
            "processing_version",
            "provider",
            "chunk_index",
            "attempt_number",
            name="uq_transcription_usage_attempt",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index(
        "ix_transcription_usage_user_created",
        "transcription_usage",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_transcription_usage_provider_date",
        "transcription_usage",
        ["provider", "usage_date", "outcome"],
    )
    op.create_index(
        "ix_transcription_usage_lecture_version",
        "transcription_usage",
        ["lecture_id", "processing_version"],
    )
    op.create_table(
        "transcription_usage_buckets",
        sa.Column("id", UUIDChar32(length=32), nullable=False),
        sa.Column("scope_key", sa.String(length=64), nullable=False),
        sa.Column("user_id", UUIDChar32(length=32), nullable=True),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("usage_unit", sa.String(length=32), nullable=False),
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("reserved_units", sa.BigInteger(), nullable=False),
        sa.Column("consumed_units", sa.BigInteger(), nullable=False),
        sa.Column("blocked_until", UTCDateTime(), nullable=True),
        sa.CheckConstraint("reserved_units >= 0", name="ck_usage_bucket_reserved"),
        sa.CheckConstraint("consumed_units >= 0", name="ck_usage_bucket_consumed"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "scope_key",
            "provider",
            "usage_unit",
            "usage_date",
            name="uq_transcription_usage_bucket_scope",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index(
        "ix_transcription_usage_bucket_date",
        "transcription_usage_buckets",
        ["provider", "usage_date"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_transcription_usage_bucket_date",
        table_name="transcription_usage_buckets",
    )
    op.drop_table("transcription_usage_buckets")
    op.drop_index(
        "ix_transcription_usage_lecture_version",
        table_name="transcription_usage",
    )
    op.drop_index(
        "ix_transcription_usage_provider_date",
        table_name="transcription_usage",
    )
    op.drop_index(
        "ix_transcription_usage_user_created",
        table_name="transcription_usage",
    )
    op.drop_table("transcription_usage")
    op.drop_column("lectures", "processing_language")
