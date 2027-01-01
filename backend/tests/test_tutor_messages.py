from datetime import datetime, timedelta, timezone
import json
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.security import create_access_token
from app.models import (
    Lecture,
    Subject,
    Transcript,
    TutorConversation,
    TutorMessage,
    User,
)
from app.services.ai_service import (
    AIProviderUnavailable,
    AIRateLimited,
    AIResult,
    AITimeout,
)
from app.services.rag_service import RetrievalLectureNotFound
from app.services.tutor_answer_service import (
    NO_CONTEXT_ANSWER,
    TutorAnswerResult,
)
from app.services.tutor_service import (
    TutorPersistenceError,
    submit_tutor_message,
)


FIXED_NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
LONG_MEMBRANE_TEXT = (
    "The cell membrane controls what enters and leaves the cell. " * 20
).strip()
MESSAGE_KEYS = {"id", "role", "content", "source_refs", "created_at"}


class StaticTutorAIProvider:
    provider_name = "test-tutor-ai"

    def __init__(
        self,
        *,
        payload: dict[str, object] | None = None,
        raw_content: str | None = None,
        errors: list[Exception | None] | None = None,
    ) -> None:
        self.payload = payload
        self.raw_content = raw_content
        self.errors = list(errors or [])
        self.calls = 0
        self.prompts: list[str] = []

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        json_mode: bool = False,
        json_schema: dict[str, object] | None = None,
        json_schema_name: str = "schema",
        model: str | None = None,
        temperature: float | None = None,
    ) -> AIResult:
        del system_prompt, json_mode, json_schema, json_schema_name, model, temperature
        self.calls += 1
        self.prompts.append(prompt)
        if self.errors:
            error = self.errors.pop(0)
            if error is not None:
                raise error
        if self.raw_content is not None:
            content = self.raw_content
        else:
            content = json.dumps(
                self.payload
                or {
                    "answer": "The cell membrane controls transport.",
                    "cited_passage_ids": ["P1"],
                }
            )
        return AIResult(
            content=content,
            provider=self.provider_name,
            model="test-tutor-v1",
        )


def _headers(user: User, settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user.id, settings)}",
    }


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _create_owner_lecture(
    engine: Engine,
    email: str,
    *,
    segments: list[dict[str, object]] | None = None,
) -> tuple[User, UUID, UUID]:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Tutor message test user",
    )
    with Session(engine) as db:
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Tutor message lecture",
            processing_status="ready",
            processing_stage="notes_complete",
            processing_attempt=1,
            processing_version=1,
        )
        db.add(lecture)
        db.flush()
        transcript = Transcript(
            lecture_id=lecture.id,
            processing_version=1,
            text=" ".join(
                str(segment.get("text", "")) for segment in segments or []
            ),
            language="en",
            segments=segments or [],
            provider="test-provider",
        )
        db.add(transcript)
        db.commit()
        db.refresh(user)
        return user, lecture.id, transcript.id


def _create_conversation(
    engine: Engine,
    *,
    user_id: UUID,
    lecture_id: UUID,
    updated_at: datetime | None = None,
) -> UUID:
    with Session(engine) as db:
        conversation = TutorConversation(
            user_id=user_id,
            lecture_id=lecture_id,
            title="Tutor conversation",
            created_at=FIXED_NOW - timedelta(days=2),
            updated_at=updated_at or FIXED_NOW - timedelta(days=1),
        )
        db.add(conversation)
        db.commit()
        return conversation.id


def _messages(engine: Engine, conversation_id: UUID) -> list[TutorMessage]:
    with Session(engine) as db:
        return list(
            db.scalars(
                select(TutorMessage)
                .where(TutorMessage.conversation_id == conversation_id)
                .order_by(
                    TutorMessage.created_at.asc(),
                    TutorMessage.id.asc(),
                )
            )
        )


def _conversation_updated_at(
    engine: Engine,
    conversation_id: UUID,
) -> datetime:
    with Session(engine) as db:
        conversation = db.get(TutorConversation, conversation_id)
        assert conversation is not None
        return conversation.updated_at


def _install_provider(
    monkeypatch: pytest.MonkeyPatch,
    provider: object,
) -> None:
    monkeypatch.setattr(
        "app.services.tutor_answer_service.get_ai_provider",
        lambda _settings: provider,
    )


def _membrane_segments() -> list[dict[str, object]]:
    return [
        {
            "start_seconds": 0.0,
            "end_seconds": 10.0,
            "text": LONG_MEMBRANE_TEXT,
        }
    ]


def test_successful_exchange_persists_messages_updates_conversation_and_shows_in_history(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, transcript_id = _create_owner_lecture(
        auth_engine,
        "tutor-message-success@example.edu",
        segments=_membrane_segments(),
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )
    old_updated_at = _conversation_updated_at(auth_engine, conversation_id)
    provider = StaticTutorAIProvider(
        payload={
            "answer": "The cell membrane controls what enters and leaves the cell.",
            "cited_passage_ids": ["P1"],
        }
    )
    _install_provider(monkeypatch, provider)
    headers = _headers(owner, auth_settings)

    response = auth_client.post(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=headers,
        json={"question": "  What does the cell membrane do?  "},
    )

    assert response.status_code == 201
    assert set(response.json()) == {"data"}
    data = response.json()["data"]
    assert set(data) == {
        "user_message",
        "assistant_message",
        "has_relevant_context",
    }
    assert data["has_relevant_context"] is True
    user_message = data["user_message"]
    assistant_message = data["assistant_message"]
    assert set(user_message) == MESSAGE_KEYS
    assert set(assistant_message) == MESSAGE_KEYS
    assert user_message["role"] == "user"
    assert user_message["content"] == "What does the cell membrane do?"
    assert user_message["source_refs"] == []
    assert assistant_message["role"] == "assistant"
    assert assistant_message["content"] == (
        "The cell membrane controls what enters and leaves the cell."
    )
    assert len(assistant_message["source_refs"]) == 1
    source_ref = assistant_message["source_refs"][0]
    assert source_ref["passage_id"] == "P1"
    assert source_ref["source_type"] == "transcript"
    assert source_ref["source_refs"] == [
        {"segment_id": 0, "start_seconds": 0.0, "end_seconds": 10.0}
    ]
    assert source_ref["segment_ids"] == [0]
    assert source_ref["transcript_id"] == str(transcript_id)
    assert source_ref["note_id"] is None
    for forbidden in (
        "user_id",
        "provider",
        "test-tutor-ai",
        "score",
        str(owner.id),
    ):
        assert forbidden not in response.text
    assert provider.calls == 1
    assert "What does the cell membrane do?" in provider.prompts[0]
    assert "cell membrane controls what enters" in provider.prompts[0]

    stored = _messages(auth_engine, conversation_id)
    assert len(stored) == 2
    assert [message.role for message in stored] == ["user", "assistant"]
    assert stored[0].content == "What does the cell membrane do?"
    assert stored[0].source_refs == []
    assert stored[1].content == assistant_message["content"]
    assert stored[1].source_refs == assistant_message["source_refs"]
    assert str(stored[0].id) == user_message["id"]
    assert str(stored[1].id) == assistant_message["id"]
    new_updated_at = _conversation_updated_at(auth_engine, conversation_id)
    assert new_updated_at > old_updated_at
    assert new_updated_at.utcoffset() == timedelta(0)

    history = auth_client.get(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=headers,
    )
    assert history.status_code == 200
    items = history.json()["data"]["items"]
    assert [item["role"] for item in items] == ["user", "assistant"]
    assert [set(item) for item in items] == [MESSAGE_KEYS, MESSAGE_KEYS]
    assert items[0]["content"] == "What does the cell membrane do?"
    assert items[0]["source_refs"] == []
    assert items[1]["source_refs"] == assistant_message["source_refs"]
    assert _parse_timestamp(items[0]["created_at"]) < _parse_timestamp(
        items[1]["created_at"]
    )
    assert history.json()["data"]["pagination"]["total"] == 2

    other, _, _ = _create_owner_lecture(
        auth_engine,
        "tutor-message-success-other@example.edu",
        segments=_membrane_segments(),
    )
    foreign_history = auth_client.get(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=_headers(other, auth_settings),
    )
    assert foreign_history.status_code == 404
    assert "cell membrane" not in foreign_history.text


def test_submission_uses_verified_conversation_lecture_and_owner(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, transcript_id = _create_owner_lecture(
        auth_engine,
        "tutor-message-spy@example.edu",
        segments=_membrane_segments(),
    )
    _, other_lecture_id, _ = _create_owner_lecture(
        auth_engine,
        "tutor-message-spy-second@example.edu",
        segments=[
            {
                "start_seconds": 0.0,
                "end_seconds": 5.0,
                "text": "otherlectureterm should not be used.",
            }
        ],
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )
    calls: list[dict[str, object]] = []

    async def spy_answer(
        db: Session,
        user_id: UUID,
        verified_lecture_id: UUID,
        question: str,
        settings: Settings,
        *,
        top_k: int,
        provider: object = None,
    ) -> TutorAnswerResult:
        del db, settings, top_k, provider
        calls.append(
            {
                "user_id": user_id,
                "lecture_id": verified_lecture_id,
                "question": question,
            }
        )
        return TutorAnswerResult(
            answer="Spy grounded answer.",
            source_refs=(
                {
                    "passage_id": "P1",
                    "source_type": "transcript",
                    "source_refs": [
                        {
                            "segment_id": 0,
                            "start_seconds": 0.0,
                            "end_seconds": 10.0,
                        }
                    ],
                    "start_seconds": 0.0,
                    "end_seconds": 10.0,
                    "segment_ids": [0],
                    "note_id": None,
                    "transcript_id": str(transcript_id),
                },
            ),
            has_relevant_context=True,
        )

    monkeypatch.setattr(
        "app.services.tutor_service.answer_lecture_question_async",
        spy_answer,
    )
    headers = _headers(owner, auth_settings)

    response = auth_client.post(
        f"/api/v1/tutor/conversations/{conversation_id}/messages"
        f"?lecture_id={other_lecture_id}",
        headers=headers,
        json={"question": "cell membrane"},
    )

    assert response.status_code == 201
    assert calls == [
        {
            "user_id": owner.id,
            "lecture_id": lecture_id,
            "question": "cell membrane",
        }
    ]
    assert response.json()["data"]["assistant_message"]["source_refs"] == [
        {
            "passage_id": "P1",
            "source_type": "transcript",
            "source_refs": [
                {
                    "segment_id": 0,
                    "start_seconds": 0.0,
                    "end_seconds": 10.0,
                }
            ],
            "start_seconds": 0.0,
            "end_seconds": 10.0,
            "segment_ids": [0],
            "note_id": None,
            "transcript_id": str(transcript_id),
        }
    ]
    stored = _messages(auth_engine, conversation_id)
    assert [message.role for message in stored] == ["user", "assistant"]
    assert stored[1].source_refs == response.json()["data"][
        "assistant_message"
    ]["source_refs"]

    body_override = auth_client.post(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=headers,
        json={"question": "cell membrane", "lecture_id": str(other_lecture_id)},
    )
    assert body_override.status_code == 422
    assert body_override.json()["error"]["code"] == "validation_error"
    assert len(_messages(auth_engine, conversation_id)) == 2


def test_query_lecture_filter_cannot_redirect_retrieval(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, transcript_id = _create_owner_lecture(
        auth_engine,
        "tutor-message-override@example.edu",
        segments=_membrane_segments(),
    )
    _, other_lecture_id, _ = _create_owner_lecture(
        auth_engine,
        "tutor-message-override-second@example.edu",
        segments=[
            {
                "start_seconds": 0.0,
                "end_seconds": 5.0,
                "text": "otherlectureterm should never reach the prompt.",
            }
        ],
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )
    provider = StaticTutorAIProvider(
        payload={
            "answer": "The cell membrane controls what enters and leaves the cell.",
            "cited_passage_ids": ["P1"],
        }
    )
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/tutor/conversations/{conversation_id}/messages"
        f"?lecture_id={other_lecture_id}",
        headers=_headers(owner, auth_settings),
        json={"question": "cell membrane"},
    )

    assert response.status_code == 201
    assert provider.calls == 1
    assert "otherlectureterm" not in provider.prompts[0]
    assistant_refs = response.json()["data"]["assistant_message"]["source_refs"]
    assert assistant_refs[0]["transcript_id"] == str(transcript_id)


def test_ownership_errors_return_not_found_without_generation(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _ = _create_owner_lecture(
        auth_engine,
        "tutor-message-owner@example.edu",
        segments=_membrane_segments(),
    )
    other, _, _ = _create_owner_lecture(
        auth_engine,
        "tutor-message-intruder@example.edu",
        segments=_membrane_segments(),
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )
    old_updated_at = _conversation_updated_at(auth_engine, conversation_id)
    provider = StaticTutorAIProvider()
    _install_provider(monkeypatch, provider)
    other_headers = _headers(other, auth_settings)

    foreign = auth_client.post(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=other_headers,
        json={"question": "cell membrane"},
    )
    missing = auth_client.post(
        f"/api/v1/tutor/conversations/{uuid4()}/messages",
        headers=other_headers,
        json={"question": "cell membrane"},
    )

    for response in (foreign, missing):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
    assert provider.calls == 0
    assert _messages(auth_engine, conversation_id) == []
    assert _conversation_updated_at(auth_engine, conversation_id) == old_updated_at


@pytest.mark.parametrize(
    "payload",
    [
        {"question": ""},
        {"question": "   "},
        {"question": "x" * 2001},
        {"question": "bad\x00question"},
        {"question": "ok", "unexpected": True},
        {"question": 123},
        {},
    ],
)
def test_invalid_submission_payloads_are_rejected(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    payload: dict[str, object],
) -> None:
    owner, lecture_id, _ = _create_owner_lecture(
        auth_engine,
        f"tutor-message-validation-{uuid4()}@example.edu",
        segments=_membrane_segments(),
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )
    old_updated_at = _conversation_updated_at(auth_engine, conversation_id)
    provider = StaticTutorAIProvider()
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=_headers(owner, auth_settings),
        json=payload,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert provider.calls == 0
    assert _messages(auth_engine, conversation_id) == []
    assert _conversation_updated_at(auth_engine, conversation_id) == old_updated_at


def test_empty_retrieval_persists_no_context_exchange(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _ = _create_owner_lecture(
        auth_engine,
        "tutor-message-nocontext@example.edu",
        segments=[
            {
                "start_seconds": 0.0,
                "end_seconds": 5.0,
                "text": "Photosynthesis happens inside chloroplasts.",
            }
        ],
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )
    old_updated_at = _conversation_updated_at(auth_engine, conversation_id)
    provider = StaticTutorAIProvider()
    _install_provider(monkeypatch, provider)
    headers = _headers(owner, auth_settings)

    response = auth_client.post(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=headers,
        json={"question": "cell membrane"},
    )

    assert response.status_code == 201
    data = response.json()["data"]
    assert data["has_relevant_context"] is False
    assert data["user_message"]["content"] == "cell membrane"
    assert data["user_message"]["source_refs"] == []
    assert data["assistant_message"]["role"] == "assistant"
    assert data["assistant_message"]["content"] == NO_CONTEXT_ANSWER
    assert data["assistant_message"]["source_refs"] == []
    assert provider.calls == 0
    stored = _messages(auth_engine, conversation_id)
    assert [message.role for message in stored] == ["user", "assistant"]
    assert stored[1].content == NO_CONTEXT_ANSWER
    assert stored[1].source_refs == []
    assert _conversation_updated_at(auth_engine, conversation_id) > old_updated_at
    history = auth_client.get(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=headers,
    )
    assert [item["role"] for item in history.json()["data"]["items"]] == [
        "user",
        "assistant",
    ]


def test_privacy_disabled_returns_safe_error_and_persists_nothing(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _ = _create_owner_lecture(
        auth_engine,
        "tutor-message-privacy@example.edu",
        segments=_membrane_segments(),
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )
    old_updated_at = _conversation_updated_at(auth_engine, conversation_id)
    private_settings = auth_settings.model_copy(
        update={
            "ai_provider": "groq",
            "groq_api_key": "fake-secret-key",
            "transcription_external_processing_enabled": False,
        }
    )
    original_override = auth_client.app.dependency_overrides[get_settings]
    auth_client.app.dependency_overrides[get_settings] = lambda: private_settings
    try:
        response = auth_client.post(
            f"/api/v1/tutor/conversations/{conversation_id}/messages",
            headers=_headers(owner, auth_settings),
            json={"question": "cell membrane"},
        )
    finally:
        auth_client.app.dependency_overrides[get_settings] = original_override

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_unavailable"
    assert "fake-secret-key" not in response.text
    assert "cell membrane" not in response.text
    assert _messages(auth_engine, conversation_id) == []
    assert _conversation_updated_at(auth_engine, conversation_id) == old_updated_at


@pytest.mark.parametrize(
    ("provider_error", "status_code", "error_code", "retry_after"),
    [
        pytest.param(
            AITimeout("secret=raw-provider-detail"),
            504,
            "provider_timeout",
            None,
            id="timeout",
        ),
        pytest.param(
            AIProviderUnavailable("secret=raw-provider-detail"),
            503,
            "provider_unavailable",
            None,
            id="unavailable",
        ),
        pytest.param(
            AIRateLimited("secret=raw-provider-detail", retry_after_seconds=7),
            429,
            "rate_limited",
            "7",
            id="rate_limited",
        ),
    ],
)
def test_provider_failures_return_safe_errors_and_persist_nothing(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    provider_error: Exception,
    status_code: int,
    error_code: str,
    retry_after: str | None,
) -> None:
    owner, lecture_id, _ = _create_owner_lecture(
        auth_engine,
        f"tutor-message-provider-{uuid4()}@example.edu",
        segments=_membrane_segments(),
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )
    old_updated_at = _conversation_updated_at(auth_engine, conversation_id)
    provider = StaticTutorAIProvider(errors=[provider_error])
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=_headers(owner, auth_settings),
        json={"question": "cell membrane"},
    )

    assert response.status_code == status_code
    error = response.json()["error"]
    assert error["code"] == error_code
    assert set(error) == {"code", "message", "details", "request_id"}
    if retry_after is not None:
        assert response.headers["retry-after"] == retry_after
    else:
        assert "retry-after" not in response.headers
    for forbidden in (
        "raw-provider-detail",
        "secret",
        "traceback",
        "cell membrane",
    ):
        assert forbidden not in response.text
    assert provider.calls == 1
    assert _messages(auth_engine, conversation_id) == []
    assert _conversation_updated_at(auth_engine, conversation_id) == old_updated_at


@pytest.mark.parametrize(
    ("provider", "label"),
    [
        pytest.param(
            StaticTutorAIProvider(raw_content="not valid json"),
            "malformed_json",
        ),
        pytest.param(
            StaticTutorAIProvider(
                payload={
                    "answer": "Fabricated answer.",
                    "cited_passage_ids": ["P9"],
                }
            ),
            "unknown_citation",
        ),
        pytest.param(
            StaticTutorAIProvider(
                payload={
                    "answer": "Duplicate citation.",
                    "cited_passage_ids": ["P1", "P1"],
                }
            ),
            "duplicate_citation",
        ),
        pytest.param(
            StaticTutorAIProvider(
                payload={"answer": "Missing citation.", "cited_passage_ids": []}
            ),
            "missing_citation",
        ),
        pytest.param(
            StaticTutorAIProvider(
                payload={"answer": "", "cited_passage_ids": ["P1"]}
            ),
            "blank_answer",
        ),
    ],
)
def test_invalid_ai_output_persists_nothing(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    provider: StaticTutorAIProvider,
    label: str,
) -> None:
    owner, lecture_id, _ = _create_owner_lecture(
        auth_engine,
        f"tutor-message-invalid-{label}-{uuid4()}@example.edu",
        segments=_membrane_segments(),
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )
    old_updated_at = _conversation_updated_at(auth_engine, conversation_id)
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=_headers(owner, auth_settings),
        json={"question": "cell membrane"},
    )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "provider_invalid_response"
    assert provider.calls == 1
    assert _messages(auth_engine, conversation_id) == []
    assert _conversation_updated_at(auth_engine, conversation_id) == old_updated_at


def test_missing_lecture_after_generation_returns_not_found(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _ = _create_owner_lecture(
        auth_engine,
        "tutor-message-missing-lecture@example.edu",
        segments=_membrane_segments(),
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )

    async def raise_missing(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise RetrievalLectureNotFound

    monkeypatch.setattr(
        "app.services.tutor_service.answer_lecture_question_async",
        raise_missing,
    )

    response = auth_client.post(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=_headers(owner, auth_settings),
        json={"question": "cell membrane"},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert _messages(auth_engine, conversation_id) == []


def test_persistence_failure_rolls_back_both_messages(
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _ = _create_owner_lecture(
        auth_engine,
        "tutor-message-rollback@example.edu",
        segments=_membrane_segments(),
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )
    old_updated_at = _conversation_updated_at(auth_engine, conversation_id)
    provider = StaticTutorAIProvider(
        payload={
            "answer": "The cell membrane controls what enters and leaves the cell.",
            "cited_passage_ids": ["P1"],
        }
    )
    with Session(auth_engine) as db:
        def failing_commit() -> None:
            raise SQLAlchemyError("simulated database failure")

        monkeypatch.setattr(db, "commit", failing_commit)
        with pytest.raises(TutorPersistenceError):
            submit_tutor_message(
                db,
                owner.id,
                conversation_id,
                "cell membrane",
                auth_settings,
                provider=provider,
            )
    assert provider.calls == 1
    assert _messages(auth_engine, conversation_id) == []
    assert _conversation_updated_at(auth_engine, conversation_id) == old_updated_at


def test_route_maps_persistence_failure_safely(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _ = _create_owner_lecture(
        auth_engine,
        "tutor-message-route-persistence@example.edu",
        segments=_membrane_segments(),
    )
    conversation_id = _create_conversation(
        auth_engine,
        user_id=owner.id,
        lecture_id=lecture_id,
    )

    def raise_persistence(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise TutorPersistenceError("internal database detail")

    monkeypatch.setattr(
        "app.routes.tutor.submit_tutor_message",
        raise_persistence,
    )
    response = auth_client.post(
        f"/api/v1/tutor/conversations/{conversation_id}/messages",
        headers=_headers(owner, auth_settings),
        json={"question": "cell membrane"},
    )

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.json()["error"]["message"] == "The tutor operation failed."
    assert "internal database detail" not in response.text
