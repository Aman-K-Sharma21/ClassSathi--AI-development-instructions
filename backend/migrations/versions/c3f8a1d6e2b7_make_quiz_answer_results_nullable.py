"""make quiz answer results nullable before scoring

Revision ID: c3f8a1d6e2b7
Revises: a1c9e5f7b2d4
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3f8a1d6e2b7"
down_revision: Union[str, None] = "a1c9e5f7b2d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "quiz_answers",
        "is_correct",
        existing_type=sa.Boolean(),
        nullable=True,
    )
    op.alter_column(
        "quiz_answers",
        "points_awarded",
        existing_type=sa.Numeric(precision=6, scale=2),
        nullable=True,
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE quiz_answers SET is_correct = 0 "
            "WHERE is_correct IS NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE quiz_answers SET points_awarded = 0.00 "
            "WHERE points_awarded IS NULL"
        )
    )
    op.alter_column(
        "quiz_answers",
        "is_correct",
        existing_type=sa.Boolean(),
        nullable=False,
    )
    op.alter_column(
        "quiz_answers",
        "points_awarded",
        existing_type=sa.Numeric(precision=6, scale=2),
        nullable=False,
    )
