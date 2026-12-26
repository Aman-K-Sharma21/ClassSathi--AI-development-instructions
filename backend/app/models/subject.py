from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UUIDChar32, UTCDateTime, mysql_table_options, utc_now

if TYPE_CHECKING:
    from app.models.lecture import Lecture
    from app.models.progress import RevisionPlan, TopicPerformance
    from app.models.user import User


class Subject(Base):
    __tablename__ = "subjects"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_subjects_user_id_name"),
        Index(
            "ix_subjects_user_updated_at",
            "user_id",
            "updated_at",
        ),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    color: Mapped[str | None] = mapped_column(String(16), nullable=True)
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

    user: Mapped["User"] = relationship(back_populates="subjects")
    lectures: Mapped[list["Lecture"]] = relationship(
        back_populates="subject",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    topic_performance: Mapped[list["TopicPerformance"]] = relationship(
        back_populates="subject",
        passive_deletes="all",
    )
    revision_plans: Mapped[list["RevisionPlan"]] = relationship(
        back_populates="subject",
        passive_deletes="all",
    )