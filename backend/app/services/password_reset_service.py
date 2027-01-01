from datetime import datetime, timedelta, timezone
import logging
import secrets
from urllib.parse import urlencode

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import hash_password, hash_password_reset_token
from app.models import PasswordResetToken, User, UserSession
from app.services.email_service import EmailMessage, EmailProvider

logger = logging.getLogger(__name__)


class InvalidPasswordResetToken(Exception):
    pass


class PasswordResetPersistenceError(Exception):
    pass


class EmailDeliveryUnavailable(Exception):
    pass


def _revoke_undelivered_token(db: Session, token_hash: str) -> None:
    """Best-effort revocation so an undelivered token is never usable."""
    try:
        with db.begin():
            db.execute(
                update(PasswordResetToken)
                .where(
                    PasswordResetToken.token_hash == token_hash,
                    PasswordResetToken.used_at.is_(None),
                    PasswordResetToken.revoked_at.is_(None),
                )
                .values(revoked_at=datetime.now(timezone.utc))
            )
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        logger.warning(
            "Failed to revoke an undelivered password reset token."
        )


def request_password_reset(
    db: Session,
    *,
    email: str,
    settings: Settings,
    email_provider: EmailProvider | None,
) -> None:
    """Create a single active reset token and deliver it if the account exists.

    The recovery state is committed before any external email call, so no
    database transaction or user-row lock is held during delivery. A commit
    failure never sends an email. If delivery fails, the newly created token
    is revoked and the caller still returns the same public response as for an
    unknown or inactive address.
    """
    if email_provider is None:
        raise EmailDeliveryUnavailable
    normalized_email = email.strip().lower()
    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_password_reset_token(raw_token)
    now = datetime.now(timezone.utc)
    recipient: str | None = None
    try:
        with db.begin():
            user = db.scalar(
                select(User)
                .where(User.email == normalized_email)
                .with_for_update()
            )
            if user is None or not user.is_active:
                return
            db.execute(
                update(PasswordResetToken)
                .where(
                    PasswordResetToken.user_id == user.id,
                    PasswordResetToken.used_at.is_(None),
                    PasswordResetToken.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            expires_at = now + timedelta(
                minutes=settings.password_reset_token_expire_minutes
            )
            db.add(
                PasswordResetToken(
                    user_id=user.id,
                    token_hash=token_hash,
                    created_at=now,
                    expires_at=expires_at,
                )
            )
            db.flush()
            recipient = user.email
    except SQLAlchemyError:
        db.rollback()
        raise PasswordResetPersistenceError from None

    if recipient is None:
        return
    link = (
        f"{settings.password_reset_url_base}?"
        f"{urlencode({'token': raw_token})}"
    )
    try:
        email_provider.send(
            EmailMessage(
                recipient=recipient,
                subject="Reset your ClassSathi password",
                body=(
                    "We received a request to reset your ClassSathi password.\n\n"
                    f"Open this link to choose a new password:\n{link}\n\n"
                    f"This link expires in "
                    f"{settings.password_reset_token_expire_minutes} minutes "
                    "and can be used once.\n"
                    "If you did not request this, you can ignore this email.\n"
                ),
            )
        )
    except Exception:
        _revoke_undelivered_token(db, token_hash)
        logger.warning(
            "Password reset email delivery failed; the new token was revoked."
        )
        return


def confirm_password_reset(
    db: Session,
    *,
    token: str,
    new_password: str,
    settings: Settings,
) -> None:
    """Consume one reset token, update the password and revoke all sessions."""
    token_hash = hash_password_reset_token(token)
    now = datetime.now(timezone.utc)
    new_password_hash = hash_password(new_password)
    try:
        with db.begin():
            claim = db.execute(
                update(PasswordResetToken)
                .where(
                    PasswordResetToken.token_hash == token_hash,
                    PasswordResetToken.used_at.is_(None),
                    PasswordResetToken.revoked_at.is_(None),
                )
                .values(used_at=now)
            )
            if claim.rowcount != 1:
                raise InvalidPasswordResetToken
            reset_token = db.scalar(
                select(PasswordResetToken).where(
                    PasswordResetToken.token_hash == token_hash
                )
            )
            if reset_token is None or reset_token.expires_at <= now:
                raise InvalidPasswordResetToken
            user = db.scalar(
                select(User)
                .where(User.id == reset_token.user_id)
                .with_for_update()
            )
            if user is None or not user.is_active:
                raise InvalidPasswordResetToken
            user.password_hash = new_password_hash
            db.execute(
                update(UserSession)
                .where(
                    UserSession.user_id == user.id,
                    UserSession.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
    except InvalidPasswordResetToken:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise PasswordResetPersistenceError from None
