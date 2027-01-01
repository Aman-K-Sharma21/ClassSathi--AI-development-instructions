from functools import lru_cache

import ipaddress
import json
from pathlib import Path
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

SUPPORTED_AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".webm"}
SUPPORTED_AUDIO_CONTENT_TYPES = {
    "audio/mpeg",
    "audio/wav",
    "audio/x-wav",
    "audio/mp4",
    "audio/x-m4a",
    "audio/webm",
}
AUDIO_CONTENT_TYPES_BY_EXTENSION = {
    ".mp3": {"audio/mpeg"},
    ".wav": {"audio/wav", "audio/x-wav"},
    ".m4a": {"audio/mp4", "audio/x-m4a"},
    ".webm": {"audio/webm"},
}


APP_DIRECTORY = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    app_name: str = Field(default="ClassSathi API", min_length=1, max_length=100)
    environment: str = Field(
        default="development",
        min_length=1,
        max_length=32,
        pattern=r"^[a-zA-Z0-9_-]+$",
    )
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    cors_allow_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    db_host: str = Field(default="localhost", min_length=1, max_length=255)
    db_port: int = Field(default=3306, ge=1, le=65535)
    db_name: str = Field(default="classsathi", min_length=1, max_length=64)
    db_user: str = Field(default="classsathi_app", min_length=1, max_length=128)
    db_password: SecretStr = Field(default=SecretStr(""), repr=False)
    database_url: SecretStr | None = Field(default=None, repr=False)
    jwt_secret_key: SecretStr = Field(default=SecretStr(""), repr=False)
    jwt_algorithm: Literal["HS256"] = "HS256"
    access_token_expire_minutes: int = Field(default=15, gt=0)
    refresh_token_expire_days: int = Field(default=30, gt=0)
    jwt_issuer: str = Field(default="classsathi", min_length=1, max_length=128)
    jwt_audience: str = Field(default="classsathi-api", min_length=1, max_length=128)
    cookie_name: str = Field(default="classsathi_refresh", min_length=1, max_length=128)
    csrf_cookie_name: str = Field(default="classsathi_csrf", min_length=1, max_length=128)
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    cookie_domain: str | None = None
    cookie_path: str = "/api/v1/auth"
    csrf_cookie_path: str = "/"
    csrf_header_name: str = Field(
        default="X-CSRF-Token",
        min_length=1,
        max_length=128,
    )
    audio_upload_dir: Path = Field(
        default=Path(__file__).resolve().parents[1] / "uploads",
    )
    max_audio_upload_bytes: int = Field(
        default=100_000_000,
        gt=0,
        le=100_000_000,
    )
    allowed_audio_extensions: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [".mp3", ".wav", ".m4a", ".webm"],
        min_length=1,
    )
    rate_limit_general_limit: int = Field(default=100, ge=1)
    rate_limit_general_window_seconds: int = Field(default=60, ge=1)
    rate_limit_auth_limit: int = Field(default=10, ge=1)
    rate_limit_auth_window_seconds: int = Field(default=60, ge=1)
    rate_limit_login_account_limit: int = Field(default=5, ge=1)
    rate_limit_login_account_window_seconds: int = Field(default=300, ge=1)
    rate_limit_login_ip_limit: int = Field(default=100, ge=1)
    rate_limit_login_ip_window_seconds: int = Field(default=60, ge=1)
    rate_limit_api_prefix: str = "/api/v1"
    allowed_audio_content_types: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "audio/mpeg",
            "audio/wav",
            "audio/x-wav",
            "audio/mp4",
            "audio/x-m4a",
            "audio/webm",
        ],
        min_length=1,
    )
    ai_usage_accounting_enabled: bool = True
    ai_usage_lease_seconds: int = 300
    ai_usage_user_daily_requests: int = 100
    ai_usage_global_daily_requests: int = 1000
    ai_usage_user_daily_tokens: int = 100000
    ai_usage_global_daily_tokens: int = 1000000
    ai_usage_user_concurrency: int = 5
    ai_usage_global_concurrency: int = 50
    ai_usage_cleanup_batch_size: int = 100
    ai_usage_cleanup_interval_seconds: int = 300
    ai_usage_max_reservations: int = 10000
    ai_usage_retention_days: int = Field(default=7, gt=0, le=365)
    ai_usage_notes_daily_requests: int = 100
    ai_usage_notes_max_input_tokens: int = 10000
    ai_usage_notes_max_output_tokens: int = 5000
    ai_usage_tutor_daily_requests: int = 100
    ai_usage_tutor_max_input_tokens: int = 10000
    ai_usage_tutor_max_output_tokens: int = 5000
    ai_usage_quiz_daily_requests: int = 100
    ai_usage_quiz_max_input_tokens: int = 10000
    ai_usage_quiz_max_output_tokens: int = 5000
    ai_usage_flashcards_daily_requests: int = 100
    ai_usage_flashcards_max_input_tokens: int = 10000
    ai_usage_flashcards_max_output_tokens: int = 5000
    storage_orphan_grace_seconds: int = 86400
    storage_cleanup_batch_size: int = 200
    storage_cleanup_max_batches: int = 10
    storage_cleanup_interval_seconds: int = Field(
        default=3600,
        ge=1,
        le=86400,
    )
    rate_limit_audio_upload_limit: int = 10
    rate_limit_audio_upload_window_seconds: int = 300
    rate_limit_auth_me_limit: int = 30
    rate_limit_auth_me_window_seconds: int = 60
    rate_limit_cleanup_batch_size: int = 100
    rate_limit_cleanup_interval_seconds: int = 300
    rate_limit_hmac_secret: SecretStr = Field(default=SecretStr(''), repr=False)
    rate_limit_logout_limit: int = 10
    rate_limit_logout_window_seconds: int = 60
    rate_limit_max_buckets: int = 10000
    rate_limit_password_reset_account_limit: int = 5
    rate_limit_password_reset_account_window_seconds: int = 3600
    rate_limit_password_reset_confirm_limit: int = 10
    rate_limit_password_reset_confirm_window_seconds: int = 300
    rate_limit_password_reset_request_limit: int = 5
    rate_limit_password_reset_request_window_seconds: int = 3600
    rate_limit_processing_poll_limit: int = 30
    rate_limit_processing_poll_window_seconds: int = 60
    rate_limit_refresh_limit: int = 30
    rate_limit_refresh_window_seconds: int = 300
    rate_limit_register_limit: int = 10
    rate_limit_register_window_seconds: int = 300
    rate_limit_resource_limit: int = 20
    rate_limit_resource_window_seconds: int = 300
    trusted_proxy_cidrs: Annotated[list[str], NoDecode] = Field(default_factory=list)
    audio_upload_body_overhead_bytes: int = Field(default=65_536, gt=0)
    audio_upload_max_files: int = Field(default=1, gt=0)
    audio_upload_max_fields: int = Field(default=1, gt=0)
    audio_upload_max_part_size_bytes: int = Field(default=4096, gt=0)
    cors_allow_credentials: bool = True
    email_backend: Literal["unconfigured", "file", "smtp"] = "unconfigured"
    email_from_address: str = 'no-reply@classsathi.local'
    email_outbox_dir: Path = Field(default=Path(__file__).resolve().parents[1] / 'email_outbox')
    email_smtp_host: str | None = None
    email_smtp_password: SecretStr | None = Field(default=None, repr=False)
    email_smtp_port: int = 587
    email_smtp_starttls: bool = True
    email_smtp_timeout_seconds: int = 10
    email_smtp_username: str | None = None
    max_request_body_bytes: int = Field(default=1_048_576, gt=0)
    password_reset_token_expire_minutes: int = Field(default=30, ge=5, le=120)
    password_reset_url_base: str = "https://app.classsathi.local/reset-password"
    security_headers_enabled: bool = True
    security_hsts_enabled: bool = False
    security_hsts_max_age_seconds: int = 31536000
    api_docs_enabled: bool | None = None
    max_audio_duration_seconds: int = Field(default=7200, gt=0)
    transcription_provider: Literal[
        "unconfigured",
        "mock",
        "groq",
        "cloudflare",
    ] = "unconfigured"
    groq_api_key: SecretStr | None = Field(default=None, repr=False)
    cloudflare_account_id: str | None = None
    cloudflare_api_token: SecretStr | None = Field(default=None, repr=False)
    transcription_routing_mode: Literal["automatic", "manual"] = "automatic"
    transcription_primary_provider: Literal["groq", "cloudflare"] = "groq"
    transcription_backup_provider: Literal["groq", "cloudflare"] = "cloudflare"
    transcription_manual_provider: Literal["groq", "cloudflare"] = "groq"
    transcription_automatic_fallback_enabled: bool = True
    transcription_external_processing_enabled: bool = False
    run_live_transcription_tests: bool = False
    groq_enabled: bool = False
    cloudflare_enabled: bool = False
    groq_free_tier_confirmed: bool = False
    cloudflare_free_tier_confirmed: bool = False
    transcription_timeout_seconds: int = Field(default=120, ge=1, le=3600)
    media_probe_timeout_seconds: int = Field(default=15, gt=0, le=3600)
    media_chunk_timeout_seconds: int = Field(default=120, gt=0, le=3600)
    transcription_max_retries: int = Field(default=2, ge=0, le=10)
    transcription_retry_delay_seconds: int = Field(default=5, ge=1, le=3600)
    worker_poll_interval_seconds: int = Field(default=5, ge=1, le=300)
    worker_stale_job_seconds: int = Field(default=900, ge=60, le=86400)
    transcription_user_daily_audio_seconds: int = Field(default=1800, gt=0)
    ai_provider: Literal["unconfigured", "groq", "mock"] = "unconfigured"
    ai_model: str = Field(
        default="openai/gpt-oss-20b",
        min_length=1,
        max_length=128,
    )
    ai_timeout_seconds: int = Field(default=60, ge=1, le=600)
    ai_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    groq_daily_audio_seconds_budget: int = Field(default=0, ge=0)
    cloudflare_daily_neuron_budget: int = Field(default=8000, ge=0, le=10_000)
    transcription_usage_safety_margin_percent: int = Field(default=20, ge=0, le=90)

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        validate_default=True,
    )

    @field_validator("app_name", "environment")
    @classmethod
    def reject_blank_strings(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("must not be blank")
        return normalized

    @field_validator("api_v1_prefix")
    @classmethod
    def validate_api_prefix(cls, value: str) -> str:
        if not re.fullmatch(r"/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", value):
            raise ValueError("must be an absolute path without a trailing slash")
        return value

    @field_validator("cors_allow_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, origins: object) -> object:
        if origins is None or origins == "":
            return []
        if isinstance(origins, str):
            try:
                return json.loads(origins)
            except json.JSONDecodeError:
                return [
                    origin.strip()
                    for origin in origins.split(",")
                    if origin.strip()
                ]
        return origins

    @field_validator(
        "allowed_audio_extensions",
        "allowed_audio_content_types",
        mode="before",
    )
    @classmethod
    def parse_audio_setting_lists(cls, values: object) -> object:
        if values is None or values == "":
            return []
        if isinstance(values, str):
            try:
                parsed = json.loads(values)
            except json.JSONDecodeError:
                return [item.strip() for item in values.split(",") if item.strip()]
            return parsed
        return values

    @field_validator("allowed_audio_extensions")
    @classmethod
    def normalize_audio_extensions(cls, values: list[str]) -> list[str]:
        if any(not isinstance(value, str) for value in values):
            raise ValueError("audio extensions must be strings")
        normalized = list(dict.fromkeys(value.strip().lower() for value in values))
        if any(not re.fullmatch(r"\.[a-z0-9]{1,8}", value) for value in normalized):
            raise ValueError("audio extensions must be dot-prefixed file extensions")
        if not set(normalized).issubset(SUPPORTED_AUDIO_EXTENSIONS):
            raise ValueError("audio extensions include an unsupported format")
        return normalized

    @field_validator("allowed_audio_content_types")
    @classmethod
    def normalize_audio_content_types(cls, values: list[str]) -> list[str]:
        if any(not isinstance(value, str) for value in values):
            raise ValueError("audio content types must be strings")
        normalized = list(
            dict.fromkeys(value.strip().lower().split(";", 1)[0] for value in values)
        )
        if any(not value.startswith("audio/") for value in normalized):
            raise ValueError("audio content types must be audio media types")
        if not set(normalized).issubset(SUPPORTED_AUDIO_CONTENT_TYPES):
            raise ValueError("audio content types include an unsupported format")
        return normalized

    @field_validator("audio_upload_dir", mode="before")
    @classmethod
    def resolve_audio_upload_dir(cls, value: object) -> Path:
        if not isinstance(value, (str, Path)):
            raise ValueError("audio upload directory must be a path")
        upload_dir = Path(value)
        if not upload_dir.is_absolute():
            upload_dir = Path(__file__).resolve().parents[1] / upload_dir
        return upload_dir.resolve()

    @field_validator("audio_upload_dir")
    @classmethod
    def validate_audio_upload_dir(cls, value: Path) -> Path:
        """Ensure the audio storage directory is safe and, in production,
        explicitly configured outside the application directory."""
        try:
            resolved = value.resolve()
        except (OSError, RuntimeError):
            raise ValueError(
                "audio upload directory must be a real, resolvable path"
            ) from None

        # Reject paths that escape via traversal at the filesystem level.
        try:
            resolved.relative_to(value.parent.resolve())
        except (OSError, RuntimeError, ValueError):
            raise ValueError(
                "audio upload directory must not escape its declared parent"
            ) from None

        # Production requires an explicit directory that is outside the
        # application tree. Development and test may use the default local
        # uploads directory.
        # NOTE: cls._env_file and cls.environment are checked at the model
        # level by validate_production_audio_storage below; this validator
        # only handles path-level safety.
        return resolved

    @field_validator("cors_allow_origins")
    @classmethod
    def validate_cors_origins(cls, origins: list[str]) -> list[str]:
        normalized_origins: list[str] = []
        for origin in origins:
            value = origin.strip()
            if not value or value == "*" or "*" in value:
                raise ValueError("CORS origins must be explicit origins, not wildcards")

            try:
                parts = urlsplit(value)
                parts.port
            except ValueError as exc:
                raise ValueError(f"invalid CORS origin: {value}") from exc

            if (
                parts.scheme not in {"http", "https"}
                or not parts.hostname
                or parts.username is not None
                or parts.password is not None
                or parts.path not in {"", "/"}
                or parts.query
                or parts.fragment
            ):
                raise ValueError(f"invalid CORS origin: {value}")

            normalized = f"{parts.scheme.lower()}://{parts.netloc.lower()}"
            if normalized not in normalized_origins:
                normalized_origins.append(normalized)

        return normalized_origins

    @field_validator("db_host", "db_name", "db_user")
    @classmethod
    def reject_blank_database_values(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("must not be blank")
        return normalized

    @field_validator("jwt_issuer", "jwt_audience")
    @classmethod
    def normalize_jwt_identifiers(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("must not be blank")
        return normalized

    @field_validator("ai_model")
    @classmethod
    def validate_ai_model(cls, value: str) -> str:
        normalized = value.strip()
        if (
            not re.fullmatch(r"[@A-Za-z0-9][@A-Za-z0-9._/-]{0,127}", normalized)
            or ".." in normalized
        ):
            raise ValueError("must be a valid provider model identifier")
        return normalized

    @field_validator("groq_api_key", "cloudflare_api_token", mode="before")
    @classmethod
    def normalize_provider_secret(cls, value: object) -> object:
        if value is None:
            return None
        secret = value.get_secret_value() if isinstance(value, SecretStr) else str(value)
        normalized = secret.strip()
        return SecretStr(normalized) if normalized else None

    @field_validator("cloudflare_account_id", mode="before")
    @classmethod
    def normalize_cloudflare_account_id(cls, value: object) -> object:
        if value is None:
            return None
        normalized = str(value).strip()
        return normalized or None

    @field_validator("cookie_name", "csrf_cookie_name", "csrf_header_name")
    @classmethod
    def validate_header_or_cookie_names(cls, value: str) -> str:
        normalized = value.strip()
        if not re.fullmatch(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+", normalized):
            raise ValueError("must be a valid HTTP header or cookie name")
        return normalized

    @field_validator("cookie_samesite", mode="before")
    @classmethod
    def normalize_cookie_samesite(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value

    @field_validator("cookie_domain", mode="before")
    @classmethod
    def normalize_cookie_domain(cls, value: object) -> object:
        if value is None:
            return None
        normalized = str(value).strip()
        if not normalized:
            return None
        if (
            not re.fullmatch(r"\.?[A-Za-z0-9.-]+", normalized)
            or ".." in normalized
        ):
            raise ValueError("must be a valid cookie domain")
        return normalized

    @field_validator("password_reset_url_base")
    @classmethod
    def validate_password_reset_url_base(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("password reset URL base must not be blank")
        parts = urlsplit(normalized)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.query
            or parts.fragment
            or parts.path in {"", "/"}
        ):
            raise ValueError("invalid password reset URL base")
        return normalized.rstrip("/")

    @field_validator("cookie_path", "csrf_cookie_path")
    @classmethod
    def validate_cookie_paths(cls, value: str) -> str:
        if not value.startswith("/") or any(char in value for char in ";\r\n"):
            raise ValueError("must be an absolute cookie path")
        return value

    @field_validator("rate_limit_hmac_secret", mode="after")
    @classmethod
    def validate_rate_limit_hmac_secret(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if len(secret.strip()) > 0 and len(secret.strip()) < 32:
            raise ValueError("rate-limit HMAC secret must be at least 32 characters")
        return value

    @model_validator(mode="after")
    def validate_cookie_and_cors_security(self) -> "Settings":
        if self.environment.casefold() == "production" and self.debug:
            raise ValueError("debug mode is not allowed in production")
        if self.email_backend == "smtp" and not (self.email_smtp_host or "").strip():
            raise ValueError(
                "email_smtp_host must be configured for the smtp email backend"
            )
        if self.security_hsts_enabled and not self.cookie_secure:
            raise ValueError("HSTS requires HTTPS")
        if self.api_docs_enabled is None:
            self.api_docs_enabled = self.environment.casefold() != "production"
        configured_types = set(self.allowed_audio_content_types)
        if any(
            not AUDIO_CONTENT_TYPES_BY_EXTENSION[extension] & configured_types
            for extension in self.allowed_audio_extensions
        ):
            raise ValueError(
                "each allowed audio extension requires a matching content type"
            )
        if (
            self.worker_stale_job_seconds <= self.transcription_timeout_seconds
            or self.worker_stale_job_seconds <= self.ai_timeout_seconds
        ):
            raise ValueError(
                "stale job timeout must exceed the provider timeouts"
            )
        if self.transcription_primary_provider == self.transcription_backup_provider:
            raise ValueError("primary and backup transcription providers must differ")
        if (
            self.transcription_provider == "mock"
            and self.environment.casefold() == "production"
        ):
            raise ValueError("the mock transcription provider is development-only")
        if (
            self.ai_provider == "mock"
            and self.environment.casefold() == "production"
        ):
            raise ValueError("the mock AI provider is development-only")
        if self.cookie_samesite == "none" and not self.cookie_secure:
            raise ValueError("SameSite=None cookies require Secure=true")
        if self.environment.casefold() == "production":
            if not self.cookie_secure:
                raise ValueError("production requires secure authentication cookies")
            if self.cors_allow_credentials and not self.cors_allow_origins:
                raise ValueError(
                    "production requires explicit CORS origins for credentialed requests"
                )
            jwt_secret = self.jwt_secret_key.get_secret_value()
            if (
                len(jwt_secret.encode("utf-8")) < 32
                or "CHANGE_ME" in jwt_secret.upper()
                or len(set(jwt_secret)) < 8
            ):
                raise ValueError(
                    "production requires a strong JWT signing secret"
                )
            secret = self.rate_limit_hmac_secret.get_secret_value().strip()
            if not secret:
                raise ValueError(
                    "production requires a strong rate-limit HMAC secret"
                )
            if len(secret) < 32:
                raise ValueError(
                    "production requires a strong rate-limit HMAC secret"
                )
            if secret.lower().startswith("placeholder"):
                raise ValueError(
                    "production requires a strong rate-limit HMAC secret"
                )
            if self.email_backend != "smtp":
                raise ValueError(
                    "production requires a configured email backend"
                )
            if urlsplit(self.password_reset_url_base).scheme != "https":
                raise ValueError(
                    "password reset URL base must use HTTPS in production"
                )
            if self.ai_provider != "unconfigured":
                if not self.ai_usage_accounting_enabled:
                    raise ValueError(
                        "production AI providers require AI usage accounting"
                    )
                required_quota_fields = {
                    "ai_usage_user_daily_requests",
                    "ai_usage_user_daily_tokens",
                    "ai_usage_global_daily_requests",
                    "ai_usage_global_daily_tokens",
                    "ai_usage_user_concurrency",
                    "ai_usage_global_concurrency",
                    "ai_usage_notes_daily_requests",
                    "ai_usage_tutor_daily_requests",
                    "ai_usage_quiz_daily_requests",
                    "ai_usage_flashcards_daily_requests",
                    "ai_usage_notes_max_input_tokens",
                    "ai_usage_notes_max_output_tokens",
                    "ai_usage_tutor_max_input_tokens",
                    "ai_usage_tutor_max_output_tokens",
                    "ai_usage_quiz_max_input_tokens",
                    "ai_usage_quiz_max_output_tokens",
                    "ai_usage_flashcards_max_input_tokens",
                    "ai_usage_flashcards_max_output_tokens",
                    "ai_usage_lease_seconds",
                }
                missing = sorted(
                    name
                    for name in required_quota_fields
                    if name not in self.model_fields_set
                )
                if missing:
                    raise ValueError(
                        "production AI providers require explicit AI usage quota configuration"
                    )
            app_dir = APP_DIRECTORY.resolve()
            upload_dir = self.audio_upload_dir.resolve()
            try:
                upload_dir.relative_to(app_dir)
            except (OSError, RuntimeError, ValueError):
                pass
            else:
                raise ValueError(
                    "production requires an explicit audio storage directory outside the application directory"
                )
        if self.cloudflare_account_id is not None:
            if not re.fullmatch(r"[A-Fa-f0-9]{32}", self.cloudflare_account_id.strip()):
                raise ValueError("Cloudflare account ID must be a 32-character hexadecimal ID")
        if self.transcription_provider == "groq":
            if (
                not self.groq_enabled
                or not self.groq_free_tier_confirmed
                or self.groq_daily_audio_seconds_budget <= 0
            ):
                raise ValueError(
                    "Groq requires explicit free-tier confirmation and a positive local budget"
                )
        if self.cloudflare_enabled:
            if (
                not self.cloudflare_free_tier_confirmed
                or self.cloudflare_daily_neuron_budget <= 0
            ):
                raise ValueError(
                    "Cloudflare requires explicit free-tier confirmation and a positive neuron budget"
                )
        return self

    @field_validator("trusted_proxy_cidrs", mode="before")
    @classmethod
    def parse_trusted_proxy_cidrs(cls, value: object) -> object:
        if value is None or value == "":
            return []
        if isinstance(value, str):
            items = [item.strip() for item in value.split(",") if item.strip()]
        elif isinstance(value, (list, tuple)):
            items = list(value)
        else:
            raise ValueError("trusted_proxy_cidrs must be a string or a list")
        normalized: list[str] = []
        for item in items:
            if not isinstance(item, str):
                raise ValueError("invalid trusted proxy CIDR")
            try:
                network = ipaddress.ip_network(item, strict=False)
            except ValueError:
                raise ValueError(f"invalid trusted proxy CIDR: {item}") from None
            normalized.append(str(network))
        return normalized

    @field_validator("trusted_proxy_cidrs")
    @classmethod
    def reject_catch_all_trusted_proxy_cidrs(cls, values: list[str]) -> list[str]:
        for entry in values:
            if entry in ("0.0.0.0/0", "::/0"):
                raise ValueError("match every address")
        return values
    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        normalized = value.get_secret_value().strip()
        if not normalized:
            raise ValueError("must not be blank when provided")
        url = make_url(normalized)
        if url.drivername not in {"mysql+pymysql", "sqlite", "sqlite+pysqlite"}:
            raise ValueError("database URL must use mysql+pymysql or SQLite")
        return SecretStr(normalized)


    @property
    def docs_enabled(self) -> bool:
        return bool(self.api_docs_enabled)

    def get_database_url(self) -> URL:
        if self.database_url is not None:
            return make_url(self.database_url.get_secret_value())

        return URL.create(
            drivername="mysql+pymysql",
            username=self.db_user,
            password=self.db_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
            query={"charset": "utf8mb4"},
        )

    def groq_configuration_status(self) -> dict[str, bool | str]:
        key = self.groq_api_key
        key_configured = key is not None and bool(key.get_secret_value().strip())
        return {
            "groq_key_configured": key_configured,
            "groq_enabled": self.groq_enabled,
            "ai_provider": self.ai_provider,
            "transcription_provider": self.transcription_provider,
            "external_processing_enabled": (
                self.transcription_external_processing_enabled
            ),
            "groq_free_tier_confirmed": self.groq_free_tier_confirmed,
            "groq_daily_budget_configured": (
                self.groq_daily_audio_seconds_budget > 0
            ),
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
