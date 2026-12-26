from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import Base, create_database_engine, get_db
from app.main import create_app
from app.models import User

TEST_JWT_SECRET = "auth-test-secret-that-is-long-enough-and-not-a-placeholder"


@pytest.fixture
def auth_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        cors_allow_origins=["http://localhost:5173"],
        audio_upload_dir=tmp_path / "audio-uploads",
        jwt_secret_key=TEST_JWT_SECRET,
        jwt_issuer="classsathi-test",
        jwt_audience="classsathi-test-api",
        cookie_secure=False,
        cookie_samesite="lax",
    )


@pytest.fixture
def auth_engine() -> Generator[Engine, None, None]:
    engine = create_database_engine(
        Settings(
            _env_file=None,
            database_url="sqlite+pysqlite:///:memory:",
        )
    )
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture
def auth_client(
    auth_engine: Engine,
    auth_settings: Settings,
) -> Generator[TestClient, None, None]:
    application = create_app(auth_settings)

    def override_get_db() -> Generator[Session, None, None]:
        with Session(auth_engine) as db:
            yield db

    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[get_settings] = lambda: auth_settings
    try:
        with TestClient(application) as client:
            yield client
    finally:
        application.dependency_overrides.clear()


def create_auth_user(
    engine: Engine,
    *,
    email: str = "student@example.edu",
    password_hash: str,
    is_active: bool = True,
) -> User:
    user = User(
        email=email,
        password_hash=password_hash,
        display_name="Student",
        is_active=is_active,
    )
    with Session(engine) as db:
        db.add(user)
        db.commit()
        db.refresh(user)
        return user