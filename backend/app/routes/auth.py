from datetime import datetime, timezone
import secrets
from hmac import compare_digest

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.dependencies import get_current_user, get_email_provider
from app.core.exceptions import APIError
from app.core.rate_limit import (
    enforce_password_reset_account_limit,
    enforce_rate_limit,
    enforce_login_account_limit,
    reset_login_account_limit,
)
from app.database import get_db
from app.models import User
from app.schemas.auth import (
    AuthenticationData,
    AuthenticationResponse,
    LoginRequest,
    PasswordResetConfirmRequest,
    PasswordResetMessageData,
    PasswordResetMessageResponse,
    PasswordResetRequest,
    RefreshData,
    RefreshResponse,
    RegistrationRequest,
    UpdateProfileRequest,
    UserInformation,
    UserProfileInformation,
    UserProfileResponse,
)
from app.services.email_service import EmailProvider
from app.services.password_reset_service import (
    EmailDeliveryUnavailable,
    InvalidPasswordResetToken,
    PasswordResetPersistenceError,
    confirm_password_reset,
    request_password_reset,
)
from app.services.auth_service import (
    EmailAlreadyRegistered,
    InvalidCredentials,
    InvalidRefreshSession,
    IssuedSession,
    RegistrationPersistenceError,
    authenticate_user,
    register_user,
    reject_duplicate_refresh_tokens,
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
    request: Request,
    payload: RegistrationRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _: None = Depends(enforce_rate_limit),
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
    request: Request,
    payload: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _: None = Depends(enforce_rate_limit),
) -> AuthenticationResponse:
    bucket_key = enforce_login_account_limit(request, db, settings, str(payload.email))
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
    # Reset the per-account failed-login bucket on successful sign-in.
    reset_login_account_limit(db, bucket_key)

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
    _: None = Depends(enforce_rate_limit),
) -> RefreshResponse:
    candidates = _refresh_cookie_candidates(request, settings)
    if not candidates:
        raise APIError(
            401,
            "invalid_refresh_session",
            "A valid refresh session is required.",
        )
    _require_csrf(request, settings)

    try:
        if len(candidates) > 1:
            reject_duplicate_refresh_tokens(db, candidates, settings)
        issued = rotate_refresh_session(db, candidates[0], settings)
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
    _: None = Depends(enforce_rate_limit),
) -> Response:
    refresh_token = request.cookies.get(settings.cookie_name)
    if not refresh_token:
        response.status_code = 204
        return response

    _require_csrf(request, settings)
    try:
        revoke_refresh_session(db, refresh_token, settings)
    except InvalidRefreshSession:
        pass

    _clear_auth_cookies(response, settings)
    response.status_code = 204
    return response


@router.post(
    "/auth/password-reset/request",
    response_model=PasswordResetMessageResponse,
    status_code=202,
    summary="Request a password reset email",
)
def request_password_reset_route(
    request: Request,
    payload: PasswordResetRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _: None = Depends(enforce_rate_limit),
    email_provider: EmailProvider | None = Depends(get_email_provider),
) -> PasswordResetMessageResponse:
    enforce_password_reset_account_limit(request, db, settings, str(payload.email))
    try:
        request_password_reset(
            db,
            email=str(payload.email),
            settings=settings,
            email_provider=email_provider,
        )
    except EmailDeliveryUnavailable:
        raise APIError(
            503,
            "email_delivery_unavailable",
            "Password reset email delivery is currently unavailable.",
        ) from None
    except PasswordResetPersistenceError:
        raise APIError(
            500,
            "internal_error",
            "The password reset request could not be completed.",
        ) from None
    return PasswordResetMessageResponse(
        data=PasswordResetMessageData(
            message=(
                "If an account exists for this email, password reset "
                "instructions have been sent."
            ),
        ),
    )


@router.post(
    "/auth/password-reset/confirm",
    response_model=PasswordResetMessageResponse,
    summary="Confirm a password reset",
)
def confirm_password_reset_route(
    payload: PasswordResetConfirmRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _: None = Depends(enforce_rate_limit),
) -> PasswordResetMessageResponse:
    try:
        confirm_password_reset(
            db,
            token=payload.token,
            new_password=payload.new_password,
            settings=settings,
        )
    except InvalidPasswordResetToken:
        raise APIError(
            400,
            "invalid_or_expired_reset_token",
            "The password reset token is invalid or expired.",
        ) from None
    except PasswordResetPersistenceError:
        raise APIError(
            500,
            "internal_error",
            "The password reset could not be completed.",
        ) from None
    _clear_auth_cookies(response, settings)
    return PasswordResetMessageResponse(
        data=PasswordResetMessageData(
            message=(
                "Your password has been reset. Sign in again with your new "
                "password."
            ),
        ),
    )


@router.get(
    "/auth/me",
    response_model=UserProfileResponse,
    summary="Get the authenticated user",
)
def get_authenticated_user(
    request: Request,
    _: None = Depends(enforce_rate_limit),
    user: User = Depends(get_current_user),
) -> UserProfileResponse:
    return UserProfileResponse(
        data=UserProfileInformation.model_validate(user),
    )


@router.get(
    "/users/me",
    response_model=UserProfileResponse,
    summary="Get the authenticated user profile",
)
def get_authenticated_profile(
    request: Request,
    _: None = Depends(enforce_rate_limit),
    user: User = Depends(get_current_user),
) -> UserProfileResponse:
    return UserProfileResponse(
        data=UserProfileInformation.model_validate(user),
    )


@router.patch(
    "/users/me",
    response_model=UserProfileResponse,
    summary="Update the authenticated user profile",
)
def update_authenticated_profile(
    request: Request,
    payload: UpdateProfileRequest,
    db: Session = Depends(get_db),
    _: None = Depends(enforce_rate_limit),
    user: User = Depends(get_current_user),
) -> UserProfileResponse:
    user.display_name = payload.display_name
    user.timezone = payload.timezone
    try:
        db.commit()
        db.refresh(user)
    except SQLAlchemyError:
        db.rollback()
        raise APIError(
            500,
            "internal_error",
            "The profile could not be updated.",
        ) from None
    return UserProfileResponse(
        data=UserProfileInformation.model_validate(user),
    )


def _refresh_cookie_candidates(
    request: Request,
    settings: Settings,
) -> list[str]:
    """Collect distinct refresh cookie values from the raw Cookie headers."""
    values: list[str] = []
    for header in request.headers.getlist("cookie"):
        for part in header.split(";"):
            key, separator, value = part.strip().partition("=")
            if separator and key == settings.cookie_name and value:
                if value not in values:
                    values.append(value)
    return values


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
