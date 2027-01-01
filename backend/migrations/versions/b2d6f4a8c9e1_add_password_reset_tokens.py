"""add password reset tokens

Revision ID: b2d6f4a8c9e1
Revises: f1a2b3c4d5e6
Create Date: 2026-12-31 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.models.types


revision: str = "b2d6f4a8c9e1"
down_revision: Union[str, None] = "f1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "password_reset_tokens",
        sa.Column("id", app.models.types.UUIDChar32(), nullable=False),
        sa.Column("user_id", app.models.types.UUIDChar32(), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("created_at", app.models.types.UTCDateTime(), nullable=False),
        sa.Column("expires_at", app.models.types.UTCDateTime(), nullable=False),
        sa.Column("used_at", app.models.types.UTCDateTime(), nullable=True),
        sa.Column("revoked_at", app.models.types.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_password_reset_tokens_hash"),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_password_reset_tokens_expiry",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_password_reset_tokens_user_expires",
        "password_reset_tokens",
        ["user_id", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    # Drop the table directly: MySQL refuses to drop an index that backs a
    # foreign-key constraint, so dropping the table (which removes its
    # constraints and indexes together) is the portable, safe order.
    op.drop_table("password_reset_tokens", if_exists=True)
