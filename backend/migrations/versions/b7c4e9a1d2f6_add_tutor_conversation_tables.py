"""add tutor conversation tables

Revision ID: b7c4e9a1d2f6
Revises: c3f8a1d6e2b7
Create Date: 2026-12-27 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.models.types


revision: str = "b7c4e9a1d2f6"
down_revision: Union[str, None] = "c3f8a1d6e2b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tutor_conversations",
        sa.Column(
            "id",
            app.models.types.UUIDChar32(length=32),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            app.models.types.UUIDChar32(length=32),
            nullable=False,
        ),
        sa.Column(
            "lecture_id",
            app.models.types.UUIDChar32(length=32),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column(
            "created_at",
            app.models.types.UTCDateTime(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            app.models.types.UTCDateTime(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["lecture_id"],
            ["lectures.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_tutor_conversations_lecture_created_at",
        "tutor_conversations",
        ["lecture_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_tutor_conversations_user_created_at",
        "tutor_conversations",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "tutor_messages",
        sa.Column(
            "id",
            app.models.types.UUIDChar32(length=32),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            app.models.types.UUIDChar32(length=32),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source_refs", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            app.models.types.UTCDateTime(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('user', 'assistant')",
            name="ck_tutor_messages_role",
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["tutor_conversations.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_tutor_messages_conversation_created_at",
        "tutor_messages",
        ["conversation_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_tutor_messages_conversation_created_at",
        table_name="tutor_messages",
    )
    op.drop_table("tutor_messages")
    op.drop_index(
        "ix_tutor_conversations_user_created_at",
        table_name="tutor_conversations",
    )
    op.drop_index(
        "ix_tutor_conversations_lecture_created_at",
        table_name="tutor_conversations",
    )
    op.drop_table("tutor_conversations")
