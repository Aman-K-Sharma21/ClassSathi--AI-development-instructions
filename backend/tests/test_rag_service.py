from collections.abc import Generator
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import Base, create_database_engine
from app.models import Lecture, Note, Subject, Transcript, User
from app.services.rag_service import (
    CHUNK_OVERLAP_CHARS,
    MAX_CONTEXT_CHARS,
    MAX_TOP_K,
    RetrievalLectureNotFound,
    RetrievalPassage,
    chunk_text,
    extract_note_passages,
    extract_transcript_passages,
    rank_passages,
    retrieve_lecture_context,
    tokenize_text,
)


FIXED_NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def rag_engine() -> Generator[Engine, None, None]:
    engine = create_database_engine(
        Settings(database_url="sqlite+pysqlite:///:memory:")
    )
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def _create_owner_lecture(
    engine: Engine,
    email: str,
    *,
    processing_version: int = 1,
) -> tuple[User, UUID]:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="RAG test user",
    )
    with Session(engine) as db:
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Retrieval lecture",
            processing_status="ready",
            processing_stage="notes_complete",
            processing_attempt=1,
            processing_version=processing_version,
        )
        db.add(lecture)
        db.commit()
        db.refresh(user)
        return user, lecture.id


def _create_transcript(
    engine: Engine,
    lecture_id: UUID,
    *,
    version: int = 1,
    text: str = "",
    segments: list[dict[str, object]] | None = None,
) -> UUID:
    with Session(engine) as db:
        transcript = Transcript(
            lecture_id=lecture_id,
            processing_version=version,
            text=text,
            language="en",
            segments=segments or [],
            provider="test-provider",
        )
        db.add(transcript)
        db.commit()
        return transcript.id


def _create_note(
    engine: Engine,
    *,
    lecture_id: UUID,
    transcript_id: UUID,
    version: int = 1,
    summary: str = "",
    key_points: list[object] | None = None,
    definitions: list[object] | None = None,
    source_refs: list[object] | None = None,
) -> UUID:
    with Session(engine) as db:
        note = Note(
            lecture_id=lecture_id,
            transcript_id=transcript_id,
            processing_version=version,
            summary=summary,
            key_points=key_points or [],
            definitions=definitions or [],
            source_refs=source_refs or [],
            created_at=FIXED_NOW,
            updated_at=FIXED_NOW,
        )
        db.add(note)
        db.commit()
        return note.id


def _passage(
    content: str,
    *,
    source_type: str = "transcript",
    chunk_index: int = 0,
) -> RetrievalPassage:
    return RetrievalPassage(
        content=content,
        source_type=source_type,
        source_refs=({"start_seconds": 0.0, "end_seconds": 1.0},),
        start_seconds=0.0,
        end_seconds=1.0,
        processing_version=1,
        chunk_index=chunk_index,
    )


def _overlap_length(previous: str, following: str) -> int:
    for size in range(min(len(previous), len(following)), 0, -1):
        if previous.endswith(following[:size]):
            return size
    return 0


def test_chunk_text_splits_with_overlap_and_merges_tiny_tail() -> None:
    text = " ".join(f"token{index}" for index in range(160))

    chunks = chunk_text(
        text,
        max_chars=200,
        overlap_chars=40,
        min_chunk_chars=20,
    )

    assert len(chunks) >= 3
    for chunk in chunks:
        assert chunk == chunk.strip()
        assert chunk
        assert len(chunk) <= 220
    for chunk in chunks[:-1]:
        assert len(chunk) <= 200
    assert len(chunks[-1]) >= 20
    for previous, following in zip(chunks, chunks[1:]):
        assert _overlap_length(previous, following) > 0
    joined = " ".join(chunks)
    for index in range(160):
        assert f"token{index}" in joined
    assert chunk_text("   \n  ") == []
    assert chunk_text("") == []


def test_transcript_extraction_preserves_segment_refs_and_timestamps() -> None:
    segments = [
        {
            "start_seconds": float(index * 5),
            "end_seconds": float(index * 5 + 4),
            "text": f"Topic{index} " + ("cell biology detail " * 7),
        }
        for index in range(8)
    ]
    transcript = Transcript(
        id=uuid4(),
        lecture_id=uuid4(),
        processing_version=3,
        text="Transcript text",
        segments=segments,
    )

    passages = extract_transcript_passages(transcript)

    assert len(passages) >= 2
    assert [passage.chunk_index for passage in passages] == list(
        range(len(passages))
    )
    covered_topics: set[str] = set()
    for passage in passages:
        assert passage.source_type == "transcript"
        assert passage.processing_version == 3
        assert passage.transcript_id == transcript.id
        assert passage.source_refs
        assert passage.segment_ids
        assert passage.start_seconds is not None
        assert passage.end_seconds is not None
        observed_starts: list[float] = []
        observed_ends: list[float] = []
        for ref in passage.source_refs:
            assert set(ref) == {
                "segment_id",
                "start_seconds",
                "end_seconds",
            }
            segment_index = ref["segment_id"]
            assert segment_index in range(8)
            source = segments[int(segment_index)]
            assert ref["start_seconds"] == source["start_seconds"]
            assert ref["end_seconds"] == source["end_seconds"]
            observed_starts.append(float(ref["start_seconds"]))
            observed_ends.append(float(ref["end_seconds"]))
            topic = f"Topic{segment_index}"
            if topic in passage.content:
                covered_topics.add(topic)
        assert passage.start_seconds == min(observed_starts)
        assert passage.end_seconds == max(observed_ends)
        assert list(passage.segment_ids) == [
            ref["segment_id"] for ref in passage.source_refs
        ]
    for index in range(8):
        assert f"Topic{index}" in covered_topics


def test_note_extraction_preserves_content_and_source_refs() -> None:
    note = Note(
        id=uuid4(),
        lecture_id=uuid4(),
        transcript_id=uuid4(),
        processing_version=2,
        summary="The cell membrane controls what enters the cell.",
        key_points=["Cells contain organelles.", "Mitochondria release energy."],
        definitions=[
            {"term": "Cell", "definition": "The basic unit of life."},
        ],
        source_refs=[
            {"start_seconds": 0.0, "end_seconds": 4.0},
            {"start_seconds": 10.0, "end_seconds": 12.5},
        ],
    )

    passages = extract_note_passages(note)

    assert len(passages) == 1
    passage = passages[0]
    assert passage.source_type == "note"
    assert passage.note_id == note.id
    assert passage.processing_version == 2
    assert passage.start_seconds == 0.0
    assert passage.end_seconds == 12.5
    assert passage.source_refs == (
        {"start_seconds": 0.0, "end_seconds": 4.0},
        {"start_seconds": 10.0, "end_seconds": 12.5},
    )
    assert "cell membrane controls" in passage.content
    assert "Cells contain organelles." in passage.content
    assert "Mitochondria release energy." in passage.content
    assert "Cell: The basic unit of life." in passage.content


def test_note_extraction_ignores_invalid_structure_without_fabricating() -> None:
    note = Note(
        id=uuid4(),
        lecture_id=uuid4(),
        transcript_id=uuid4(),
        processing_version=1,
        summary="   ",
        key_points=[123, "", "Valid point"],
        definitions=[
            {"term": "", "definition": "Missing term"},
            {"term": "Term", "definition": "Def"},
        ],
        source_refs=[
            {"start_seconds": 2.0, "end_seconds": 1.0},
            {"start_seconds": 1.0, "end_seconds": 2.0},
        ],
    )

    passages = extract_note_passages(note)

    assert len(passages) == 1
    assert passages[0].content == "Valid point\nTerm: Def"
    assert passages[0].source_refs == (
        {"start_seconds": 1.0, "end_seconds": 2.0},
    )

    empty_note = Note(
        id=uuid4(),
        lecture_id=uuid4(),
        transcript_id=uuid4(),
        processing_version=1,
        summary="",
        key_points=[],
        definitions=[],
        source_refs=[],
    )
    assert extract_note_passages(empty_note) == []


def test_retrieval_returns_relevant_passages_and_excludes_irrelevant(
    rag_engine: Engine,
) -> None:
    owner, lecture_id = _create_owner_lecture(
        rag_engine,
        "rag-relevant@example.edu",
    )
    _create_transcript(
        rag_engine,
        lecture_id,
        segments=[
            {
                "start_seconds": 0.0,
                "end_seconds": 4.0,
                "text": (
                    "The cell membrane controls what enters and leaves "
                    "the cell."
                ),
            },
            {
                "start_seconds": 4.0,
                "end_seconds": 40.0,
                "text": ("neutral filler content " * 100).strip(),
            },
            {
                "start_seconds": 40.0,
                "end_seconds": 48.0,
                "text": (
                    "Plants convert sunlight into energy by photosynthesis "
                    "inside chloroplasts."
                ),
            },
        ],
    )
    with Session(rag_engine) as db:
        result = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "cell membrane",
        )
        assert result.lecture_id == lecture_id
        assert result.processing_version == 1
        assert result.passages
        for passage in result.passages:
            assert "membrane" in passage.content.casefold()
            assert "photosynthesis" not in passage.content.casefold()

        irrelevant = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "quantum entanglement",
        )
        assert irrelevant.passages == ()

        blank = retrieve_lecture_context(db, owner.id, lecture_id, "   ")
        assert blank.passages == ()


def test_ranking_prefers_phrase_and_stronger_term_frequency() -> None:
    scattered = _passage("cell structure and membrane transport", chunk_index=0)
    phrase = _passage("the cell membrane controls transport", chunk_index=1)
    weak = _passage("membrane only", chunk_index=2)
    unrelated = _passage("photosynthesis in chloroplasts", chunk_index=3)

    ranked = rank_passages(
        [scattered, phrase, weak, unrelated],
        "cell membrane",
    )

    assert ranked[0] is phrase
    assert unrelated not in ranked
    assert len(ranked) == 3

    few = _passage("mitochondria produce energy", chunk_index=0)
    many = _passage(
        "mitochondria mitochondria mitochondria produce energy",
        chunk_index=1,
    )
    ranked_terms = rank_passages([few, many], "mitochondria")
    assert ranked_terms[0] is many


def test_top_k_and_context_budget_limits(rag_engine: Engine) -> None:
    passages = [
        _passage(
            f"cell membrane passage number {index} " + ("detail " * 8),
            chunk_index=index,
        )
        for index in range(15)
    ]

    assert len(rank_passages(passages, "cell membrane", top_k=3)) == 3
    capped = rank_passages(passages, "cell membrane", top_k=100)
    assert len(capped) == MAX_TOP_K
    budgeted = rank_passages(
        passages,
        "cell membrane",
        top_k=10,
        max_context_chars=120,
    )
    assert budgeted
    assert sum(len(passage.content) for passage in budgeted) <= 120

    owner, lecture_id = _create_owner_lecture(
        rag_engine,
        "rag-limits@example.edu",
    )
    _create_transcript(
        rag_engine,
        lecture_id,
        segments=[
            {
                "start_seconds": 0.0,
                "end_seconds": 2.0,
                "text": "Cell membrane structure one.",
            },
            {
                "start_seconds": 2.0,
                "end_seconds": 4.0,
                "text": "Cell membrane structure two.",
            },
        ],
    )
    with Session(rag_engine) as db:
        limited = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "cell membrane",
            top_k=1,
        )
        assert len(limited.passages) == 1
        bounded = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "cell membrane",
            top_k=500,
        )
        assert 1 <= len(bounded.passages) <= MAX_TOP_K
        small_budget = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "cell membrane",
            top_k=5,
            max_context_chars=10,
        )
        assert small_budget.passages == ()


def test_unicode_retrieval_supports_hindi_and_assamese(rag_engine: Engine) -> None:
    hindi_tokens = tokenize_text("कोशिका जीवन की मूल इकाई है।")
    assamese_tokens = tokenize_text("কোষ জীৱনৰ মূল একক।")
    assert "कोशिका" in hindi_tokens
    assert "জীৱনৰ" in assamese_tokens

    hindi_passage = _passage("कोशिका जीवन की मूल इकाई है।", chunk_index=0)
    assamese_passage = _passage("কোষ জীৱনৰ মূল একক।", chunk_index=1)
    assert rank_passages(
        [hindi_passage, assamese_passage],
        "कोशिका",
    ) == [hindi_passage]
    assert rank_passages(
        [hindi_passage, assamese_passage],
        "জীৱনৰ",
    ) == [assamese_passage]

    owner, lecture_id = _create_owner_lecture(
        rag_engine,
        "rag-unicode@example.edu",
    )
    hindi_text = ("कोशिका जीवन की मूल इकाई है। " * 30).strip()
    assamese_text = ("কোষ জীৱনৰ মূল একক। " * 30).strip()
    _create_transcript(
        rag_engine,
        lecture_id,
        segments=[
            {
                "start_seconds": 0.0,
                "end_seconds": 3.0,
                "text": " " + hindi_text + " " + "filler " * 200,
            },
            {
                "start_seconds": 30.0,
                "end_seconds": 33.0,
                "text": " " + assamese_text + " " + "filler " * 200,
            },
        ],
    )
    with Session(rag_engine) as db:
        hindi = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "कोशिका",
        )
        assert hindi.passages
        assert any("कोशिका" in passage.content for passage in hindi.passages)
        assert all("কোষ" not in passage.content for passage in hindi.passages)

        assamese = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "জীৱনৰ",
        )
        assert assamese.passages
        assert any("কোষ" in passage.content for passage in assamese.passages)
        assert all("कोशिका" not in passage.content for passage in assamese.passages)


def test_only_current_version_transcript_and_notes_are_retrieved(
    rag_engine: Engine,
) -> None:
    owner, lecture_id = _create_owner_lecture(
        rag_engine,
        "rag-versioned@example.edu",
        processing_version=2,
    )
    transcript_one = _create_transcript(
        rag_engine,
        lecture_id,
        version=1,
        text="stale version transcript",
        segments=[
            {
                "start_seconds": 0.0,
                "end_seconds": 2.0,
                "text": "staleversionterm in old transcript",
            }
        ],
    )
    transcript_two = _create_transcript(
        rag_engine,
        lecture_id,
        version=2,
        text="current version transcript",
        segments=[
            {
                "start_seconds": 0.0,
                "end_seconds": 2.0,
                "text": "currentversionterm in current transcript",
            }
        ],
    )
    _create_note(
        rag_engine,
        lecture_id=lecture_id,
        transcript_id=transcript_one,
        version=1,
        summary="stalenotetopic appears in stale notes",
        source_refs=[{"start_seconds": 0.0, "end_seconds": 2.0}],
    )
    current_note_id = _create_note(
        rag_engine,
        lecture_id=lecture_id,
        transcript_id=transcript_two,
        version=2,
        summary="currentnotetopic appears in current notes",
        source_refs=[{"start_seconds": 0.0, "end_seconds": 2.0}],
    )
    with Session(rag_engine) as db:
        stale_transcript = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "staleversionterm",
        )
        assert stale_transcript.passages == ()
        stale_note = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "stalenotetopic",
        )
        assert stale_note.passages == ()
        current_transcript = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "currentversionterm",
        )
        assert len(current_transcript.passages) == 1
        assert current_transcript.passages[0].processing_version == 2
        assert current_transcript.passages[0].source_type == "transcript"
        current_note = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "currentnotetopic",
        )
        assert len(current_note.passages) == 1
        assert current_note.passages[0].source_type == "note"
        assert current_note.passages[0].note_id == current_note_id
        assert current_note.passages[0].processing_version == 2


def test_retrieval_enforces_owner_and_lecture_boundaries(
    rag_engine: Engine,
) -> None:
    owner, owner_lecture_id = _create_owner_lecture(
        rag_engine,
        "rag-owner@example.edu",
    )
    other, other_lecture_id = _create_owner_lecture(
        rag_engine,
        "rag-other@example.edu",
    )
    _create_transcript(
        rag_engine,
        owner_lecture_id,
        segments=[
            {
                "start_seconds": 0.0,
                "end_seconds": 2.0,
                "text": "secretterm belongs to the first owner lecture",
            }
        ],
    )
    _create_transcript(
        rag_engine,
        other_lecture_id,
        segments=[
            {
                "start_seconds": 0.0,
                "end_seconds": 2.0,
                "text": "otherlectureterm belongs to a different lecture",
            }
        ],
    )
    with Session(rag_engine) as db:
        with pytest.raises(RetrievalLectureNotFound):
            retrieve_lecture_context(
                db,
                other.id,
                owner_lecture_id,
                "secretterm",
            )
        with pytest.raises(RetrievalLectureNotFound):
            retrieve_lecture_context(
                db,
                owner.id,
                uuid4(),
                "secretterm",
            )
        cross_lecture = retrieve_lecture_context(
            db,
            other.id,
            other_lecture_id,
            "secretterm",
        )
        assert cross_lecture.passages == ()
        own_result = retrieve_lecture_context(
            db,
            owner.id,
            owner_lecture_id,
            "secretterm",
        )
        assert len(own_result.passages) == 1
        assert "secretterm" in own_result.passages[0].content
        assert "otherlectureterm" not in own_result.passages[0].content


def test_empty_transcript_and_notes_return_empty_result(
    rag_engine: Engine,
) -> None:
    owner, lecture_id = _create_owner_lecture(
        rag_engine,
        "rag-empty@example.edu",
    )
    with Session(rag_engine) as db:
        no_content = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "cell membrane",
        )
        assert no_content.lecture_id == lecture_id
        assert no_content.processing_version == 1
        assert no_content.passages == ()

    transcript_id = _create_transcript(
        rag_engine,
        lecture_id,
        segments=[],
    )
    _create_note(
        rag_engine,
        lecture_id=lecture_id,
        transcript_id=transcript_id,
        summary="",
        key_points=[],
        definitions=[],
        source_refs=[],
    )
    with Session(rag_engine) as db:
        empty_content = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "cell membrane",
        )
        assert empty_content.passages == ()


def test_equal_scores_keep_deterministic_original_order(
    rag_engine: Engine,
) -> None:
    first = _passage("identical matching content", chunk_index=0)
    second = _passage("identical matching content", chunk_index=1)
    unrelated = _passage("something else entirely", chunk_index=2)

    first_run = rank_passages([first, second, unrelated], "matching")
    second_run = rank_passages([first, second, unrelated], "matching")

    assert first_run == second_run
    assert first_run == [first, second]
    assert CHUNK_OVERLAP_CHARS > 0
    assert MAX_CONTEXT_CHARS > 0

    owner, lecture_id = _create_owner_lecture(
        rag_engine,
        "rag-deterministic@example.edu",
    )
    _create_transcript(
        rag_engine,
        lecture_id,
        segments=[
            {
                "start_seconds": 0.0,
                "end_seconds": 2.0,
                "text": ("deterministic matching content " * 40).strip(),
            },
            {
                "start_seconds": 2.0,
                "end_seconds": 4.0,
                "text": ("deterministic matching content " * 40).strip(),
            },
        ],
    )
    with Session(rag_engine) as db:
        result_one = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "deterministic",
        )
        result_two = retrieve_lecture_context(
            db,
            owner.id,
            lecture_id,
            "deterministic",
        )
        assert result_one == result_two
        assert len(result_one.passages) >= 2
        assert len(
            db.scalars(select(Note).where(Note.lecture_id == lecture_id)).all()
        ) == 0
