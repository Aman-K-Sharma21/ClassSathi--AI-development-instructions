from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import Base, create_database_engine
from app.models import Lecture, Note, Subject, Transcript, User


@pytest.fixture
def model_engine() -> Generator[Engine, None, None]:
    engine = create_database_engine(
        Settings(database_url="sqlite+pysqlite:///:memory:")
    )
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def create_graph(engine: Engine) -> tuple[UUID, UUID, UUID, UUID]:
    with Session(engine) as session:
        user = User(
            email=" Student@Example.com ",
            password_hash="test-hash",
            display_name="Student",
        )
        subject = Subject(name="Biology")
        lecture = Lecture(title="Cell structure", audio_object_key="audio/one")
        transcript = Transcript(
            processing_version=1,
            text="Cells are the basic unit of life.",
            segments=[{"start_seconds": 0, "end_seconds": 2, "text": "Cells."}],
        )
        note = Note(
            processing_version=1,
            summary="Cells are basic units.",
            key_points=["Cells are basic units."],
            definitions=[],
            source_refs=[],
        )

        user.subjects.append(subject)
        subject.lectures.append(lecture)
        lecture.transcripts.append(transcript)
        lecture.notes.append(note)
        transcript.notes.append(note)

        session.add(user)
        session.commit()
        return user.id, subject.id, lecture.id, transcript.id


def assert_integrity_error(
    engine: Engine,
    record: User | Subject | Lecture | Transcript | Note,
) -> None:
    with Session(engine) as session:
        session.add(record)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_models_import_and_create_expected_tables(model_engine: Engine) -> None:
    assert set(Base.metadata.tables) == {
        "flashcards",
        "flashcard_reviews",
        "users",
        "subjects",
        "lectures",
        "transcripts",
        "notes",
        "user_sessions",
        "quizzes",
        "questions",
        "quiz_attempts",
        "quiz_answers",
        "topic_performance",
        "revision_plans",
        "revision_tasks",
        "transcription_usage",
        "transcription_usage_buckets",
        "tutor_conversations",
        "tutor_messages",
        "password_reset_tokens",
        "rate_limit_buckets",
        "ai_usage_reservations",
        "ai_usage_buckets",
    }


def test_relationships_and_utc_timestamps_round_trip(model_engine: Engine) -> None:
    user_id, subject_id, lecture_id, transcript_id = create_graph(model_engine)

    with Session(model_engine) as session:
        user = session.get(User, user_id)
        subject = session.get(Subject, subject_id)
        lecture = session.get(Lecture, lecture_id)
        transcript = session.get(Transcript, transcript_id)
        note = session.scalar(select(Note).where(Note.lecture_id == lecture_id))

        assert user is not None
        assert subject is not None
        assert lecture is not None
        assert transcript is not None
        assert note is not None
        assert user.email == "student@example.com"
        assert subject.user is user
        assert lecture.subject is subject
        assert transcript in lecture.transcripts
        assert note in lecture.notes
        assert note.transcript is transcript
        assert user.created_at.utcoffset() == timedelta(0)
        assert note.updated_at.utcoffset() == timedelta(0)


def test_foreign_keys_reject_missing_parents(model_engine: Engine) -> None:
    assert_integrity_error(
        model_engine,
        Subject(user_id=uuid4(), name="Orphan subject"),
    )
    assert_integrity_error(
        model_engine,
        Lecture(subject_id=uuid4(), title="Orphan lecture"),
    )
    assert_integrity_error(
        model_engine,
        Transcript(
            lecture_id=uuid4(),
            processing_version=1,
            text="Orphan transcript",
            segments=[],
        ),
    )
    assert_integrity_error(
        model_engine,
        Note(
            lecture_id=uuid4(),
            transcript_id=uuid4(),
            processing_version=1,
            summary="Orphan note",
            key_points=[],
            definitions=[],
            source_refs=[],
        ),
    )


def test_unique_constraints_reject_duplicate_records(model_engine: Engine) -> None:
    user_id, subject_id, lecture_id, transcript_id = create_graph(model_engine)

    assert_integrity_error(
        model_engine,
        User(
            email="student@example.com",
            password_hash="another-test-hash",
            display_name="Duplicate",
        ),
    )
    assert_integrity_error(
        model_engine,
        Subject(user_id=user_id, name="Biology"),
    )
    assert_integrity_error(
        model_engine,
        Lecture(
            subject_id=subject_id,
            title="Duplicate audio key",
            audio_object_key="audio/one",
        ),
    )
    assert_integrity_error(
        model_engine,
        Transcript(
            lecture_id=lecture_id,
            processing_version=1,
            text="Duplicate version",
            segments=[],
        ),
    )
    assert_integrity_error(
        model_engine,
        Note(
            lecture_id=lecture_id,
            transcript_id=transcript_id,
            processing_version=1,
            summary="Duplicate version",
            key_points=[],
            definitions=[],
            source_refs=[],
        ),
    )


def test_deleting_user_cascades_private_model_rows(model_engine: Engine) -> None:
    user_id, _, _, _ = create_graph(model_engine)

    with Session(model_engine) as session:
        user = session.get(User, user_id)
        assert user is not None
        session.delete(user)
        session.flush()

        for model in (Subject, Lecture, Transcript, Note):
            count = session.scalar(select(func.count()).select_from(model))
            assert count == 0


def test_deleting_transcript_cascades_notes_only(model_engine: Engine) -> None:
    _, _, lecture_id, transcript_id = create_graph(model_engine)

    with Session(model_engine) as session:
        transcript = session.get(Transcript, transcript_id)
        assert transcript is not None
        session.delete(transcript)
        session.flush()

        assert session.scalar(select(func.count()).select_from(Note)) == 0
        assert session.scalar(
            select(func.count()).select_from(Lecture).where(Lecture.id == lecture_id)
        ) == 1


def test_naive_timestamps_are_rejected(model_engine: Engine) -> None:
    with Session(model_engine) as session:
        session.add(
            User(
                email="naive@example.com",
                password_hash="test-hash",
                display_name="Student",
                created_at=datetime(2026, 1, 1),
            )
        )
        with pytest.raises(StatementError, match="timestamps must be timezone-aware"):
            session.flush()
