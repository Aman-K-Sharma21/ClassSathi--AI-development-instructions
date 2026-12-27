from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UUIDChar32, UTCDateTime, mysql_table_options, utc_now

if TYPE_CHECKING:
    from app.models.lecture import Lecture
    from app.models.user import User


class TutorConversation(Base):
    __tablename__ = "tutor_conversations"
    __table_args__ = (
        Index(
            "ix_tutor_conversations_user_created_at",
            "user_id",
            "created_at",
        ),
        Index(
            "ix_tutor_conversations_lecture_created_at",
            "lecture_id",
            "created_at",
        ),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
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
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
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

    user: Mapped["User"] = relationship(back_populates="tutor_conversations")
    lecture: Mapped["Lecture"] = relationship(back_populates="tutor_conversations")
    messages: Mapped[list["TutorMessage"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class TutorMessage(Base):
    __tablename__ = "tutor_messages"
    __table_args__ = (
        CheckConstraint(
            "role IN ('user', 'assistant')",
            name="ck_tutor_messages_role",
        ),
        Index(
            "ix_tutor_messages_conversation_created_at",
            "conversation_id",
            "created_at",
        ),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    conversation_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("tutor_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_refs: Mapped[list[dict[str, object]]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )

    conversation: Mapped["TutorConversation"] = relationship(
        back_populates="messages"
    )
