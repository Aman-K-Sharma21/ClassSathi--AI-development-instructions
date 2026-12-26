from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.database as database
from app.config import Settings
from app.database import create_database_engine, get_db


def sqlite_settings(database_url: str = "sqlite+pysqlite:///:memory:") -> Settings:
    return Settings(database_url=database_url)


def test_sqlite_engine_creation_and_select_one() -> None:
    engine = create_database_engine(sqlite_settings())

    try:
        assert engine.dialect.name == "sqlite"
        assert isinstance(engine.pool, StaticPool)
        with engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        engine.dispose()


def test_session_factory_binds_to_test_engine() -> None:
    engine = create_database_engine(sqlite_settings())
    test_session_factory = sessionmaker(bind=engine)

    with test_session_factory() as session:
        assert session.execute(text("SELECT 1")).scalar_one() == 1

    engine.dispose()


def test_get_db_closes_session_after_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_database_engine(sqlite_settings())

    class TrackingSession(Session):
        was_closed = False

        def close(self) -> None:
            self.was_closed = True
            super().close()

    created_sessions: list[TrackingSession] = []

    def session_factory() -> TrackingSession:
        session = TrackingSession(bind=engine)
        created_sessions.append(session)
        return session

    monkeypatch.setattr(database, "SessionLocal", session_factory)
    db_generator: Generator[Session, None, None] = get_db()
    session = next(db_generator)
    assert session.execute(text("SELECT 1")).scalar_one() == 1

    db_generator.close()

    assert len(created_sessions) == 1
    assert created_sessions[0].was_closed
    engine.dispose()


def test_mysql_url_uses_pymysql_and_encodes_special_password() -> None:
    password = "p@ss:/?#% word"
    settings = Settings(
        db_host="localhost",
        db_port=3306,
        db_name="classsathi",
        db_user="classsathi_app",
        db_password=password,
        database_url=None,
    )

    url = settings.get_database_url()

    assert url.drivername == "mysql+pymysql"
    assert url.password == password
    assert url.username == "classsathi_app"
    assert url.host == "localhost"
    assert url.port == 3306
    assert url.database == "classsathi"
    assert url.query["charset"] == "utf8mb4"
    assert password not in url.render_as_string(hide_password=True)


def test_explicit_sqlite_url_is_supported() -> None:
    settings = sqlite_settings("sqlite+pysqlite:///./test.db")

    assert settings.get_database_url().drivername == "sqlite+pysqlite"
    assert Path(settings.get_database_url().database).name == "test.db"
