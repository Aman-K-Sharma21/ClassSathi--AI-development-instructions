from datetime import datetime, timezone
import secrets
from hmac import compare_digest

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.dependencies import get_current_user
from app.core.exceptions import APIError
from app.database import get_db
from app.models import User
from app.schemas.auth import (
    AuthenticationData,
    AuthenticationResponse,
    LoginRequest,
    RefreshData,
    RefreshResponse,
    RegistrationRequest,
    UserInformation,
    UserProfileInformation,
    UserProfileResponse,
)
from app.services.auth_service import (
    EmailAlreadyRegistered,
    InvalidCredentials,
    InvalidRefreshSession,
    IssuedSession,
    RegistrationPersistenceError,
    authenticate_user,
    register_user,
    revoke_refresh_session,
    rotate_refresh_session,
)

router = APIRouter(tags=["Authentication"])


@router.post(
    "/auth/register",
    response_model=AuthenticationResponse,
    status_code=201,
    summary="Register an account",
)
def register(
    payload: RegistrationRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthenticationResponse:
    try:
        issued = register_user(
            db,
            email=str(payload.email),
            password=payload.password,
            display_name=payload.display_name,
            user_timezone=payload.timezone,
            settings=settings,
        )
    except EmailAlreadyRegistered:
        raise APIError(
            409,
            "email_already_registered",
            "An account with this email already exists.",
        ) from None
    except RegistrationPersistenceError:
        raise APIError(
            500,
            "internal_error",
            "The account could not be created.",
        ) from None

    csrf_token = secrets.token_urlsafe(32)
    _set_auth_cookies(response, issued, csrf_token, settings)
    return AuthenticationResponse(
        data=AuthenticationData(
            user=UserInformation.model_validate(issued.user),
            access_token=issued.access_token,
            expires_in=issued.access_expires_in,
            csrf_token=csrf_token,
        )
    )


@router.post(
    "/auth/login",
    response_model=AuthenticationResponse,
    summary="Sign in",
)
def login(
    payload: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthenticationResponse:
    try:
        issued = authenticate_user(
            db,
            email=str(payload.email),
            password=payload.password,
            settings=settings,
        )
    except InvalidCredentials:
        raise APIError(
            401,
            "invalid_credentials",
            "Invalid email or password.",
        ) from None

    csrf_token = secrets.token_urlsafe(32)
    _set_auth_cookies(response, issued, csrf_token, settings)
    return AuthenticationResponse(
        data=AuthenticationData(
            user=UserInformation.model_validate(issued.user),
            access_token=issued.access_token,
            expires_in=issued.access_expires_in,
            csrf_token=csrf_token,
        )
    )


@router.post(
    "/auth/refresh",
    response_model=RefreshResponse,
    summary="Rotate the refresh session",
)
def refresh(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RefreshResponse:
    refresh_token = request.cookies.get(settings.cookie_name)
    if not refresh_token:
        raise APIError(
            401,
            "invalid_refresh_session",
            "A valid refresh session is required.",
        )
    _require_csrf(request, settings)

    try:
        issued = rotate_refresh_session(db, refresh_token, settings)
    except InvalidRefreshSession:
        raise APIError(
            401,
            "invalid_refresh_session",
            "A valid refresh session is required.",
        ) from None

    csrf_token = secrets.token_urlsafe(32)
    _set_auth_cookies(response, issued, csrf_token, settings)
    return RefreshResponse(
        data=RefreshData(
            access_token=issued.access_token,
            expires_in=issued.access_expires_in,
            csrf_token=csrf_token,
        )
    )


@router.post(
    "/auth/logout",
    status_code=204,
    response_model=None,
    responses={204: {"description": "No content"}},
    summary="Revoke the refresh session",
)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    refresh_token = request.cookies.get(settings.cookie_name)
    if refresh_token:
        _require_csrf(request, settings)
        revoke_refresh_session(db, refresh_token, settings)

    _clear_auth_cookies(response, settings)
    response.status_code = 204
    return response


@router.get(
    "/auth/me",
    response_model=UserProfileResponse,
    summary="Get the authenticated user",
)
def get_authenticated_user(
    user: User = Depends(get_current_user),
) -> UserProfileResponse:
    return UserProfileResponse(
        data=UserProfileInformation.model_validate(user),
    )


def _require_csrf(request: Request, settings: Settings) -> None:
    csrf_cookie = request.cookies.get(settings.csrf_cookie_name)
    csrf_header = request.headers.get(settings.csrf_header_name)
    if (
        not csrf_cookie
        or not csrf_header
        or not compare_digest(csrf_cookie, csrf_header)
    ):
        raise APIError(
            403,
            "csrf_failed",
            "CSRF validation failed.",
        )


def _set_auth_cookies(
    response: Response,
    issued: IssuedSession,
    csrf_token: str,
    settings: Settings,
) -> None:
    max_age = max(
        0,
        int((issued.refresh_expires_at - datetime.now(timezone.utc)).total_seconds()),
    )
    response.set_cookie(
        key=settings.cookie_name,
        value=issued.refresh_token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path=settings.cookie_path,
        domain=settings.cookie_domain,
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path=settings.csrf_cookie_path,
        domain=settings.cookie_domain,
    )


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.cookie_name,
        path=settings.cookie_path,
        domain=settings.cookie_domain,
        secure=settings.cookie_secure,
        httponly=True,
        samesite=settings.cookie_samesite,
    )
    response.delete_cookie(
        key=settings.csrf_cookie_name,
        path=settings.csrf_cookie_path,
        domain=settings.cookie_domain,
        secure=settings.cookie_secure,
        httponly=False,
        samesite=settings.cookie_samesite,
    )