"""Readiness checks for the ClassSathi API and worker.

These checks verify that required dependencies are available before the
application reports itself as ready to serve requests.
"""

import logging
import shutil
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.config import Settings, get_settings
from app.database import create_database_engine, engine as default_engine
from app.services.media_subprocess import (
    MediaSubprocessError,
    MediaSubprocessTimeout,
    run_media_subprocess,
)

_LOGGER = logging.getLogger(__name__)

# Cache ffprobe availability for this many seconds.
_FFPROBE_CACHE_TTL_SECONDS = 60.0
_FFPROBE_READINESS_TIMEOUT_SECONDS = 5.0
_ffprobe_cache: dict[str, Any] = {"available": None, "checked_at": 0.0}

# Cache the expected Alembic head revision (it does not change at runtime).
_expected_head_cache: str | None = None
_expected_head_loaded: bool = False


def get_expected_alembic_head() -> str | None:
    """Return the expected Alembic head revision from the script directory."""
    global _expected_head_cache, _expected_head_loaded
    if _expected_head_loaded:
        return _expected_head_cache
    try:
        backend_dir = Path(__file__).resolve().parents[2]
        config = Config(str(backend_dir / "alembic.ini"))
        script_dir = ScriptDirectory.from_config(config)
        _expected_head_cache = script_dir.get_current_head()
    except Exception:
        _LOGGER.warning("could not determine expected Alembic head", exc_info=True)
        _expected_head_cache = None
    _expected_head_loaded = True
    return _expected_head_cache


def check_database(settings: Settings) -> tuple[bool, str | None]:
    """Check database connectivity and migration head.

    Uses a try/finally lifecycle so the temporary engine is always disposed.
    Reuses the application's global engine when the supplied settings are the
    cached application settings, avoiding unnecessary engine creation.
    """
    db_engine = None
    owns_engine = True
    try:
        try:
            cached_settings = get_settings()
        except Exception:
            cached_settings = None
        if cached_settings is not None and settings is cached_settings:
            db_engine = default_engine
            owns_engine = False
        else:
            db_engine = create_database_engine(settings)

        current_revision = None
        with db_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            migration_context = MigrationContext.configure(connection)
            current_revision = migration_context.get_current_revision()

        expected_head = get_expected_alembic_head()
        if expected_head is not None and current_revision != expected_head:
            _LOGGER.warning(
                "database migration head mismatch",
                extra={
                    "current_revision": current_revision,
                    "expected_revision": expected_head,
                },
            )
            return False, "database_migration_mismatch"
        return True, None
    except Exception:
        _LOGGER.warning("database readiness check failed", exc_info=True)
        return False, "database_unavailable"
    finally:
        if owns_engine and db_engine is not None:
            try:
                db_engine.dispose()
            except Exception:
                _LOGGER.warning("database engine disposal failed", exc_info=True)


def check_storage(settings: Settings) -> tuple[bool, str | None]:
    """Check storage root exists, is a directory, and is writable."""
    root = settings.audio_upload_dir
    probe_path = None
    try:
        if not root.exists() or not root.is_dir():
            return False, "storage_unavailable"
        probe_path = root / f".readiness-{uuid4().hex}"
        probe_path.write_text("ok", encoding="utf-8")
        probe_path.unlink()
        probe_path = None
        return True, None
    except Exception:
        _LOGGER.warning("storage readiness check failed", exc_info=True)
        if probe_path is not None:
            try:
                probe_path.unlink(missing_ok=True)
            except OSError:
                pass
        return False, "storage_unavailable"


def check_ffprobe() -> tuple[bool, str | None]:
    """Check ffprobe availability and functionality (cached).

    Verifies that the executable can be discovered and runs a minimal
    version check through the restricted media subprocess wrapper.
    """
    now = time.monotonic()
    cached = _ffprobe_cache["available"]
    checked_at = _ffprobe_cache["checked_at"]
    if cached is not None and (now - checked_at) < _FFPROBE_CACHE_TTL_SECONDS:
        return cached, None if cached else "media_tool_unavailable"

    ffprobe_path = shutil.which("ffprobe")
    available = False
    if ffprobe_path is not None:
        try:
            result = run_media_subprocess(
                [ffprobe_path, "-version"],
                timeout_seconds=_FFPROBE_READINESS_TIMEOUT_SECONDS,
            )
            available = result.returncode == 0
        except (MediaSubprocessTimeout, MediaSubprocessError):
            available = False
        except Exception:
            _LOGGER.warning("ffprobe readiness check failed", exc_info=True)
            available = False

    _ffprobe_cache["available"] = available
    _ffprobe_cache["checked_at"] = now
    if not available:
        if ffprobe_path is None:
            _LOGGER.warning("ffprobe not found in PATH")
        else:
            _LOGGER.warning("ffprobe version check failed")
    return available, None if available else "media_tool_unavailable"


def run_readiness_checks(settings: Settings) -> dict[str, Any]:
    """Run all readiness checks and return a safe result dict."""
    db_ok, _ = check_database(settings)
    storage_ok, _ = check_storage(settings)
    ffprobe_ok, _ = check_ffprobe()

    checks = {
        "database": "ok" if db_ok else "fail",
        "storage": "ok" if storage_ok else "fail",
        "media_tools": "ok" if ffprobe_ok else "fail",
    }

    all_ok = db_ok and storage_ok and ffprobe_ok
    return {
        "status": "ready" if all_ok else "not_ready",
        "checks": checks,
    }


def verify_worker_dependencies(settings: Settings) -> None:
    """Verify worker dependencies; raise RuntimeError if any are unavailable."""
    db_ok, db_reason = check_database(settings)
    if not db_ok:
        raise RuntimeError(f"worker dependency unavailable: {db_reason}")

    storage_ok, storage_reason = check_storage(settings)
    if not storage_ok:
        raise RuntimeError(f"worker dependency unavailable: {storage_reason}")

    ffprobe_ok, ffprobe_reason = check_ffprobe()
    if not ffprobe_ok:
        raise RuntimeError(f"worker dependency unavailable: {ffprobe_reason}")


def reset_ffprobe_cache() -> None:
    """Reset the ffprobe cache (for testing)."""
    _ffprobe_cache["available"] = None
    _ffprobe_cache["checked_at"] = 0.0


def reset_expected_head_cache() -> None:
    """Reset the expected head cache (for testing)."""
    global _expected_head_cache, _expected_head_loaded
    _expected_head_cache = None
    _expected_head_loaded = False
