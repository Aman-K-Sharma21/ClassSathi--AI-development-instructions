from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UUIDChar32, UTCDateTime, mysql_table_options, utc_now

if TYPE_CHECKING:
    from app.models.user import User


class UserSession(Base):
    __tablename__ = "user_sessions"
    __table_args__ = (
        UniqueConstraint("jti", name="uq_user_sessions_jti"),
        UniqueConstraint("refresh_token_hash", name="uq_user_sessions_refresh_hash"),
        Index(
            "ix_user_sessions_user_revoked_expires",
            "user_id",
            "revoked_at",
            "expires_at",
        ),
        Index("ix_user_sessions_family_revoked", "family_id", "revoked_at"),
        Index("ix_user_sessions_expires_at", "expires_at"),
        mysql_table_options(),
    )

    id: Mapped[UUID] = mapped_column(UUIDChar32(), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        UUIDChar32(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    family_id: Mapped[UUID] = mapped_column(UUIDChar32(), nullable=False)
    jti: Mapped[str] = mapped_column(String(128), nullable=False)
    refresh_token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    replaced_by_session_id: Mapped[UUID | None] = mapped_column(
        UUIDChar32(),
        ForeignKey("user_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )

    user: Mapped["User"] = relationship(back_populates="sessions")
    replaced_by_session: Mapped["UserSession | None"] = relationship(
        remote_side="UserSession.id",
        foreign_keys=[replaced_by_session_id],
        back_populates="replaced_sessions",
    )
    replaced_sessions: Mapped[list["UserSession"]] = relationship(
        foreign_keys=[replaced_by_session_id],
        back_populates="replaced_by_session",
    )
