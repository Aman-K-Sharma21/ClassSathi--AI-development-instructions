from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from threading import Barrier, Event, Thread
from types import SimpleNamespace
from uuid import UUID, uuid4

from pydantic import ValidationError
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import Base
from app.models import Lecture, Subject, User
from app.services.file_service import (
    AudioCleanupResult,
    AudioStorageError,
    LocalAudioStorage,
    get_audio_storage,
)
from app.services.storage_cleanup import cleanup_orphaned_audio_files
from app.workers import lecture_processor

TEST_JWT_SECRET = "auth-test-secret-that-is-long-enough-and-not-a-placeholder"


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "cors_allow_origins": ["http://localhost:5173"],
        "audio_upload_dir": tmp_path / "private-audio",
        "jwt_secret_key": TEST_JWT_SECRET,
        "jwt_issuer": "classsathi-test",
        "jwt_audience": "classsathi-test-api",
        "worker_poll_interval_seconds": 10,
    }
    values.update(overrides)
    return Settings(**values)


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def monotonic(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class ScriptedStopEvent:
    def __init__(self, clock: FakeClock, waits: int | None) -> None:
        self.clock = clock
        self.remaining = waits
        self._set = False
        self.wait_calls = 0

    def is_set(self) -> bool:
        return self._set

    def set(self) -> None:
        self._set = True

    def wait(self, seconds: float) -> bool:
        self.wait_calls += 1
        self.clock.advance(seconds)
        if self.remaining is not None:
            self.remaining -= 1
            if self.remaining <= 0:
                self._set = True
        return self._set


class TrackingSession:
    def __init__(self, sink: list["TrackingSession"]) -> None:
        self.closed = False
        self.sink = sink
        sink.append(self)

    def __enter__(self) -> "TrackingSession":
        return self

    def __exit__(self, *exc: object) -> bool:
        self.closed = True
        return False

    def scalar(self, *args: object, **kwargs: object) -> object:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


class TrackingSessionFactory:
    def __init__(self) -> None:
        self.created: list[TrackingSession] = []
        self.calls = 0

    def __call__(self) -> TrackingSession:
        self.calls += 1
        return TrackingSession(self.created)


def install_clock(
    monkeypatch: pytest.MonkeyPatch,
    clock: FakeClock,
) -> None:
    monkeypatch.setattr(
        lecture_processor, "time", SimpleNamespace(monotonic=clock.monotonic)
    )


def write_old_orphan(
    settings: Settings,
    *,
    owner_id: UUID | None = None,
    lecture_id: UUID | None = None,
    name: str | None = None,
) -> Path:
    owner = owner_id or uuid4()
    lecture = lecture_id or uuid4()
    directory = (
        settings.audio_upload_dir / "users" / owner.hex / "lectures" / lecture.hex
    )
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (name or f"{uuid4().hex}.wav")
    path.write_bytes(b"old-orphan")
    old = (datetime.now(timezone.utc) - timedelta(days=2)).timestamp()
    os.utime(path, (old, old))
    return path


def _referenced_session(lecture_id: UUID, object_key: str) -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    user = User(email="worker-cleanup@example.edu", password_hash="x", display_name="W")
    session.add(user)
    session.flush()
    subject = Subject(user_id=user.id, name="Worker cleanup")
    session.add(subject)
    session.flush()
    session.add(
        Lecture(
            id=lecture_id,
            subject_id=subject.id,
            title="Referenced lecture",
            audio_object_key=object_key,
            processing_status="failed",
        )
    )
    session.commit()
    return session


# ----------------------------------------------------------------------
# Configuration


def test_storage_cleanup_interval_configuration(tmp_path: Path) -> None:
    default_settings = Settings(_env_file=None)
    assert default_settings.storage_cleanup_interval_seconds == 3600
    assert default_settings.storage_orphan_grace_seconds == 86400
    assert default_settings.storage_cleanup_batch_size == 200
    assert default_settings.storage_cleanup_max_batches == 10

    custom = make_settings(tmp_path, storage_cleanup_interval_seconds=900)
    assert custom.storage_cleanup_interval_seconds == 900

    for invalid in (0, -1, 86401):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, storage_cleanup_interval_seconds=invalid)


# ----------------------------------------------------------------------
# Periodic triggering in the worker loop


def test_worker_runs_cleanup_at_interval_not_on_every_poll(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(
        tmp_path,
        storage_cleanup_interval_seconds=60,
        worker_poll_interval_seconds=10,
    )
    storage = get_audio_storage(settings)
    old_orphans = [write_old_orphan(settings) for _ in range(3)]
    clock = FakeClock(1000.0)
    stop_event = ScriptedStopEvent(clock, waits=8)
    install_clock(monkeypatch, clock)
    monkeypatch.setattr(lecture_processor, "claim_queued_lecture", lambda db, s: None)

    attempts: list[float] = []
    real_cleanup = lecture_processor.cleanup_orphaned_audio_files

    def record_cleanup(db: Session, active_settings: Settings, **kwargs: object):
        attempts.append(clock.monotonic())
        return real_cleanup(db, active_settings, **kwargs)

    monkeypatch.setattr(
        lecture_processor, "cleanup_orphaned_audio_files", record_cleanup
    )
    lecture_processor.run_worker(
        settings,
        stop_event=stop_event,
        session_factory=TrackingSessionFactory(),
        storage=storage,
        verify_dependencies=False,
    )

    assert attempts == [1000.0, 1060.0]
    assert stop_event.wait_calls == 8
    assert not any(path.exists() for path in old_orphans)


def test_worker_does_not_run_cleanup_every_poll_cycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(
        tmp_path,
        storage_cleanup_interval_seconds=3600,
        worker_poll_interval_seconds=10,
    )
    clock = FakeClock(1000.0)
    stop_event = ScriptedStopEvent(clock, waits=5)
    install_clock(monkeypatch, clock)
    monkeypatch.setattr(lecture_processor, "claim_queued_lecture", lambda db, s: None)

    calls: list[float] = []

    def record_cleanup(db: Session, active_settings: Settings, **kwargs: object):
        calls.append(clock.monotonic())
        return AudioCleanupResult()

    monkeypatch.setattr(
        lecture_processor, "cleanup_orphaned_audio_files", record_cleanup
    )
    lecture_processor.run_worker(
        settings,
        stop_event=stop_event,
        session_factory=TrackingSessionFactory(),
        storage=get_audio_storage(settings),
        verify_dependencies=False,
    )

    assert calls == [1000.0]
    assert stop_event.wait_calls == 5


def test_new_worker_recovers_maintenance_after_previous_worker_exits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(
        tmp_path,
        storage_cleanup_interval_seconds=3600,
        worker_poll_interval_seconds=10,
    )
    storage = get_audio_storage(settings)
    monkeypatch.setattr(lecture_processor, "claim_queued_lecture", lambda db, s: None)

    first_orphan = write_old_orphan(settings)
    first_clock = FakeClock(1000.0)
    install_clock(monkeypatch, first_clock)
    first_event = ScriptedStopEvent(first_clock, waits=1)
    lecture_processor.run_worker(
        settings,
        stop_event=first_event,
        session_factory=TrackingSessionFactory(),
        storage=storage,
        verify_dependencies=False,
    )
    assert not first_orphan.exists()

    second_orphan = write_old_orphan(settings)
    second_clock = FakeClock(5000.0)
    install_clock(monkeypatch, second_clock)
    second_event = ScriptedStopEvent(second_clock, waits=1)
    lecture_processor.run_worker(
        settings,
        stop_event=second_event,
        session_factory=TrackingSessionFactory(),
        storage=storage,
        verify_dependencies=False,
    )
    assert not second_orphan.exists()

    third_orphan = write_old_orphan(settings)
    third_clock = FakeClock(9000.0)
    install_clock(monkeypatch, third_clock)
    third_event = ScriptedStopEvent(third_clock, waits=1)
    lecture_processor.run_worker(
        settings,
        stop_event=third_event,
        session_factory=TrackingSessionFactory(),
        storage=storage,
        verify_dependencies=False,
    )
    assert not third_orphan.exists()


# ----------------------------------------------------------------------
# Session closure, failures and shutdown


def test_maintenance_sessions_are_always_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(
        tmp_path,
        storage_cleanup_interval_seconds=60,
        worker_poll_interval_seconds=10,
    )
    clock = FakeClock(1000.0)
    stop_event = ScriptedStopEvent(clock, waits=8)
    install_clock(monkeypatch, clock)
    monkeypatch.setattr(lecture_processor, "claim_queued_lecture", lambda db, s: None)
    factory = TrackingSessionFactory()
    outcomes: list[object] = [AudioStorageError(), AudioCleanupResult()]

    def flaky_cleanup(db: Session, active_settings: Settings, **kwargs: object):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(
        lecture_processor, "cleanup_orphaned_audio_files", flaky_cleanup
    )
    lecture_processor.run_worker(
        settings,
        stop_event=stop_event,
        session_factory=factory,
        storage=get_audio_storage(settings),
        verify_dependencies=False,
    )

    assert len(outcomes) == 0
    assert factory.calls >= 2
    assert all(session.closed for session in factory.created)


def test_cleanup_failure_logs_safely_and_lecture_processing_continues(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = make_settings(
        tmp_path,
        storage_cleanup_interval_seconds=3600,
        worker_poll_interval_seconds=10,
    )
    clock = FakeClock(1000.0)
    stop_event = ScriptedStopEvent(clock, waits=None)
    install_clock(monkeypatch, clock)
    lecture_id = uuid4()

    def failing_cleanup(db: Session, active_settings: Settings, **kwargs: object):
        raise AudioStorageError(f"cannot use {tmp_path}")

    claims = iter([lecture_id])
    monkeypatch.setattr(
        lecture_processor,
        "claim_queued_lecture",
        lambda db, s: next(claims, None),
    )
    processed: list[UUID] = []

    def process_lecture(
        db: Session, claimed_id: UUID, active_settings: Settings, *args: object, **kwargs: object
    ) -> None:
        processed.append(claimed_id)
        stop_event.set()

    monkeypatch.setattr(lecture_processor, "process_claimed_lecture", process_lecture)
    monkeypatch.setattr(
        lecture_processor, "cleanup_orphaned_audio_files", failing_cleanup
    )
    factory = TrackingSessionFactory()
    with caplog.at_level("WARNING", logger="app.workers.lecture_processor"):
        lecture_processor.run_worker(
            settings,
            stop_event=stop_event,
            session_factory=factory,
            storage=get_audio_storage(settings),
            verify_dependencies=False,
        )

    assert processed == [lecture_id]
    assert all(session.closed for session in factory.created)
    assert "audio storage maintenance failed; retrying later" in caplog.text
    records = [
        record
        for record in caplog.records
        if "audio storage maintenance failed" in record.getMessage()
    ]
    assert len(records) == 1
    assert records[0].error_type == "AudioStorageError"
    assert records[0].exc_info is None
    assert str(tmp_path) not in caplog.text
    assert str(lecture_id) not in caplog.text
    assert "cannot use" not in caplog.text


def test_failed_maintenance_is_retried_on_later_interval(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(
        tmp_path,
        storage_cleanup_interval_seconds=30,
        worker_poll_interval_seconds=10,
    )
    clock = FakeClock(1000.0)
    stop_event = ScriptedStopEvent(clock, waits=6)
    install_clock(monkeypatch, clock)
    monkeypatch.setattr(lecture_processor, "claim_queued_lecture", lambda db, s: None)

    attempts: list[float] = []

    def cleanup_attempt(db: Session, active_settings: Settings, **kwargs: object):
        attempts.append(clock.monotonic())
        if len(attempts) == 1:
            raise AudioStorageError("first attempt fails")
        return AudioCleanupResult(deleted_files=1)

    monkeypatch.setattr(
        lecture_processor, "cleanup_orphaned_audio_files", cleanup_attempt
    )
    factory = TrackingSessionFactory()
    lecture_processor.run_worker(
        settings,
        stop_event=stop_event,
        session_factory=factory,
        storage=get_audio_storage(settings),
        verify_dependencies=False,
    )

    assert attempts == [1000.0, 1030.0]
    assert all(session.closed for session in factory.created)


def test_graceful_shutdown_during_maintenance_stops_before_claiming(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(tmp_path)
    clock = FakeClock(1000.0)
    stop_event = ScriptedStopEvent(clock, waits=None)
    install_clock(monkeypatch, clock)

    def cleanup_then_shutdown(db: Session, active_settings: Settings, **kwargs: object):
        stop_event.set()
        return AudioCleanupResult()

    claims: list[object] = []
    processes: list[object] = []
    monkeypatch.setattr(
        lecture_processor,
        "cleanup_orphaned_audio_files",
        cleanup_then_shutdown,
    )
    monkeypatch.setattr(
        lecture_processor,
        "claim_queued_lecture",
        lambda db, s: claims.append(object()),
    )
    monkeypatch.setattr(
        lecture_processor,
        "process_claimed_lecture",
        lambda *args, **kwargs: processes.append(object()),
    )
    factory = TrackingSessionFactory()
    lecture_processor.run_worker(
        settings,
        stop_event=stop_event,
        session_factory=factory,
        storage=get_audio_storage(settings),
        verify_dependencies=False,
    )

    assert claims == []
    assert processes == []
    assert stop_event.wait_calls == 0
    assert len(factory.created) == 1
    assert factory.created[0].closed


# ----------------------------------------------------------------------
# Overlapping maintenance from multiple worker processes


def test_overlapping_cleanup_from_multiple_workers_is_safe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(tmp_path, storage_cleanup_interval_seconds=3600)
    storage = LocalAudioStorage(settings)
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=2)

    referenced_owner, referenced_lecture = uuid4(), uuid4()
    referenced_path = (
        settings.audio_upload_dir
        / "users"
        / referenced_owner.hex
        / "lectures"
        / referenced_lecture.hex
        / f"{uuid4().hex}.wav"
    )
    referenced_path.parent.mkdir(parents=True, exist_ok=True)
    referenced_path.write_bytes(b"referenced-audio")
    root = settings.audio_upload_dir.resolve()
    referenced_key = referenced_path.resolve().relative_to(root).as_posix()
    old_timestamp = old.timestamp()
    os.utime(referenced_path, (old_timestamp, old_timestamp))

    unreferenced: list[Path] = []
    manifest_ids: list[str] = []
    for _ in range(8):
        owner_id, lecture_id = uuid4(), uuid4()
        path = write_old_orphan(settings, owner_id=owner_id, lecture_id=lecture_id)
        unreferenced.append(path)
        key = path.resolve().relative_to(root).as_posix()
        manifest_ids.append(
            storage.record_deletion_intent(
                key,
                owner_id=owner_id,
                lecture_id=lecture_id,
                reason="lecture_deleted",
            )
        )
    manifest_directory = settings.audio_upload_dir / ".orphaned-audio"
    for manifest_name in manifest_ids:
        manifest_path = manifest_directory / manifest_name
        os.utime(manifest_path, (old_timestamp, old_timestamp))
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        payload["recorded_at"] = old.isoformat()
        manifest_path.write_text(json.dumps(payload), encoding="utf-8")

    barrier = Barrier(2)
    errors: list[BaseException] = []

    def run_cleanup() -> None:
        try:
            with _referenced_session(referenced_lecture, referenced_key) as db:
                barrier.wait(timeout=5)
                cleanup_orphaned_audio_files(db, settings, storage=storage, now=now)
        except BaseException as error:  # pragma: no cover - asserted below
            errors.append(error)

    threads = [Thread(target=run_cleanup) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not any(thread.is_alive() for thread in threads)

    assert errors == []
    assert referenced_path.read_bytes() == b"referenced-audio"
    assert not any(path.exists() for path in unreferenced)
    assert not list(manifest_directory.glob("*.json"))
    assert not list(manifest_directory.glob("*.tmp"))
