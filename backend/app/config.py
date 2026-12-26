from functools import lru_cache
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
    max_audio_duration_seconds: int = Field(default=7200, gt=0)
    transcription_provider: Literal["unconfigured", "mock"] = "unconfigured"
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
    transcription_max_retries: int = Field(default=2, ge=0, le=10)
    transcription_retry_delay_seconds: int = Field(default=5, ge=1, le=3600)
    worker_poll_interval_seconds: int = Field(default=5, ge=1, le=300)
    worker_stale_job_seconds: int = Field(default=900, ge=60, le=86400)
    transcription_user_daily_audio_seconds: int = Field(default=1800, gt=0)
    ai_provider: Literal["unconfigured", "groq", "mock"] = "unconfigured"
    ai_model: str = Field(
        default="llama-3.3-70b-versatile",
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

    @field_validator("cookie_path", "csrf_cookie_path")
    @classmethod
    def validate_cookie_paths(cls, value: str) -> str:
        if not value.startswith("/") or any(char in value for char in ";\r\n"):
            raise ValueError("must be an absolute cookie path")
        return value

    @model_validator(mode="after")
    def validate_cookie_and_cors_security(self) -> "Settings":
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
            self.cloudflare_account_id is not None
            and not re.fullmatch(r"[A-Fa-f0-9]{32}", self.cloudflare_account_id.strip())
        ):
            raise ValueError("Cloudflare account ID must be a 32-character hexadecimal ID")
        if self.groq_enabled and (
            not self.groq_free_tier_confirmed
            or self.groq_daily_audio_seconds_budget <= 0
        ):
            raise ValueError(
                "Groq requires explicit free-tier confirmation and a positive local budget"
            )
        if self.cloudflare_enabled and (
            not self.cloudflare_free_tier_confirmed
            or self.cloudflare_daily_neuron_budget <= 0
        ):
            raise ValueError(
                "Cloudflare requires explicit free-tier confirmation and a positive neuron budget"
            )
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
            if not self.cors_allow_origins:
                raise ValueError(
                    "production requires explicit CORS origins for credentialed requests"
                )
        return self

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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()