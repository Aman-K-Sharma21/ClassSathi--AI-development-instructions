"""add AI text-generation usage accounting

Revision ID: f1a2b3c4d5e6
Revises: d9e8f7a6b5c4
Create Date: 2026-12-30 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.models.types


revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, None] = "d9e8f7a6b5c4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ai_usage_reservations",
        sa.Column("id", app.models.types.UUIDChar32(), nullable=False),
        sa.Column("user_id", app.models.types.UUIDChar32(), nullable=False),
        sa.Column("operation", sa.String(length=32), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("reserved_input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("reserved_output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("reserved_requests", sa.Integer(), nullable=False),
        sa.Column("reserved_slots", sa.Integer(), nullable=False),
        sa.Column("actual_input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("actual_output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("usage_source", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("safe_error_code", sa.String(length=64), nullable=True),
        sa.Column("lease_expires_at", app.models.types.UTCDateTime(), nullable=False),
        sa.Column("created_at", app.models.types.UTCDateTime(), nullable=False),
        sa.Column("submitted_at", app.models.types.UTCDateTime(), nullable=True),
        sa.Column("settled_at", app.models.types.UTCDateTime(), nullable=True),
        sa.Column("updated_at", app.models.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "operation",
            "idempotency_key",
            name="uq_ai_usage_reservation_attempt",
        ),
        sa.CheckConstraint(
            "status IN ('reserved', 'submitted', 'settled', 'released', 'expired')",
            name="ck_ai_usage_reservation_status",
        ),
        sa.CheckConstraint(
            "reserved_input_tokens >= 0 AND reserved_output_tokens >= 0 "
            "AND reserved_requests >= 0 AND reserved_slots >= 0",
            name="ck_ai_usage_reservation_reserved_nonnegative",
        ),
        sa.CheckConstraint(
            "actual_input_tokens >= 0 AND actual_output_tokens >= 0",
            name="ck_ai_usage_reservation_actual_nonnegative",
        ),
        sa.CheckConstraint(
            "lease_expires_at > created_at",
            name="ck_ai_usage_reservation_lease",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_ai_usage_reservations_user_created",
        "ai_usage_reservations",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_ai_usage_reservations_status_lease",
        "ai_usage_reservations",
        ["status", "lease_expires_at"],
        unique=False,
    )
    op.create_index(
        "ix_ai_usage_reservations_created",
        "ai_usage_reservations",
        ["created_at"],
        unique=False,
    )

    op.create_table(
        "ai_usage_buckets",
        sa.Column("id", app.models.types.UUIDChar32(), nullable=False),
        sa.Column("scope_key", sa.String(length=64), nullable=False),
        sa.Column("user_id", app.models.types.UUIDChar32(), nullable=True),
        sa.Column("usage_kind", sa.String(length=32), nullable=False),
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("reserved", sa.BigInteger(), nullable=False),
        sa.Column("consumed", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", app.models.types.UTCDateTime(), nullable=False),
        sa.Column("expires_at", app.models.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "scope_key",
            "usage_kind",
            "usage_date",
            name="uq_ai_usage_bucket_scope",
        ),
        sa.CheckConstraint("reserved >= 0", name="ck_ai_usage_bucket_reserved"),
        sa.CheckConstraint("consumed >= 0", name="ck_ai_usage_bucket_consumed"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_ai_usage_buckets_date",
        "ai_usage_buckets",
        ["usage_kind", "usage_date"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("ai_usage_buckets", if_exists=True)
    op.drop_table("ai_usage_reservations", if_exists=True)
