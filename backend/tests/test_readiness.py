from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from alembic.config import Config
from alembic import command as alembic_command

from app.config import Settings
from app.services.media_subprocess import MediaSubprocessResult
from app.core.readiness import (
    check_database,
    check_ffprobe,
    reset_expected_head_cache,
    reset_ffprobe_cache,
    run_readiness_checks,
    verify_worker_dependencies,
)
from app.database import Base
from app.main import create_app
from app.workers.lecture_processor import run_worker

TEST_JWT_SECRET = "auth-test-secret-that-is-long-enough-and-not-a-placeholder"
RATE_LIMIT_SECRET = "k" * 48


def dev_settings(tmp_path: Path, **overrides: object) -> Settings:
    db_path = tmp_path / "test.db"
    if "database_url" not in overrides:
        _apply_migrations(db_path)
    storage_dir = tmp_path / "audio-uploads"
    storage_dir.mkdir(parents=True, exist_ok=True)
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "cors_allow_origins": ["http://localhost:5173"],
        "audio_upload_dir": storage_dir,
        "database_url": "sqlite:///" + db_path.as_posix(),
        "jwt_secret_key": TEST_JWT_SECRET,
        "jwt_issuer": "classsathi-test",
        "jwt_audience": "classsathi-test-api",
        "cookie_secure": False,
        "cookie_samesite": "lax",
        "rate_limit_hmac_secret": RATE_LIMIT_SECRET,
    }
    values.update(overrides)
    return Settings(**values)


def _apply_migrations(db_path: Path) -> None:
    import os
    from app.config import get_settings

    os.environ["DATABASE_URL"] = "sqlite:///" + db_path.as_posix()
    get_settings.cache_clear()
    # Build an in-memory Alembic config without a file name so env.py does
    # not call fileConfig(), which would disable existing test loggers.
    migrations_dir = Path(__file__).resolve().parents[1] / "migrations"
    cfg = Config()
    cfg.set_main_option("script_location", str(migrations_dir))
    alembic_command.upgrade(cfg, "head")
    del os.environ["DATABASE_URL"]
    get_settings.cache_clear()


def _migrated_settings(tmp_path: Path, **overrides: object) -> Settings:
    db_path = tmp_path / "ready.db"
    _apply_migrations(db_path)
    storage_dir = tmp_path / "audio-uploads"
    storage_dir.mkdir(parents=True, exist_ok=True)
    return dev_settings(
        tmp_path,
        database_url="sqlite:///" + db_path.as_posix(),
        audio_upload_dir=storage_dir,
        **overrides,
    )


def test_health_available_when_database_unavailable(tmp_path: Path) -> None:
    settings = dev_settings(
        tmp_path,
        database_url="sqlite:///nonexistent/path/db.sqlite",
    )
    application = create_app(settings)
    with TestClient(application) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "ok"


def test_ready_succeeds_when_all_dependencies_available(tmp_path: Path) -> None:
    settings = _migrated_settings(tmp_path)
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")):
        result = run_readiness_checks(settings)
    assert result["status"] == "ready"
    assert result["checks"]["database"] == "ok"
    assert result["checks"]["storage"] == "ok"
    assert result["checks"]["media_tools"] == "ok"


def test_ready_endpoint_returns_200_when_ready(tmp_path: Path) -> None:
    from app.config import get_settings

    settings = _migrated_settings(tmp_path)
    application = create_app(settings)
    application.dependency_overrides[get_settings] = lambda: settings
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")):
        with TestClient(application) as client:
            response = client.get("/api/v1/ready")
    application.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "ready"


def test_ready_database_connection_failure_returns_503(tmp_path: Path) -> None:
    storage_dir = tmp_path / "audio-uploads"
    storage_dir.mkdir(parents=True, exist_ok=True)
    settings = dev_settings(
        tmp_path,
        database_url="sqlite:///nonexistent/deeply/nested/db.sqlite",
        audio_upload_dir=storage_dir,
    )
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")):
        result = run_readiness_checks(settings)
    assert result["status"] == "not_ready"
    assert result["checks"]["database"] == "fail"


def test_ready_database_migration_mismatch_returns_503(tmp_path: Path) -> None:
    db_path = tmp_path / "unmigrated.db"
    engine = create_engine("sqlite:///" + db_path.as_posix())
    Base.metadata.create_all(engine)
    engine.dispose()
    storage_dir = tmp_path / "audio-uploads"
    storage_dir.mkdir(parents=True, exist_ok=True)
    settings = dev_settings(
        tmp_path,
        database_url="sqlite:///" + db_path.as_posix(),
        audio_upload_dir=storage_dir,
    )
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")):
        result = run_readiness_checks(settings)
    assert result["status"] == "not_ready"
    assert result["checks"]["database"] == "fail"


def test_ready_endpoint_returns_503_on_db_failure(tmp_path: Path) -> None:
    storage_dir = tmp_path / "audio-uploads"
    storage_dir.mkdir(parents=True, exist_ok=True)
    settings = dev_settings(
        tmp_path,
        database_url="sqlite:///nonexistent/deeply/nested/db.sqlite",
        audio_upload_dir=storage_dir,
    )
    from app.config import get_settings

    application = create_app(settings)
    application.dependency_overrides[get_settings] = lambda: settings
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")):
        with TestClient(application) as client:
            response = client.get("/api/v1/ready")
    application.dependency_overrides.clear()
    assert response.status_code == 503


def test_ready_storage_missing_returns_503(tmp_path: Path) -> None:
    db_path = tmp_path / "ready.db"
    _apply_migrations(db_path)
    settings = dev_settings(
        tmp_path,
        database_url="sqlite:///" + db_path.as_posix(),
        audio_upload_dir=tmp_path / "nonexistent-storage",
    )
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")):
        result = run_readiness_checks(settings)
    assert result["status"] == "not_ready"
    assert result["checks"]["storage"] == "fail"


def test_ready_storage_unwritable_returns_503(tmp_path: Path) -> None:
    settings = _migrated_settings(tmp_path)
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")), patch(
        "pathlib.Path.write_text",
        side_effect=OSError("permission denied"),
    ):
        result = run_readiness_checks(settings)
    assert result["status"] == "not_ready"
    assert result["checks"]["storage"] == "fail"


def test_ready_storage_probe_file_cleaned_up(tmp_path: Path) -> None:
    settings = _migrated_settings(tmp_path)
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")):
        run_readiness_checks(settings)
    remaining = list(settings.audio_upload_dir.glob(".readiness-*"))
    assert remaining == []


def test_ready_ffprobe_unavailable_returns_not_ready(tmp_path: Path) -> None:
    settings = _migrated_settings(tmp_path)
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with patch("shutil.which", return_value=None):
        result = run_readiness_checks(settings)
    assert result["status"] == "not_ready"
    assert result["checks"]["media_tools"] == "fail"


def test_ready_ffprobe_result_cached() -> None:
    reset_ffprobe_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")) as mock_which:
        check_ffprobe()
        check_ffprobe()
        assert mock_which.call_count == 1


def test_ready_response_does_not_expose_sensitive_data(tmp_path: Path) -> None:
    from app.config import get_settings

    settings = _migrated_settings(tmp_path)
    application = create_app(settings)
    application.dependency_overrides[get_settings] = lambda: settings
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")):
        with TestClient(application) as client:
            response = client.get("/api/v1/ready")
    application.dependency_overrides.clear()
    body = response.text
    assert str(settings.audio_upload_dir) not in body
    assert "password" not in body.lower()
    assert "traceback" not in body.lower()
    assert "sqlite" not in body.lower()


def test_ready_recovers_after_temporary_failure(tmp_path: Path) -> None:
    settings = _migrated_settings(tmp_path)
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with patch("shutil.which", return_value=None):
        result1 = run_readiness_checks(settings)
    assert result1["status"] == "not_ready"
    reset_ffprobe_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")):
        result2 = run_readiness_checks(settings)
    assert result2["status"] == "ready"


def test_worker_does_not_claim_jobs_when_db_unavailable(tmp_path: Path) -> None:
    storage_dir = tmp_path / "audio-uploads"
    storage_dir.mkdir(parents=True, exist_ok=True)
    settings = dev_settings(
        tmp_path,
        database_url="sqlite:///nonexistent/deeply/nested/db.sqlite",
        audio_upload_dir=storage_dir,
    )
    claimed: list = []

    def fake_claim(db, s):
        claimed.append(True)
        return None

    with patch("app.workers.lecture_processor.claim_queued_lecture", fake_claim):
        run_worker(settings, verify_dependencies=True)
    assert claimed == []


def test_worker_does_not_claim_jobs_when_ffprobe_unavailable(tmp_path: Path) -> None:
    settings = _migrated_settings(tmp_path)
    claimed: list = []

    def fake_claim(db, s):
        claimed.append(True)
        return None

    reset_ffprobe_cache()
    with patch(
        "app.workers.lecture_processor.claim_queued_lecture", fake_claim
    ), patch("shutil.which", return_value=None):
        run_worker(settings, verify_dependencies=True)
    assert claimed == []


def test_worker_verify_dependencies_raises_on_missing_storage(tmp_path: Path) -> None:
    db_path = tmp_path / "ready.db"
    _apply_migrations(db_path)
    settings = dev_settings(
        tmp_path,
        database_url="sqlite:///" + db_path.as_posix(),
        audio_upload_dir=tmp_path / "nonexistent-storage",
    )
    reset_ffprobe_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")):
        with pytest.raises(RuntimeError, match="storage_unavailable"):
            verify_worker_dependencies(settings)


def test_worker_verify_dependencies_passes_when_available(tmp_path: Path) -> None:
    settings = _migrated_settings(tmp_path)
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with patch("shutil.which", return_value="/usr/bin/ffprobe"), patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")):
        verify_worker_dependencies(settings)


# ----------------------------------------------------------------------
# Database engine lifecycle (mocked)
# ----------------------------------------------------------------------
from unittest.mock import MagicMock, patch as _patch


def test_db_engine_disposed_on_success(tmp_path: Path) -> None:
    settings = dev_settings(tmp_path)
    mock_engine = MagicMock()
    mock_ctx = MagicMock()
    mock_ctx.get_current_revision.return_value = "b2d6f4a8c9e1"
    with _patch("app.core.readiness.create_database_engine", return_value=mock_engine), \
         _patch("app.core.readiness.MigrationContext") as mock_mc, \
         _patch("app.core.readiness.get_expected_alembic_head", return_value="b2d6f4a8c9e1"):
        mock_mc.configure.return_value = mock_ctx
        result = check_database(settings)
    assert result == (True, None)
    mock_engine.dispose.assert_called_once()


def test_db_engine_disposed_on_connection_failure(tmp_path: Path) -> None:
    settings = dev_settings(tmp_path)
    mock_engine = MagicMock()
    mock_engine.connect.side_effect = RuntimeError("conn fail")
    with _patch("app.core.readiness.create_database_engine", return_value=mock_engine), \
         _patch("app.core.readiness.get_expected_alembic_head", return_value="b2d6f4a8c9e1"):
        result = check_database(settings)
    assert result == (False, "database_unavailable")
    mock_engine.dispose.assert_called_once()


def test_db_engine_disposed_on_migration_mismatch(tmp_path: Path) -> None:
    settings = dev_settings(tmp_path)
    mock_engine = MagicMock()
    mock_ctx = MagicMock()
    mock_ctx.get_current_revision.return_value = "oldrev"
    with _patch("app.core.readiness.create_database_engine", return_value=mock_engine), \
         _patch("app.core.readiness.MigrationContext") as mock_mc, \
         _patch("app.core.readiness.get_expected_alembic_head", return_value="b2d6f4a8c9e1"):
        mock_mc.configure.return_value = mock_ctx
        result = check_database(settings)
    assert result == (False, "database_migration_mismatch")
    mock_engine.dispose.assert_called_once()


def test_db_engine_not_reused_across_requests(tmp_path: Path) -> None:
    settings = dev_settings(tmp_path)
    mock_engine = MagicMock()
    mock_ctx = MagicMock()
    mock_ctx.get_current_revision.return_value = "b2d6f4a8c9e1"
    with _patch("app.core.readiness.create_database_engine", return_value=mock_engine) as mock_create, \
         _patch("app.core.readiness.MigrationContext") as mock_mc, \
         _patch("app.core.readiness.get_expected_alembic_head", return_value="b2d6f4a8c9e1"):
        mock_mc.configure.return_value = mock_ctx
        check_database(settings)
        check_database(settings)
    assert mock_create.call_count == 2
    assert mock_engine.dispose.call_count == 2


# ----------------------------------------------------------------------
# ffprobe functionality
# ----------------------------------------------------------------------
def test_ffprobe_version_check_succeeds() -> None:
    reset_ffprobe_cache()
    with _patch("app.core.readiness.shutil.which", return_value="/usr/bin/ffprobe"), \
         _patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="ffprobe version", stderr="")):
        ok, reason = check_ffprobe()
    assert ok is True
    assert reason is None


def test_ffprobe_missing() -> None:
    reset_ffprobe_cache()
    with _patch("app.core.readiness.shutil.which", return_value=None):
        ok, reason = check_ffprobe()
    assert ok is False
    assert reason == "media_tool_unavailable"


def test_ffprobe_nonzero_exit() -> None:
    reset_ffprobe_cache()
    with _patch("app.core.readiness.shutil.which", return_value="/usr/bin/ffprobe"), \
         _patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=1, stdout="", stderr="err")):
        ok, _ = check_ffprobe()
    assert ok is False


def test_ffprobe_timeout() -> None:
    from app.services.media_subprocess import MediaSubprocessTimeout

    reset_ffprobe_cache()
    with _patch("app.core.readiness.shutil.which", return_value="/usr/bin/ffprobe"), \
         _patch("app.core.readiness.run_media_subprocess", side_effect=MediaSubprocessTimeout):
        ok, _ = check_ffprobe()
    assert ok is False


def test_ffprobe_restricted_args_and_timeout() -> None:
    reset_ffprobe_cache()
    with _patch("app.core.readiness.shutil.which", return_value="/usr/bin/ffprobe"), \
         _patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")) as mock_run:
        check_ffprobe()
    args, kwargs = mock_run.call_args
    assert args[0] == ["/usr/bin/ffprobe", "-version"]
    assert kwargs["timeout_seconds"] == 5.0


def test_ffprobe_cache_expiry_triggers_fresh_check() -> None:
    import time as _time

    reset_ffprobe_cache()
    with _patch("app.core.readiness.shutil.which", return_value="/usr/bin/ffprobe"), \
         _patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")) as mock_run:
        check_ffprobe()
        assert mock_run.call_count == 1
        from app.core import readiness as _r

        _r._ffprobe_cache["checked_at"] = _time.monotonic() - 1000
        check_ffprobe()
        assert mock_run.call_count == 2


def test_ffprobe_cached_does_not_repeat() -> None:
    reset_ffprobe_cache()
    with _patch("app.core.readiness.shutil.which", return_value="/usr/bin/ffprobe"), \
         _patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="", stderr="")) as mock_run:
        check_ffprobe()
        check_ffprobe()
        assert mock_run.call_count == 1


def test_worker_refuses_when_ffprobe_unusable(tmp_path: Path) -> None:
    settings = _migrated_settings(tmp_path)
    reset_ffprobe_cache()
    claimed: list = []

    def fake_claim(db, s):
        claimed.append(True)
        return None

    with _patch("app.workers.lecture_processor.claim_queued_lecture", fake_claim), \
         _patch("app.core.readiness.shutil.which", return_value=None):
        run_worker(settings, verify_dependencies=True)
    assert claimed == []


def test_ready_response_no_tool_paths_or_output(tmp_path: Path) -> None:
    from app.config import get_settings

    settings = _migrated_settings(tmp_path)
    application = create_app(settings)
    application.dependency_overrides[get_settings] = lambda: settings
    reset_ffprobe_cache()
    reset_expected_head_cache()
    with _patch("app.core.readiness.shutil.which", return_value="/usr/bin/ffprobe"), \
         _patch("app.core.readiness.run_media_subprocess", return_value=MediaSubprocessResult(returncode=0, stdout="ffprobe version 6.0", stderr="debug info")):
        with TestClient(application) as client:
            response = client.get("/api/v1/ready")
    application.dependency_overrides.clear()
    body = response.text
    assert "/usr/bin/ffprobe" not in body
    assert "ffprobe version 6.0" not in body
    assert "debug info" not in body
