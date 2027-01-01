from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import threading
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.config import Settings
from app.core.security import hash_password
from app.database import Base, create_database_engine
from app.main import create_app
from app.models import RateLimitBucket, User
from app.services.rate_limit_service import (
    cleanup_expired_buckets,
    consume_limit,
    get_client_ip,
    hash_identifier,
)

TEST_JWT_SECRET = "auth-test-secret-that-is-long-enough-and-not-a-placeholder"
MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "d9e8f7a6b5c4_add_rate_limit_buckets.py"
)


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "database_url": "sqlite+pysqlite:///:memory:",
        "cors_allow_origins": ["http://localhost:5173"],
        "audio_upload_dir": tmp_path / "audio-uploads",
        "jwt_secret_key": TEST_JWT_SECRET,
        "jwt_issuer": "classsathi-test",
        "jwt_audience": "classsathi-test-api",
        "cookie_secure": False,
        "cookie_samesite": "lax",
    }
    values.update(overrides)
    return Settings(**values)


def make_engine(settings: Settings) -> Engine:
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    return engine


@contextmanager
def client_for(
    settings: Settings,
    engine: Engine | None = None,
    *,
    client_address: tuple[str, int] = ("203.0.113.10", 50000),
) -> Generator[tuple[TestClient, Engine], None, None]:
    owns_engine = engine is None
    if engine is None:
        engine = make_engine(settings)
    application = create_app(settings)

    def override_get_db() -> Generator[Session, None, None]:
        with Session(engine) as db:
            yield db

    application.dependency_overrides[get_db_dependency()] = override_get_db
    application.dependency_overrides[get_settings_dependency()] = lambda: settings
    try:
        with TestClient(application, client=client_address) as client:
            yield client, engine
    finally:
        application.dependency_overrides.clear()
        if owns_engine:
            engine.dispose()


def get_db_dependency():
    from app.database import get_db

    return get_db


def get_settings_dependency():
    from app.config import get_settings

    return get_settings


def create_user(engine: Engine, *, email: str = "student@example.edu") -> User:
    user = User(
        email=email,
        password_hash=hash_password("correct horse battery staple"),
        display_name="Student",
        is_active=True,
    )
    with Session(engine) as db:
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


def request_with_peer(peer: str, forwarded: str | None = None) -> Request:
    headers = []
    if forwarded is not None:
        headers.append((b"x-forwarded-for", forwarded.encode("ascii")))
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/v1/subjects",
        "raw_path": b"/api/v1/subjects",
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": (peer, 50000),
        "server": ("testserver", 80),
    }
    return Request(scope)


def assert_rate_limited(response, *, code: str = "rate_limited") -> None:
    assert response.status_code == 429
    body = response.json()
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    assert body["error"]["request_id"]
    retry_after = response.headers.get("retry-after")
    assert retry_after is not None
    assert retry_after.isdigit()
    assert int(retry_after) >= 1


def test_general_api_limit_returns_standard_envelope_and_retry_after(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, rate_limit_general_limit=2)
    with client_for(settings) as (client, _):
        assert client.get("/api/v1/subjects").status_code == 401
        assert client.get("/api/v1/subjects").status_code == 401
        limited = client.get("/api/v1/subjects")
        assert_rate_limited(limited)
        assert limited.json()["error"]["details"] == []
        assert int(limited.headers["retry-after"]) <= 60


def test_general_api_limit_does_not_leak_rate_limit_storage_errors(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, rate_limit_general_limit=1)
    with client_for(settings) as (client, engine):
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE rate_limit_buckets"))
        failed = client.get("/api/v1/subjects")
        assert failed.status_code == 503
        body = failed.json()["error"]
        assert body["code"] == "rate_limit_unavailable"
        assert "temporarily unavailable" in body["message"]
        assert failed.headers["retry-after"] == "5"
        assert "rate_limit" not in body["message"].lower().replace(
            "rate limiting is temporarily unavailable", ""
        )


def test_login_limit_fails_closed_when_storage_is_unavailable(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    with client_for(settings) as (client, engine):
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE rate_limit_buckets"))
        failed = client.post(
            "/api/v1/auth/login",
            json={"email": "student@example.edu", "password": "wrong password"},
        )
        assert failed.status_code == 503
        assert failed.json()["error"]["code"] == "rate_limit_unavailable"


def test_health_endpoint_is_exempt_from_database_rate_limiting(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, rate_limit_general_limit=1)
    with client_for(settings) as (client, engine):
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE rate_limit_buckets"))
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/health").status_code == 200


def test_preflight_options_requests_are_not_rate_limited(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, rate_limit_general_limit=1)
    headers = {
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    }
    with client_for(settings) as (client, _):
        for _ in range(4):
            response = client.options("/api/v1/auth/login", headers=headers)
            assert response.status_code == 200
        assert client.options("/api/v1/auth/login", headers=headers).status_code == 200


def test_login_account_limit_is_generic_for_known_and_unknown_accounts(
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        rate_limit_login_ip_limit=100,
        rate_limit_login_account_limit=1,
        rate_limit_login_account_window_seconds=900,
    )
    with client_for(settings) as (client, engine):
        create_user(engine)
        wrong_known = client.post(
            "/api/v1/auth/login",
            json={"email": "student@example.edu", "password": "wrong password"},
        )
        assert wrong_known.status_code == 401
        limited_known = client.post(
            "/api/v1/auth/login",
            json={"email": "student@example.edu", "password": "wrong password"},
        )
        assert_rate_limited(limited_known)

        wrong_unknown = client.post(
            "/api/v1/auth/login",
            json={"email": "missing@example.edu", "password": "wrong password"},
        )
        assert wrong_unknown.status_code == 401
        limited_unknown = client.post(
            "/api/v1/auth/login",
            json={"email": "MISSING@example.edu", "password": "wrong password"},
        )
        assert_rate_limited(limited_unknown)
        assert (
            limited_known.json()["error"]["message"]
            == limited_unknown.json()["error"]["message"]
        )
        assert (
            limited_known.json()["error"]["code"]
            == limited_unknown.json()["error"]["code"]
        )


def test_login_account_limit_normalizes_email_and_separates_clients(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        rate_limit_login_ip_limit=100,
        rate_limit_login_account_limit=2,
        trusted_proxy_cidrs=["10.0.0.0/8"],
    )
    with client_for(
        settings,
        client_address=("10.0.0.5", 50000),
    ) as (client, _):
        first = client.post(
            "/api/v1/auth/login",
            json={"email": "Student@Example.EDU", "password": "wrong password"},
            headers={"X-Forwarded-For": "198.51.100.10"},
        )
        second = client.post(
            "/api/v1/auth/login",
            json={"email": "student@example.edu", "password": "wrong password"},
            headers={"X-Forwarded-For": "198.51.100.10"},
        )
        third = client.post(
            "/api/v1/auth/login",
            json={"email": "student@example.edu", "password": "wrong password"},
            headers={"X-Forwarded-For": "198.51.100.10"},
        )
        assert first.status_code == 401
        assert second.status_code == 401
        assert_rate_limited(third)
        other_ip = client.post(
            "/api/v1/auth/login",
            json={"email": "student@example.edu", "password": "wrong password"},
            headers={"X-Forwarded-For": "198.51.100.11"},
        )
        assert other_ip.status_code == 401


def test_login_success_resets_account_failed_attempt_bucket(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        rate_limit_login_ip_limit=100,
        rate_limit_login_account_limit=3,
    )
    with client_for(settings) as (client, engine):
        create_user(engine)
        wrong = {"email": "student@example.edu", "password": "wrong password"}
        for _ in range(2):
            assert client.post("/api/v1/auth/login", json=wrong).status_code == 401
        success = client.post(
            "/api/v1/auth/login",
            json={
                "email": "student@example.edu",
                "password": "correct horse battery staple",
            },
        )
        assert success.status_code == 200
        for _ in range(3):
            assert client.post("/api/v1/auth/login", json=wrong).status_code == 401
        assert_rate_limited(client.post("/api/v1/auth/login", json=wrong))


def test_login_per_ip_limit_applies_across_accounts(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        rate_limit_login_ip_limit=2,
        rate_limit_login_account_limit=100,
    )
    with client_for(settings) as (client, _):
        first = client.post(
            "/api/v1/auth/login",
            json={"email": "one@example.edu", "password": "wrong password"},
        )
        second = client.post(
            "/api/v1/auth/login",
            json={"email": "two@example.edu", "password": "wrong password"},
        )
        third = client.post(
            "/api/v1/auth/login",
            json={"email": "three@example.edu", "password": "wrong password"},
        )
        assert first.status_code == 401
        assert second.status_code == 401
        assert_rate_limited(third)


def test_register_rate_limit_is_separate_from_general_api(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        rate_limit_register_limit=1,
        rate_limit_general_limit=100,
    )
    with client_for(settings) as (client, _):
        first = client.post("/api/v1/auth/register", json={})
        second = client.post("/api/v1/auth/register", json={})
        assert first.status_code == 422
        assert_rate_limited(second)
        assert client.get("/api/v1/subjects").status_code == 401


def test_refresh_logout_me_and_general_limits_are_distinct(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        rate_limit_refresh_limit=1,
        rate_limit_logout_limit=1,
        rate_limit_auth_me_limit=1,
        rate_limit_general_limit=10,
    )
    with client_for(settings) as (client, _):
        assert client.post("/api/v1/auth/refresh").status_code == 401
        assert_rate_limited(client.post("/api/v1/auth/refresh"))

        assert client.post("/api/v1/auth/logout").status_code == 204
        assert_rate_limited(client.post("/api/v1/auth/logout"))

        assert client.get("/api/v1/auth/me").status_code == 401
        assert_rate_limited(client.get("/api/v1/auth/me"))

        assert client.get("/api/v1/subjects").status_code == 401


def test_processing_poll_and_audio_upload_have_dedicated_policies(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        rate_limit_general_limit=1,
        rate_limit_processing_poll_limit=2,
        rate_limit_audio_upload_limit=1,
    )
    lecture_id = uuid4()
    with client_for(settings) as (client, _):
        poll_url = f"/api/v1/lectures/{lecture_id}/processing"
        assert client.get(poll_url).status_code == 401
        assert client.get(poll_url).status_code == 401
        assert_rate_limited(client.get(poll_url))

        upload_url = f"/api/v1/lectures/{lecture_id}/audio"
        files = {"file": ("lecture.mp3", b"not-audio", "audio/mpeg")}
        assert client.post(upload_url, files=files).status_code == 401
        assert_rate_limited(client.post(upload_url, files=files))

        assert client.get("/api/v1/subjects").status_code == 401
        assert_rate_limited(client.get("/api/v1/subjects"))


def test_resource_intensive_operations_have_dedicated_policy(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        rate_limit_general_limit=1,
        rate_limit_resource_limit=2,
    )
    with client_for(settings) as (client, _):
        for _ in range(2):
            response = client.post("/api/v1/learning/gaps/detect", json={})
            assert response.status_code == 401
        assert_rate_limited(client.post("/api/v1/learning/gaps/detect", json={}))
        assert client.get("/api/v1/subjects").status_code == 401
        assert_rate_limited(client.get("/api/v1/subjects"))


def test_spoofed_forwarded_for_from_untrusted_peer_does_not_bypass_limit(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, rate_limit_general_limit=1)
    with client_for(settings, client_address=("203.0.113.7", 50000)) as (client, _):
        first = client.get(
            "/api/v1/subjects",
            headers={"X-Forwarded-For": "198.51.100.1"},
        )
        second = client.get(
            "/api/v1/subjects",
            headers={"X-Forwarded-For": "198.51.100.2"},
        )
        assert first.status_code == 401
        assert_rate_limited(second)


def test_client_ip_uses_trusted_proxy_chain_for_ipv4_and_ipv6(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        trusted_proxy_cidrs=["10.0.0.0/8", "2001:db8:1::/48"],
    )

    assert get_client_ip(request_with_peer("203.0.113.5"), settings) == "203.0.113.5"
    assert (
        get_client_ip(
            request_with_peer("10.1.2.3", "198.51.100.9, 10.0.0.4"),
            settings,
        )
        == "198.51.100.9"
    )
    assert (
        get_client_ip(
            request_with_peer("10.1.2.3", "2001:db8:2::44"),
            settings,
        )
        == "2001:db8:2::44"
    )
    assert (
        get_client_ip(
            request_with_peer("2001:db8:1::10", "203.0.113.77"),
            settings,
        )
        == "203.0.113.77"
    )
    # Untrusted peer ignores X-Forwarded-For entirely.
    assert (
        get_client_ip(
            request_with_peer("203.0.113.8", "198.51.100.9"),
            settings,
        )
        == "203.0.113.8"
    )
    # Malformed forwarded entries are skipped rather than crashing.
    assert (
        get_client_ip(
            request_with_peer("10.1.2.3", "not-an-ip, 198.51.100.6"),
            settings,
        )
        == "198.51.100.6"
    )


def test_bucket_keys_are_hmac_only_and_do_not_contain_ip_or_email(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, rate_limit_general_limit=100)
    with client_for(
        settings,
        client_address=("203.0.113.44", 50000),
    ) as (client, engine):
        assert client.get("/api/v1/subjects").status_code == 401
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "secret.student@example.edu", "password": "wrong password"},
            ).status_code
            == 401
        )
        with Session(engine) as db:
            keys = list(db.execute(select(RateLimitBucket.bucket_key)).scalars())
        assert keys
        for key in keys:
            assert len(key) == 64
            int(key, 16)
            assert "203.0.113.44" not in key
            assert "example.edu" not in key
            assert "secret.student" not in key

        same = hash_identifier(settings, "general_api", "203.0.113.44")
        different = hash_identifier(settings, "general_api", "203.0.113.45")
        assert same != different
        assert same in keys


def test_fixed_window_expiry_allows_requests_again(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    engine = make_engine(settings)
    base_time = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
    try:
        with Session(engine) as db:
            first = consume_limit(
                db,
                bucket_key="a" * 64,
                limit=1,
                window_seconds=60,
                now=base_time,
            )
            second = consume_limit(
                db,
                bucket_key="a" * 64,
                limit=1,
                window_seconds=60,
                now=base_time + timedelta(seconds=5),
            )
            third = consume_limit(
                db,
                bucket_key="a" * 64,
                limit=1,
                window_seconds=60,
                now=base_time + timedelta(seconds=61),
            )
        assert first.allowed is True
        assert first.retry_after_seconds == 60
        assert second.allowed is False
        assert 1 <= second.retry_after_seconds <= 55
        assert third.allowed is True
    finally:
        engine.dispose()


def test_cleanup_removes_expired_buckets_and_bounds_table_size(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    engine = make_engine(settings)
    now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
    try:
        with Session(engine) as db:
            for index in range(5):
                db.add(
                    RateLimitBucket(
                        bucket_key=f"{index:064x}",
                        hit_count=1,
                        expires_at=now - timedelta(seconds=10),
                        updated_at=now,
                    )
                )
            for index in range(5, 9):
                db.add(
                    RateLimitBucket(
                        bucket_key=f"{index:064x}",
                        hit_count=1,
                        expires_at=now + timedelta(seconds=120 - index),
                        updated_at=now,
                    )
                )
            db.commit()
            removed = cleanup_expired_buckets(
                db,
                now=now,
                batch_size=2,
                max_buckets=3,
            )
            remaining = list(db.execute(select(RateLimitBucket)).scalars())
        assert removed == 6
        assert len(remaining) == 3
        assert all(bucket.expires_at > now for bucket in remaining)
    finally:
        engine.dispose()


def test_atomic_counter_is_safe_under_concurrent_threads(tmp_path: Path) -> None:
    db_path = tmp_path / "concurrency.sqlite"
    engine = create_engine(
        f"sqlite+pysqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    workers = 24
    barrier = threading.Barrier(workers)
    results: list[bool] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def worker() -> None:
        try:
            with Session(engine) as db:
                barrier.wait(timeout=10)
                decision = consume_limit(
                    db,
                    bucket_key="b" * 64,
                    limit=10,
                    window_seconds=60,
                )
                with lock:
                    results.append(decision.allowed)
        except BaseException as exc:  # pragma: no cover - diagnostic collection
            with lock:
                errors.append(exc)

    try:
        threads = [threading.Thread(target=worker) for _ in range(workers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        assert not errors, errors
        assert len(results) == workers
        assert sum(results) == 10
        with Session(engine) as db:
            row = db.execute(
                select(RateLimitBucket.hit_count).where(
                    RateLimitBucket.bucket_key == "b" * 64
                )
            ).one()
        assert row[0] == workers
    finally:
        engine.dispose()


def test_two_app_instances_and_restart_share_persistent_counter(tmp_path: Path) -> None:
    db_path = tmp_path / "shared.sqlite"
    db_settings = Settings(
        _env_file=None,
        database_url=f"sqlite+pysqlite:///{db_path.as_posix()}",
    )
    settings = make_settings(tmp_path, rate_limit_general_limit=1)

    first_engine = create_database_engine(db_settings)
    Base.metadata.create_all(first_engine)
    second_engine = create_database_engine(db_settings)

    try:
        with client_for(settings, first_engine) as (first_client, _):
            assert first_client.get("/api/v1/subjects").status_code == 401
        with client_for(settings, second_engine) as (second_client, _):
            assert_rate_limited(second_client.get("/api/v1/subjects"))
        first_engine.dispose()

        restarted_engine = create_database_engine(db_settings)
        try:
            with client_for(settings, restarted_engine) as (restarted_client, _):
                assert_rate_limited(restarted_client.get("/api/v1/subjects"))
        finally:
            restarted_engine.dispose()
    finally:
        second_engine.dispose()
        if first_engine.pool is not None:
            first_engine.dispose()


def test_production_requires_strong_rate_limit_hmac_secret() -> None:
    with pytest.raises(Exception, match="strong rate-limit HMAC secret"):
        Settings(
            _env_file=None,
            environment="production",
            cookie_secure=True,
            cors_allow_origins=["https://classsathi.example"],
            audio_upload_dir=Path(__file__).resolve().parents[2] / "classsathi-test-audio",
            jwt_secret_key="auth-test-secret-that-is-long-enough-and-not-a-placeholder",
            email_backend="smtp",
            email_smtp_host="smtp.example.com",
            email_smtp_starttls=True,
            email_from_address="no-reply@example.com",
            password_reset_url_base="https://classsathi.example/reset-password",
        )
    with pytest.raises(Exception, match="strong rate-limit HMAC secret"):
        Settings(
            _env_file=None,
            environment="production",
            cookie_secure=True,
            cors_allow_origins=["https://classsathi.example"],
            audio_upload_dir=Path(__file__).resolve().parents[2] / "classsathi-test-audio",
            jwt_secret_key="auth-test-secret-that-is-long-enough-and-not-a-placeholder",
            email_backend="smtp",
            email_smtp_host="smtp.example.com",
            email_smtp_starttls=True,
            email_from_address="no-reply@example.com",
            password_reset_url_base="https://classsathi.example/reset-password",
            rate_limit_hmac_secret="placeholder-value-that-is-long-enough-000000",
        )
    valid = Settings(
        _env_file=None,
        environment="production",
        cookie_secure=True,
        cors_allow_origins=["https://classsathi.example"],
        audio_upload_dir=Path(__file__).resolve().parents[2] / "classsathi-test-audio",
        jwt_secret_key="auth-test-secret-that-is-long-enough-and-not-a-placeholder",
        email_backend="smtp",
        email_smtp_host="smtp.example.com",
        email_smtp_starttls=True,
        email_from_address="no-reply@example.com",
        password_reset_url_base="https://classsathi.example/reset-password",
        rate_limit_hmac_secret="k" * 48,
    )
    assert valid.rate_limit_hmac_secret.get_secret_value() == "k" * 48


def test_rate_limit_migration_upgrades_and_downgrades_sqlite(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite+pysqlite:///{(tmp_path / 'migration.sqlite').as_posix()}")
    spec = importlib.util.spec_from_file_location("rate_limit_migration", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "b7c4e9a1d2f6"
    assert module.revision == "d9e8f7a6b5c4"

    try:
        with engine.begin() as connection:
            context = MigrationContext.configure(connection)
            with Operations.context(context):
                module.upgrade()
        assert "rate_limit_buckets" in inspect(engine).get_table_names()
        index_names = {
            index["name"]
            for index in inspect(engine).get_indexes("rate_limit_buckets")
        }
        assert "ix_rate_limit_buckets_expires_at" in index_names

        with engine.begin() as connection:
            context = MigrationContext.configure(connection)
            with Operations.context(context):
                module.downgrade()
        assert "rate_limit_buckets" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()
