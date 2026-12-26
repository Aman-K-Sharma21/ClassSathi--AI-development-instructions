from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UUIDChar32, UTCDateTime, mysql_table_options, utc_now

if TYPE_CHECKING:
    from app.models.lecture import Lecture
    from app.models.subject import Subject
    from app.models.user import User


class TopicPerformance(Base):
    __tablename__ = "topic_performance"
    __table_args__ = (
        CheckConstraint(
            "mastery_score >= 0 AND mastery_score <= 1",
            name="ck_topic_performance_mastery_score",
        ),
        CheckConstraint(
            "evidence_count >= 0",
            name="ck_topic_performance_evidence_count",
        ),
        CheckConstraint(
            "(subject_id IS NULL AND scope_key = "
            "'00000000000000000000000000000000') OR "
            "(subject_id IS NOT NULL AND scope_key = subject_id)",
            name="ck_topic_performance_scope_key",
        ),
        UniqueConstraint(
            "user_id",
            "scope_key",
            "topic_key",
            name="uq_topic_performance_user_scope_topic",
        ),
        Index("ix_topic_performance_user_mastery", "user_id", "mastery_score"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    subject_id: Mapped[UUID | None] = mapped_column(
        UUIDChar32(),
        ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=True,
    )
    scope_key: Mapped[UUID] = mapped_column(UUIDChar32(), nullable=False)
    topic_key: Mapped[str] = mapped_column(String(160), nullable=False)
    mastery_score: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    evidence_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    weak_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_assessed_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    user: Mapped["User"] = relationship(back_populates="topic_performance")
    subject: Mapped["Subject | None"] = relationship(back_populates="topic_performance")
    revision_tasks: Mapped[list["RevisionTask"]] = relationship(
        back_populates="topic_performance",
        passive_deletes="all",
    )


class RevisionPlan(Base):
    __tablename__ = "revision_plans"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_revision_plans_date_range"),
        CheckConstraint(
            "status IN ('active', 'completed', 'archived')",
            name="ck_revision_plans_status",
        ),
        Index(
            "ix_revision_plans_user_status_start",
            "user_id",
            "status",
            "start_date",
        ),
        Index("ix_revision_plans_subject_start", "subject_id", "start_date"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    subject_id: Mapped[UUID | None] = mapped_column(
        UUIDChar32(),
        ForeignKey("subjects.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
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

    user: Mapped["User"] = relationship(back_populates="revision_plans")
    subject: Mapped["Subject | None"] = relationship(back_populates="revision_plans")
    tasks: Mapped[list["RevisionTask"]] = relationship(
        back_populates="revision_plan",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="RevisionTask.position",
    )


class RevisionTask(Base):
    __tablename__ = "revision_tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'completed', 'skipped')",
            name="ck_revision_tasks_status",
        ),
        CheckConstraint("position >= 0", name="ck_revision_tasks_position"),
        Index(
            "ix_revision_tasks_plan_schedule_position",
            "revision_plan_id",
            "scheduled_for",
            "position",
        ),
        Index("ix_revision_tasks_plan_status", "revision_plan_id", "status"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    revision_plan_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("revision_plans.id", ondelete="CASCADE"),
        nullable=False,
    )
    topic_performance_id: Mapped[UUID | None] = mapped_column(
        UUIDChar32(),
        ForeignKey("topic_performance.id", ondelete="SET NULL"),
        nullable=True,
    )
    lecture_id: Mapped[UUID | None] = mapped_column(
        UUIDChar32(),
        ForeignKey("lectures.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    task_type: Mapped[str] = mapped_column(String(32), nullable=False)
    scheduled_for: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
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

    revision_plan: Mapped["RevisionPlan"] = relationship(back_populates="tasks")
    topic_performance: Mapped["TopicPerformance | None"] = relationship(
        back_populates="revision_tasks",
        passive_deletes="all",
    )
    lecture: Mapped["Lecture | None"] = relationship(
        back_populates="revision_tasks",
        passive_deletes="all",
    )