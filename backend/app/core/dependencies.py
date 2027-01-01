from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile

from app.config import Settings, get_settings
from app.core.exceptions import APIError
from app.core.security import TokenValidationError, decode_token
from app.database import get_db
from app.models import User
from app.services.auth_service import get_active_user
from app.services.email_service import EmailProvider, get_email_provider as _get_email_provider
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


def get_email_provider(
    settings: Settings = Depends(get_settings),
) -> EmailProvider | None:
    """Re-export from email_service for dependency injection."""
    return _get_email_provider(settings)


def get_audio_storage(
    settings: Settings = Depends(get_settings),
) -> AudioStorage:
    return create_audio_storage(settings)


_ALLOWED_AUDIO_UPLOAD_FILE_NAMES = {"file"}
_ALLOWED_AUDIO_UPLOAD_FIELD_NAMES = {"language"}


async def validate_audio_multipart(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    """Reject audio upload multipart forms that violate the configured limits.

    The check runs before authentication so malformed uploads are rejected
    without leaking whether the target lecture exists.
    """
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" not in content_type:
        return
    form = await request.form()
    items = list(form.multi_items())
    files = [value for _, value in items if isinstance(value, UploadFile)]
    fields = [(name, value) for name, value in items if not isinstance(value, UploadFile)]

    if len(files) > settings.audio_upload_max_files:
        raise APIError(
            400,
            "invalid_multipart_request",
            f"The request must contain at most {settings.audio_upload_max_files} file(s).",
        )
    if len(fields) > settings.audio_upload_max_fields:
        raise APIError(
            400,
            "invalid_multipart_request",
            f"The request must contain at most {settings.audio_upload_max_fields} form field(s).",
        )
    for name, value in items:
        if isinstance(value, UploadFile):
            if name not in _ALLOWED_AUDIO_UPLOAD_FILE_NAMES:
                raise APIError(
                    400,
                    "invalid_multipart_request",
                    f"Unexpected file field: {name}.",
                )
        else:
            if name not in _ALLOWED_AUDIO_UPLOAD_FIELD_NAMES:
                raise APIError(
                    400,
                    "invalid_multipart_request",
                    f"Unexpected form field: {name}.",
                )
            if len(value) > settings.audio_upload_max_part_size_bytes:
                raise APIError(
                    400,
                    "invalid_multipart_request",
                    f"The form field {name} exceeds the configured part size limit.",
                )
