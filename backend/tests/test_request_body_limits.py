import asyncio
import json
from pathlib import Path
import tempfile
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from starlette.responses import JSONResponse

from app.config import Settings
from app.core.request_limits import RequestBodyLimitMiddleware
from app.main import create_app


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "audio_upload_dir": tmp_path / "uploads",
    }
    values.update(overrides)
    return Settings(**values)


def make_scope(
    path: str,
    *,
    method: str = "POST",
    headers: dict[str, str] | None = None,
) -> dict[str, object]:
    raw_headers = [
        (name.lower().encode("latin-1"), value.encode("latin-1"))
        for name, value in (headers or {}).items()
    ]
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "root_path": "",
        "headers": raw_headers,
        "client": ("127.0.0.1", 1234),
        "server": ("testserver", 80),
        "state": {},
    }


def request_messages(chunks: list[bytes]) -> list[dict[str, object]]:
    return [
        {
            "type": "http.request",
            "body": chunk,
            "more_body": index < len(chunks) - 1,
        }
        for index, chunk in enumerate(chunks)
    ]


def run_asgi(
    app,
    scope: dict[str, object],
    messages: list[dict[str, object]],
    receive_guard=None,
) -> list[dict[str, object]]:
    sent: list[dict[str, object]] = []
    pending = list(messages)

    async def receive():
        if receive_guard is not None:
            receive_guard()
        if not pending:
            return {"type": "http.disconnect"}
        return pending.pop(0)

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return sent


def response_parts(
    sent: list[dict[str, object]],
) -> tuple[int, dict[str, str], object]:
    start = next(message for message in sent if message["type"] == "http.response.start")
    headers = {
        name.decode("latin-1").lower(): value.decode("latin-1")
        for name, value in start.get("headers", [])
    }
    body = b"".join(
        message.get("body", b"")
        for message in sent
        if message["type"] == "http.response.body"
    )
    payload = json.loads(body) if body else None
    return int(start["status"]), headers, payload


class ReadingApp:
    def __init__(self) -> None:
        self.called = False
        self.received_bytes = 0
        self.completed = False
        self.disconnects = 0

    async def __call__(self, scope, receive, send):
        self.called = True
        while True:
            message = await receive()
            if message["type"] == "http.request":
                self.received_bytes += len(message.get("body", b""))
                if not message.get("more_body", False):
                    self.completed = True
                    break
            elif message["type"] == "http.disconnect":
                self.disconnects += 1
                break
        await JSONResponse({"ok": True})(scope, receive, send)


def test_request_limit_settings_have_safe_defaults_and_validation(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)

    assert settings.max_request_body_bytes == 1_048_576
    assert settings.audio_upload_body_overhead_bytes == 65_536
    assert settings.audio_upload_max_files == 1
    assert settings.audio_upload_max_fields == 1
    assert settings.audio_upload_max_part_size_bytes == 4096
    with pytest.raises(ValidationError):
        make_settings(tmp_path, max_request_body_bytes=0)
    with pytest.raises(ValidationError):
        make_settings(tmp_path, audio_upload_body_overhead_bytes=0)
    with pytest.raises(ValidationError):
        make_settings(tmp_path, audio_upload_max_files=0)
    with pytest.raises(ValidationError):
        make_settings(tmp_path, audio_upload_max_part_size_bytes=0)


def test_audio_body_limit_accepts_exact_boundary_and_rejects_next_byte(
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        max_audio_upload_bytes=100,
        audio_upload_body_overhead_bytes=256,
    )
    audio_path = f"/api/v1/lectures/{uuid4()}/audio"
    boundary = 356

    allowed_app = ReadingApp()
    allowed_middleware = RequestBodyLimitMiddleware(allowed_app, settings=settings)
    allowed_scope = make_scope(
        audio_path,
        headers={
            "content-type": "multipart/form-data; boundary=test",
            "content-length": str(boundary),
        },
    )
    allowed_sent = run_asgi(
        allowed_middleware,
        allowed_scope,
        request_messages([b"a" * 200, b"b" * 156]),
    )
    allowed_status, _, allowed_payload = response_parts(allowed_sent)

    assert allowed_status == 200
    assert allowed_payload == {"ok": True}
    assert allowed_app.called is True
    assert allowed_app.received_bytes == boundary
    assert allowed_app.completed is True

    rejected_app = ReadingApp()
    rejected_middleware = RequestBodyLimitMiddleware(rejected_app, settings=settings)
    rejected_scope = make_scope(
        audio_path,
        headers={
            "content-type": "multipart/form-data; boundary=test",
            "content-length": str(boundary + 1),
        },
    )
    rejected_sent = run_asgi(
        rejected_middleware,
        rejected_scope,
        request_messages([b"a" * 200, b"b" * 157]),
    )
    rejected_status, _, rejected_payload = response_parts(rejected_sent)

    assert rejected_status == 413
    assert rejected_app.called is False
    assert rejected_payload["error"]["code"] == "payload_too_large"
    assert rejected_payload["error"]["details"] == []
    assert rejected_payload["error"]["request_id"].startswith("req_")


def test_oversized_content_length_is_rejected_before_body_or_multipart_parser(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(
        tmp_path,
        max_audio_upload_bytes=100,
        audio_upload_body_overhead_bytes=256,
        cors_allow_origins=["http://localhost:5173"],
    )
    application = create_app(settings)
    parser_called = False

    def fail_parser(self):
        nonlocal parser_called
        parser_called = True
        raise AssertionError("multipart parser must not run")

    monkeypatch.setattr("starlette.formparsers.MultiPartParser.parse", fail_parser)
    receive_calls = 0

    async def receive_guard() -> None:
        nonlocal receive_calls
        receive_calls += 1
        raise AssertionError("body must not be read")

    path = f"/api/v1/lectures/{uuid4()}/audio"
    scope = make_scope(
        path,
        headers={
            "content-type": "multipart/form-data; boundary=test",
            "content-length": "357",
            "origin": "http://localhost:5173",
        },
    )
    sent: list[dict[str, object]] = []

    async def capture(message):
        sent.append(message)

    async def run() -> None:
        await application(scope, receive_guard, capture)

    asyncio.run(run())
    status, headers, payload = response_parts(sent)

    assert status == 413
    assert payload["error"]["code"] == "payload_too_large"
    assert "audio file exceeds" in payload["error"]["message"]
    assert headers["access-control-allow-origin"] == "http://localhost:5173"
    assert receive_calls == 0
    assert parser_called is False


def test_streamed_oversized_body_without_content_length_is_rejected(
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        max_audio_upload_bytes=100,
        audio_upload_body_overhead_bytes=256,
    )
    app = ReadingApp()
    middleware = RequestBodyLimitMiddleware(app, settings=settings)
    scope = make_scope(
        f"/api/v1/lectures/{uuid4()}/audio",
        headers={"content-type": "multipart/form-data; boundary=test"},
    )

    sent = run_asgi(
        middleware,
        scope,
        request_messages([b"a" * 200, b"b" * 200]),
    )
    status, _, payload = response_parts(sent)

    assert status == 413
    assert payload["error"]["code"] == "payload_too_large"
    assert app.called is True
    assert app.received_bytes == 200
    assert app.completed is False


def test_streamed_oversized_json_without_content_length_is_rejected(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, max_request_body_bytes=64)
    application = create_app(settings)
    scope = make_scope(
        "/api/v1/auth/login",
        headers={"content-type": "application/json"},
    )

    sent = run_asgi(
        application,
        scope,
        request_messages([b'{"email":"', b"x" * 80, b'"}']),
    )
    status, _, payload = response_parts(sent)

    assert status == 413
    assert payload["error"]["code"] == "payload_too_large"
    assert payload["error"]["details"] == []


def test_actual_body_larger_than_declared_content_length_is_rejected(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, max_request_body_bytes=1024)
    app = ReadingApp()
    middleware = RequestBodyLimitMiddleware(app, settings=settings)
    scope = make_scope(
        "/api/v1/auth/login",
        headers={
            "content-type": "application/json",
            "content-length": "10",
        },
    )

    sent = run_asgi(
        middleware,
        scope,
        request_messages([b"123456", b"789012"]),
    )
    status, _, payload = response_parts(sent)

    assert status == 413
    assert payload["error"]["code"] == "payload_too_large"
    assert app.received_bytes == 6
    assert app.completed is False


def test_oversized_json_rejected_and_normal_json_still_works(
    auth_client: TestClient,
    auth_settings: Settings,
) -> None:
    auth_settings.max_request_body_bytes = 512

    oversized = auth_client.post(
        "/api/v1/auth/login",
        json={"email": "x" * 700, "password": "invalid password"},
    )
    normal = auth_client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.edu", "password": "invalid password"},
    )

    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "payload_too_large"
    assert normal.status_code == 401
    assert normal.json()["error"]["code"] == "invalid_credentials"


@pytest.mark.parametrize(
    "case",
    ["too_many_files", "too_many_fields", "field_too_large", "unknown_field"],
)
def test_multipart_parser_limits_reject_excessive_multipart_input(
    auth_client: TestClient,
    auth_settings: Settings,
    case: str,
) -> None:
    url = f"/api/v1/lectures/{uuid4()}/audio"
    if case == "too_many_files":
        response = auth_client.post(
            url,
            files=[
                ("file", ("one.mp3", b"not-audio", "audio/mpeg")),
                ("file", ("two.mp3", b"not-audio", "audio/mpeg")),
            ],
        )
    elif case == "too_many_fields":
        response = auth_client.post(
            url,
            files={"file": ("one.mp3", b"not-audio", "audio/mpeg")},
            data={"language": "en", "extra": "value"},
        )
    elif case == "field_too_large":
        response = auth_client.post(
            url,
            files={"file": ("one.mp3", b"not-audio", "audio/mpeg")},
            data={"language": "x" * 5000},
        )
    else:
        response = auth_client.post(
            url,
            files={"file": ("one.mp3", b"not-audio", "audio/mpeg")},
            data={"unexpected": "value"},
        )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_multipart_request"
    assert response.json()["error"]["details"] == []
    if auth_settings.audio_upload_dir.exists():
        assert not list(auth_settings.audio_upload_dir.rglob("*"))


def test_partial_multipart_spool_file_is_closed_when_body_limit_is_exceeded(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(
        tmp_path,
        max_audio_upload_bytes=512,
        audio_upload_body_overhead_bytes=256,
    )
    application = create_app(settings)
    real_spooled = tempfile.SpooledTemporaryFile
    created_files: list[object] = []

    class TrackedSpooledTemporaryFile:
        def __init__(self, *args, **kwargs):
            self._wrapped = real_spooled(*args, **kwargs)
            self.closed = False
            created_files.append(self)

        def __getattr__(self, name):
            return getattr(self._wrapped, name)

        def close(self):
            self.closed = True
            return self._wrapped.close()

    monkeypatch.setattr(
        "starlette.formparsers.SpooledTemporaryFile",
        TrackedSpooledTemporaryFile,
    )
    boundary = "----classsathi-body-limit-test"
    prefix = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="lesson.mp3"\r\n'
        "Content-Type: audio/mpeg\r\n\r\n"
    ).encode()
    scope = make_scope(
        f"/api/v1/lectures/{uuid4()}/audio",
        headers={"content-type": f"multipart/form-data; boundary={boundary}"},
    )
    first_chunk = prefix + b"x" * 40
    second_chunk = b"y" * 700
    sent = run_asgi(
        application,
        scope,
        request_messages([first_chunk, second_chunk]),
    )
    status, _, payload = response_parts(sent)

    assert status == 413
    assert payload["error"]["code"] == "payload_too_large"
    assert created_files
    assert all(file.closed for file in created_files)
    if settings.audio_upload_dir.exists():
        assert not list(settings.audio_upload_dir.rglob("*.uploading"))
        assert not list(settings.audio_upload_dir.rglob("*.mp3"))


def test_client_disconnect_passes_through_body_limit_middleware(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, max_request_body_bytes=64)
    app = ReadingApp()
    middleware = RequestBodyLimitMiddleware(app, settings=settings)
    scope = make_scope(
        "/api/v1/auth/login",
        headers={"content-type": "application/json"},
    )

    sent = run_asgi(
        middleware,
        scope,
        [
            {"type": "http.request", "body": b"x" * 10, "more_body": True},
            {"type": "http.disconnect"},
        ],
    )
    status, _, payload = response_parts(sent)

    assert status == 200
    assert payload == {"ok": True}
    assert app.disconnects == 1
    assert app.received_bytes == 10


def test_invalid_content_length_is_rejected_safely(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, max_request_body_bytes=1024)
    app = ReadingApp()
    middleware = RequestBodyLimitMiddleware(app, settings=settings)
    scope = make_scope(
        "/api/v1/auth/login",
        headers={
            "content-type": "application/json",
            "content-length": "not-a-number",
        },
    )

    sent = run_asgi(middleware, scope, request_messages([b"{}"]))
    status, _, payload = response_parts(sent)

    assert status == 400
    assert payload["error"]["code"] == "invalid_content_length"
    assert app.called is False
