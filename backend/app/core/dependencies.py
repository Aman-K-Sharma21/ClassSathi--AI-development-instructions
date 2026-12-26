from uuid import UUID

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.exceptions import APIError
from app.core.security import TokenValidationError, decode_token
from app.database import get_db
from app.models import User
from app.services.auth_service import get_active_user
from app.services.file_service import AudioStorage, get_audio_storage as create_audio_storage

_bearer_scheme = HTTPBearer(auto_error=False)
_bearer_challenge = {"WWW-Authenticate": "Bearer"}


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    if credentials is None or credentials.scheme.casefold() != "bearer":
        raise APIError(
            401,
            "authentication_required",
            "A valid access token is required.",
            headers=_bearer_challenge,
        )

    try:
        claims = decode_token(credentials.credentials, "access", settings)
        user_id = UUID(str(claims["sub"]))
    except TokenValidationError:
        raise APIError(
            401,
            "invalid_token",
            "The access token is invalid or expired.",
            headers=_bearer_challenge,
        ) from None

    user = get_active_user(db, user_id)
    if user is None:
        raise APIError(
            401,
            "invalid_token",
            "The access token is invalid or expired.",
            headers=_bearer_challenge,
        )
    return user


def get_audio_storage(
    settings: Settings = Depends(get_settings),
) -> AudioStorage:
    return create_audio_storage(settings)