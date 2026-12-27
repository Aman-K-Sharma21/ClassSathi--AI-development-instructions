from __future__ import annotations

import math
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import Lecture, Note, Subject, Transcript

SourceType = Literal["transcript", "note"]

CHUNK_MAX_CHARS = 800
CHUNK_OVERLAP_CHARS = 120
MIN_CHUNK_CHARS = 80
DEFAULT_TOP_K = 5
MAX_TOP_K = 10
MAX_CONTEXT_CHARS = 4000
BM25_K1 = 1.5
BM25_B = 0.75
PHRASE_BOOST = 0.5
_TOKEN_CATEGORY_PREFIXES = frozenset({"L", "M", "N"})


class RetrievalLectureNotFound(Exception):
    pass


class RetrievalPersistenceError(Exception):
    pass


@dataclass(frozen=True)
class RetrievalPassage:
    content: str
    source_type: SourceType
    source_refs: tuple[dict[str, object], ...]
    start_seconds: float | None
    end_seconds: float | None
    processing_version: int
    chunk_index: int
    segment_ids: tuple[object, ...] = ()
    note_id: UUID | None = None
    transcript_id: UUID | None = None


@dataclass(frozen=True)
class RetrievalResult:
    lecture_id: UUID
    processing_version: int
    passages: tuple[RetrievalPassage, ...]


def tokenize_text(text: object) -> list[str]:
    if not isinstance(text, str):
        return []
    normalized = unicodedata.normalize("NFC", text).casefold()
    tokens: list[str] = []
    current: list[str] = []
    for character in normalized:
        if unicodedata.category(character)[0] in _TOKEN_CATEGORY_PREFIXES:
            current.append(character)
        elif current:
            tokens.append("".join(current))
            current = []
    if current:
        tokens.append("".join(current))
    return tokens


def _valid_time_range(
    start: object,
    end: object,
) -> tuple[float, float] | None:
    if (
        isinstance(start, bool)
        or isinstance(end, bool)
        or not isinstance(start, (int, float))
        or not isinstance(end, (int, float))
    ):
        return None
    start_seconds = float(start)
    end_seconds = float(end)
    if (
        not math.isfinite(start_seconds)
        or not math.isfinite(end_seconds)
        or start_seconds < 0
        or end_seconds <= start_seconds
    ):
        return None
    return start_seconds, end_seconds


def _chunk_spans(
    text: str,
    *,
    max_chars: int,
    overlap_chars: int,
    min_chunk_chars: int,
) -> list[tuple[str, int, int]]:
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    overlap = max(0, min(overlap_chars, max_chars - 1))
    stripped = text.strip()
    if not stripped:
        return []
    base = len(text) - len(text.lstrip())
    length = len(stripped)
    spans: list[tuple[int, int]] = []
    start = 0
    while start < length:
        while start < length and stripped[start].isspace():
            start += 1
        if start >= length:
            break
        limit = min(start + max_chars, length)
        if limit < length:
            floor = start + max(1, max_chars // 2)
            probe = limit
            while probe > floor and not stripped[probe - 1].isspace():
                probe -= 1
            end = probe if probe > floor else limit
        else:
            end = length
        chunk_end = end
        while chunk_end > start and stripped[chunk_end - 1].isspace():
            chunk_end -= 1
        if chunk_end <= start:
            chunk_end = min(start + max_chars, length)
        if chunk_end <= start:
            break
        spans.append((start, chunk_end))
        if chunk_end >= length:
            break
        if overlap > 0:
            anchor = max(chunk_end - overlap, start + 1)
            while (
                anchor > start + 1
                and not stripped[anchor - 1].isspace()
                and not stripped[anchor].isspace()
            ):
                anchor -= 1
            if anchor <= start:
                anchor = chunk_end
        else:
            anchor = chunk_end
        if anchor <= start:
            anchor = chunk_end
        start = anchor
    if len(spans) >= 2:
        last_start, last_end = spans[-1]
        if len(stripped[last_start:last_end]) < min_chunk_chars:
            previous_start, _previous_end = spans[-2]
            spans[-2] = (previous_start, last_end)
            spans.pop()
    return [
        (stripped[span_start:span_end], base + span_start, base + span_end)
        for span_start, span_end in spans
        if stripped[span_start:span_end]
    ]


def chunk_text(
    text: str,
    *,
    max_chars: int = CHUNK_MAX_CHARS,
    overlap_chars: int = CHUNK_OVERLAP_CHARS,
    min_chunk_chars: int = MIN_CHUNK_CHARS,
) -> list[str]:
    return [
        content
        for content, _start, _end in _chunk_spans(
            text,
            max_chars=max_chars,
            overlap_chars=overlap_chars,
            min_chunk_chars=min_chunk_chars,
        )
    ]


def _segment_identifier(segment: dict[str, object], index: int) -> object:
    for key in ("segment_id", "id"):
        value = segment.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return index


def extract_transcript_passages(transcript: Transcript) -> list[RetrievalPassage]:
    segments = transcript.segments
    if not isinstance(segments, list):
        return []
    pieces: list[str] = []
    segment_spans: list[tuple[int, UUID | None, int, int, float, float]] = []
    cursor = 0
    for index, segment in enumerate(segments):
        if not isinstance(segment, dict):
            continue
        time_range = _valid_time_range(
            segment.get("start_seconds"),
            segment.get("end_seconds"),
        )
        text = segment.get("text")
        if time_range is None or not isinstance(text, str):
            continue
        cleaned = text.strip()
        if not cleaned or "\x00" in cleaned:
            continue
        if pieces:
            cursor += 1
        start_char = cursor
        cursor += len(cleaned)
        end_char = cursor
        identifier = _segment_identifier(segment, index)
        segment_spans.append(
            (index, identifier, start_char, end_char, time_range[0], time_range[1])
        )
        pieces.append(cleaned)
    if not pieces:
        return []
    combined = " ".join(pieces)
    passages: list[RetrievalPassage] = []
    for chunk_index, (content, char_start, char_end) in enumerate(
        _chunk_spans(
            combined,
            max_chars=CHUNK_MAX_CHARS,
            overlap_chars=CHUNK_OVERLAP_CHARS,
            min_chunk_chars=MIN_CHUNK_CHARS,
        )
    ):
        refs: list[dict[str, object]] = []
        segment_ids: list[object] = []
        start_seconds: float | None = None
        end_seconds: float | None = None
        for (
            _index,
            identifier,
            seg_start,
            seg_end,
            seg_start_seconds,
            seg_end_seconds,
        ) in segment_spans:
            if seg_start >= char_end or seg_end <= char_start:
                continue
            segment_ids.append(identifier)
            refs.append(
                {
                    "segment_id": identifier,
                    "start_seconds": seg_start_seconds,
                    "end_seconds": seg_end_seconds,
                }
            )
            if start_seconds is None or seg_start_seconds < start_seconds:
                start_seconds = seg_start_seconds
            if end_seconds is None or seg_end_seconds > end_seconds:
                end_seconds = seg_end_seconds
        if not refs:
            continue
        passages.append(
            RetrievalPassage(
                content=content,
                source_type="transcript",
                source_refs=tuple(refs),
                start_seconds=start_seconds,
                end_seconds=end_seconds,
                processing_version=transcript.processing_version,
                chunk_index=chunk_index,
                segment_ids=tuple(segment_ids),
                transcript_id=transcript.id,
            )
        )
    return passages


def _note_text(note: Note) -> str:
    parts: list[str] = []
    summary = note.summary
    if isinstance(summary, str):
        cleaned = summary.strip()
        if cleaned and "\x00" not in cleaned:
            parts.append(cleaned)
    key_points = note.key_points
    if isinstance(key_points, list):
        for point in key_points:
            if not isinstance(point, str):
                continue
            cleaned = point.strip()
            if cleaned and "\x00" not in cleaned:
                parts.append(cleaned)
    definitions = note.definitions
    if isinstance(definitions, list):
        for definition in definitions:
            if not isinstance(definition, dict):
                continue
            term = definition.get("term")
            meaning = definition.get("definition")
            if not isinstance(term, str) or not isinstance(meaning, str):
                continue
            cleaned_term = term.strip()
            cleaned_meaning = meaning.strip()
            if (
                not cleaned_term
                or not cleaned_meaning
                or "\x00" in cleaned_term
                or "\x00" in cleaned_meaning
            ):
                continue
            parts.append(f"{cleaned_term}: {cleaned_meaning}")
    return "\n".join(parts)


def _note_source_refs(note: Note) -> tuple[dict[str, object], ...]:
    refs: list[dict[str, object]] = []
    raw_refs = note.source_refs
    if isinstance(raw_refs, list):
        for ref in raw_refs:
            if not isinstance(ref, dict):
                continue
            time_range = _valid_time_range(
                ref.get("start_seconds"),
                ref.get("end_seconds"),
            )
            if time_range is None:
                continue
            refs.append(
                {
                    "start_seconds": time_range[0],
                    "end_seconds": time_range[1],
                }
            )
    return tuple(refs)


def extract_note_passages(note: Note) -> list[RetrievalPassage]:
    text = _note_text(note)
    if not text:
        return []
    refs = _note_source_refs(note)
    start_seconds = (
        min(float(ref["start_seconds"]) for ref in refs) if refs else None
    )
    end_seconds = (
        max(float(ref["end_seconds"]) for ref in refs) if refs else None
    )
    passages: list[RetrievalPassage] = []
    for chunk_index, content in enumerate(
        chunk_text(
            text,
            max_chars=CHUNK_MAX_CHARS,
            overlap_chars=CHUNK_OVERLAP_CHARS,
            min_chunk_chars=MIN_CHUNK_CHARS,
        )
    ):
        passages.append(
            RetrievalPassage(
                content=content,
                source_type="note",
                source_refs=refs,
                start_seconds=start_seconds,
                end_seconds=end_seconds,
                processing_version=note.processing_version,
                chunk_index=chunk_index,
                note_id=note.id,
                transcript_id=note.transcript_id,
            )
        )
    return passages


def _contains_sequence(haystack: list[str], needle: list[str]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    first = needle[0]
    for index in range(len(haystack) - len(needle) + 1):
        if haystack[index] == first and (
            haystack[index : index + len(needle)] == needle
        ):
            return True
    return False


def rank_passages(
    passages: list[RetrievalPassage] | tuple[RetrievalPassage, ...],
    question: str,
    *,
    top_k: int | None = DEFAULT_TOP_K,
    max_context_chars: int | None = MAX_CONTEXT_CHARS,
) -> list[RetrievalPassage]:
    query_tokens = tokenize_text(question)
    if not query_tokens or not passages:
        return []
    if top_k is None:
        limit = DEFAULT_TOP_K
    else:
        limit = max(1, min(int(top_k), MAX_TOP_K))
    if max_context_chars is None:
        budget = MAX_CONTEXT_CHARS
    else:
        budget = max(0, min(int(max_context_chars), MAX_CONTEXT_CHARS))
    documents: list[tuple[int, RetrievalPassage, list[str]]] = []
    for index, passage in enumerate(passages):
        tokens = tokenize_text(passage.content)
        if tokens:
            documents.append((index, passage, tokens))
    if not documents:
        return []
    document_count = len(documents)
    document_frequencies: Counter[str] = Counter()
    total_length = 0
    for _index, _passage, tokens in documents:
        document_frequencies.update(set(tokens))
        total_length += len(tokens)
    average_length = total_length / document_count
    query_terms = list(dict.fromkeys(query_tokens))
    idf: dict[str, float] = {}
    for term in query_terms:
        frequency = document_frequencies.get(term, 0)
        if frequency:
            idf[term] = math.log(
                1 + (document_count - frequency + 0.5) / (frequency + 0.5)
            )
    if not idf:
        return []
    phrase_bonus = 0.0
    if len(query_tokens) >= 2:
        phrase_bonus = PHRASE_BOOST * sum(
            idf[term] for term in query_terms if term in idf
        )
    scored: list[tuple[float, int]] = []
    for index, _passage, tokens in documents:
        term_counts = Counter(tokens)
        document_length = len(tokens)
        score = 0.0
        for term in query_terms:
            if term not in idf:
                continue
            term_frequency = term_counts.get(term, 0)
            if term_frequency <= 0:
                continue
            denominator = term_frequency + BM25_K1 * (
                1 - BM25_B + BM25_B * document_length / average_length
            )
            score += (
                idf[term]
                * (term_frequency * (BM25_K1 + 1))
                / denominator
            )
        if score <= 0:
            continue
        if phrase_bonus and _contains_sequence(tokens, query_tokens):
            score += phrase_bonus
        scored.append((score, index))
    scored.sort(key=lambda item: (-item[0], item[1]))
    selected: list[RetrievalPassage] = []
    total_chars = 0
    for _score, index in scored:
        if len(selected) >= limit:
            break
        passage = passages[index]
        content_length = len(passage.content)
        if total_chars + content_length > budget:
            continue
        selected.append(passage)
        total_chars += content_length
    return selected


def retrieve_lecture_context(
    db: Session,
    user_id: UUID,
    lecture_id: UUID,
    question: str,
    *,
    top_k: int | None = DEFAULT_TOP_K,
    max_context_chars: int | None = MAX_CONTEXT_CHARS,
) -> RetrievalResult:
    try:
        lecture = db.scalar(
            select(Lecture)
            .join(Subject, Lecture.subject_id == Subject.id)
            .where(
                Lecture.id == lecture_id,
                Subject.user_id == user_id,
            )
        )
        if lecture is None:
            raise RetrievalLectureNotFound
        processing_version = lecture.processing_version
        transcript = db.scalar(
            select(Transcript).where(
                Transcript.lecture_id == lecture_id,
                Transcript.processing_version == processing_version,
            )
        )
        passages: list[RetrievalPassage] = []
        if transcript is not None:
            passages.extend(extract_transcript_passages(transcript))
            notes = list(
                db.scalars(
                    select(Note)
                    .where(
                        Note.lecture_id == lecture_id,
                        Note.processing_version == processing_version,
                        Note.transcript_id == transcript.id,
                    )
                    .order_by(Note.created_at.asc(), Note.id.asc())
                )
            )
            for note in notes:
                passages.extend(extract_note_passages(note))
    except RetrievalLectureNotFound:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise RetrievalPersistenceError from None
    ranked = rank_passages(
        passages,
        question,
        top_k=top_k,
        max_context_chars=max_context_chars,
    )
    return RetrievalResult(
        lecture_id=lecture.id,
        processing_version=processing_version,
        passages=tuple(ranked),
    )
