"""add transcript include definitions option

Revision ID: a1c9e5f7b2d4
Revises: 4ef7cabe9d26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1c9e5f7b2d4"
down_revision: Union[str, None] = "4ef7cabe9d26"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "transcripts",
        sa.Column(
            "include_definitions",
            sa.Boolean(),
            server_default=sa.text("1"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("transcripts", "include_definitions")
