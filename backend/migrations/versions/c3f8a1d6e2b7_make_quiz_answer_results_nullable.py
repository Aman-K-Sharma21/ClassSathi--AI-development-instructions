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
    with op.batch_alter_table("quiz_answers") as batch_op:
        batch_op.alter_column(
            "is_correct",
            existing_type=sa.Boolean(),
            nullable=True,
        )
        batch_op.alter_column(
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
    with op.batch_alter_table("quiz_answers") as batch_op:
        batch_op.alter_column(
            "is_correct",
            existing_type=sa.Boolean(),
            nullable=False,
        )
        batch_op.alter_column(
            "points_awarded",
            existing_type=sa.Numeric(precision=6, scale=2),
            nullable=False,
        )
