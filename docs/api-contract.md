# ClassSathi REST API Contract

**Status:** health, authentication, subjects, lectures, and lecture audio upload
are implemented; other endpoints remain the proposed frontend/backend contract.
**Base path:** `/api/v1`.
**Transport:** HTTPS in deployment. JSON uses UTF-8. Upload requests use
`multipart/form-data`.

## 1. Contract-wide rules

### Identifiers, dates, and pagination

- IDs are UUID strings.
- Instants are ISO-8601 UTC strings ending in `Z`. Date-only values use
  `YYYY-MM-DD`; plan dates are interpreted in the authenticated user's IANA
  timezone, while timestamps remain UTC.
- Request and response property names use `snake_case`.
- Collection endpoints accept `limit` (default 20, min 1, max 100) and
  `offset` (default 0, min 0). List responses use:

```json
{"data": {"items": [], "pagination": {"limit": 20, "offset": 0, "total": 0}}}
```

- Query filters are documented per endpoint. Unknown request fields should be
  rejected for security-sensitive inputs; clients must not rely on ignored
  fields. Unless an operation lists query parameters, it has none; path IDs are
  UUIDs as shown in the URL.

### Authentication and ownership

- Public endpoints: health, register, and login.
- Refresh and logout use the refresh cookie plus CSRF header, not a bearer
  access token. All other private-resource endpoints require
  `Authorization: Bearer <access_token>`.
- Access JWT lifetime is 15 minutes (documented MVP default, to be confirmed in
  deployment configuration). The token is
  returned in JSON as `access_token`; the frontend should keep it in memory.
- Registration requires a 15-128 character password. Spaces and Unicode are
  allowed; no uppercase, lowercase, number, or symbol composition rules apply.
- Login/register/refresh set a rotating refresh-JWT cookie named
  `classsathi_refresh` (`HttpOnly; Secure; SameSite=Lax; Path=/api/v1/auth`;
  30-day absolute expiry). The cookie's `Max-Age` is the remaining family
  lifetime; rotation does not extend the absolute expiry. Cookie attributes are
  configured by `COOKIE_SECURE`, `COOKIE_SAMESITE`, `COOKIE_DOMAIN`, and
  `COOKIE_PATH`. Local HTTP uses `COOKIE_SECURE=false`; production requires it
  to be true, and `SameSite=None` always requires Secure.
- Login/register/refresh also set a readable `classsathi_csrf` cookie and
  return the same unpredictable CSRF value as `csrf_token` in the JSON response.
  This value is not an authentication credential. Refresh and cookie-backed
  logout require it in `X-CSRF-Token` (configurable with `CSRF_HEADER_NAME`);
  comparisons are constant-time. The CSRF cookie uses the configured
  `CSRF_COOKIE_NAME` and `CSRF_COOKIE_PATH`.
- The frontend stores access JWTs only in memory, never persistent
  `localStorage`. For login/register/refresh/logout, send browser credentials
  (`credentials: "include"`); send the access JWT as a bearer token on private
  resource requests. Use `fetch(url, {credentials: "include"})` or Axios
  `{withCredentials: true}`. Refresh rotates and invalidates the previous
  credential; reuse of a rotated/revoked token revokes its active family.
  Logout revokes the presented session and clears both cookies.
- Configure CORS with an explicit origin allowlist and credentials only for
  those origins; never combine credentialed CORS with wildcard origins.
  Cross-site hosting uses `SameSite=None; Secure` plus the same CSRF check.
  Permit only required methods/headers (including `Authorization`,
  `Content-Type`, `X-CSRF-Token`, and `Idempotency-Key`). Production
  origins/domain are environment configuration and are not yet set.
- Every private resource is checked against the authenticated user and its
  parent ownership chain. Unknown and not-owned IDs both return `404`.

### Success and error envelope

Successful object responses have a top-level `data` property, except
`204 No Content`. Long-running work returns `202 Accepted` and a current state
resource. Common error form:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Request validation failed.",
    "details": [
      {"field": "email", "message": "A valid email is required.", "type": "value_error"}
    ],
    "request_id": "req_01J..."
  }
}
```

`details` is an array and may be empty. It never includes stack traces,
passwords, tokens, file contents, prompts, or provider credentials. Common
codes: `validation_error` (422), `authentication_required` (401),
`invalid_token` (401), `forbidden` (403 when existence is not sensitive),
`not_found` (404), `conflict` (409), `rate_limited` (429),
`payload_too_large` (413), `unsupported_media_type` (415),
`provider_invalid_response` (502), `provider_unavailable` (503), and
`internal_error` (500). Resource-specific
errors are listed with operations below. All errors include `request_id`.
Transcription provider calls are subject to the configured provider budgets
before requests are sent. Provider rate limits and provider unavailability for
transcription and notes generation occur in background workers: queueing
endpoints accept the job and the worker records failures using its retry
policy. Public processing errors are safe generic messages and do not include
provider responses, credentials, prompts, or transcript content. Notes
generation usage accounting is not implemented. Do not automatically retry
provider calls without an operation-specific safe retry rule.

### Health

#### `GET /api/v1/health`

- **Purpose/auth:** report application-process health and configured service
  identity; public. This does not check database or AI-provider availability.
- **Path/query/body:** none.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"status": "ok", "service": "ClassSathi API", "environment": "development"}}
```

- **Errors/statuses:** `500 internal_error` only for an unhandled server fault.

Potential deployment-level probes named `/health/live` and `/health/ready` may
be added in the future for infrastructure orchestration. They are not current
frontend API endpoints and are not implemented by the MVP API.

## 2. Authentication

#### `POST /api/v1/auth/register`

- **Purpose/auth:** create account and initial session; public.
- **Path/query:** none.
- **Request JSON:**

```json
{"email": "sam@example.edu", "password": "StrongPassphrase1!", "display_name": "Sam", "timezone": "Asia/Kolkata"}
```

`timezone` is an optional IANA timezone; if omitted, the account defaults to
`UTC`.
Registration automatically signs the new user in and creates the initial
refresh-token family.

- **201 response** (also sets refresh and CSRF cookies):

```json
{"data": {"user": {"id": "8b6c1cab-5f8e-4ab8-9d26-e659507c82c2", "email": "sam@example.edu", "display_name": "Sam", "timezone": "Asia/Kolkata"}, "access_token": "eyJ...", "token_type": "bearer", "expires_in": 900, "csrf_token": "random-csrf-value"}}
```

- **Errors/statuses:** `409 email_already_registered`; `422 validation_error`;
  `500 internal_error`. Validation error details never include submitted
  passwords or tokens.

#### `POST /api/v1/auth/login`

- **Purpose/auth:** verify credentials and establish a session; public.
- **Path/query:** none.
- **Request JSON:**

```json
{"email": "sam@example.edu", "password": "StrongPassphrase1!"}
```

- **200 response** (sets refresh and CSRF cookies; same shape as register):

```json
{"data": {"user": {"id": "8b6c1cab-5f8e-4ab8-9d26-e659507c82c2", "email": "sam@example.edu", "display_name": "Sam", "timezone": "Asia/Kolkata"}, "access_token": "eyJ...", "token_type": "bearer", "expires_in": 900, "csrf_token": "random-csrf-value"}}
```

- **Errors/statuses:** `401 invalid_credentials` (same message for unknown
  email/wrong password or inactive account); `422 validation_error`;
  `500 internal_error`.

#### `POST /api/v1/auth/refresh`

- **Purpose/auth:** rotate refresh session and issue a new access token; no
  bearer required, valid refresh cookie and CSRF header required.
- **Path/query/body:** none.
- **Request JSON:** none. Send cookies and `X-CSRF-Token: <csrf-cookie-value>`.
- **200 response** (rotates refresh/CSRF cookies):

```json
{"data": {"access_token": "eyJ...", "token_type": "bearer", "expires_in": 900, "csrf_token": "new-random-csrf-value"}}
```

- **Errors/statuses:** `401 invalid_refresh_session` (including expired,
  invalid, or reused refresh tokens); `403 csrf_failed`; `500 internal_error`.
  Reuse revokes all still-active sessions in the token family before returning
  the error.

#### `POST /api/v1/auth/logout`

- **Purpose/auth:** revoke the presented refresh session and clear cookies;
  when a refresh cookie is present, a valid CSRF header is required; a bearer
  token is not required. Missing, expired, or already-revoked sessions are
  handled idempotently.
- **Path/query/body:** none.
- **Request JSON:** none.
- **204 response:** no body; clears refresh and CSRF cookies.
- **Errors/statuses:** `403 csrf_failed`; `500 internal_error`.

#### `GET /api/v1/auth/me`

- **Purpose/auth:** return the authenticated user's safe profile; access bearer
  token required. Refresh cookies are not accepted for authorization.
- **Path/query/body:** none.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"id": "8b6c1cab-5f8e-4ab8-9d26-e659507c82c2", "email": "sam@example.edu", "display_name": "Sam", "timezone": "Asia/Kolkata", "created_at": "2026-12-24T10:00:00Z"}}
```

- **Errors/statuses:** `401 authentication_required` for a missing token;
  `401 invalid_token` for an invalid/expired token or missing/inactive account.

## 3. Users

#### `PATCH /api/v1/users/me`

- **Purpose/auth:** update editable profile fields; bearer required.
- **Path/query:** none.
- **Request JSON:**

```json
{"display_name": "Sam K.", "timezone": "Asia/Kolkata"}
```

- **200 response:**

```json
{"data": {"id": "8b6c1cab-5f8e-4ab8-9d26-e659507c82c2", "email": "sam@example.edu", "display_name": "Sam K.", "timezone": "Asia/Kolkata", "created_at": "2026-12-24T10:00:00Z"}}
```

- **Errors/statuses:** `401 authentication_required`; `422 validation_error`
  (including invalid IANA timezone); `500 internal_error`. Email/password
  changes use separate future flows and are not accepted here.

## 4. Subjects

Subject names are trimmed and must contain 1-120 characters. Optional
descriptions are limited to 5,000 characters and colors to 16 characters;
blank descriptions and colors are normalized to `null`. Names are unique per
user according to the database constraint; case sensitivity depends on the
configured database collation. `PATCH` requires at least one field, does not
accept a null name, and accepts `null` for `description` or `color` to clear
those values.

#### `GET /api/v1/subjects`

- **Purpose/auth:** list only the caller's subjects; bearer required.
- **Query:** `limit`, `offset`.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"items": [{"id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "name": "Biology", "description": null, "color": null, "created_at": "2026-12-24T10:00:00Z", "updated_at": "2026-12-24T10:00:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `422 validation_error`
  for pagination; `500 internal_error`.

#### `POST /api/v1/subjects`

- **Purpose/auth:** create a subject owned by caller; bearer required.
- **Path/query:** none.
- **Request JSON:**

```json
{"name": "Biology", "description": "Cell biology", "color": "#2E7D32"}
```

- **201 response:**

```json
{"data": {"id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "name": "Biology", "description": "Cell biology", "color": "#2E7D32", "created_at": "2026-12-24T10:00:00Z", "updated_at": "2026-12-24T10:00:00Z"}}
```

- **Errors/statuses:** `401 authentication_required`; `409 subject_name_conflict`;
  `422 validation_error`; `500 internal_error`.

#### `GET /api/v1/subjects/{subject_id}`

- **Purpose/auth:** retrieve one owned subject; bearer required.
- **Path:** `subject_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "name": "Biology", "description": null, "color": null, "created_at": "2026-12-24T10:00:00Z", "updated_at": "2026-12-24T10:00:00Z"}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `422 validation_error` for malformed UUID; `500 internal_error`.

#### `PATCH /api/v1/subjects/{subject_id}`

- **Purpose/auth:** update subject metadata; bearer required.
- **Path:** `subject_id` UUID. **Query:** none.
- **Request JSON:**

```json
{"name": "Cell Biology", "description": "Updated description", "color": null}
```

- **200 response:**

```json
{"data": {"id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "name": "Cell Biology", "description": "Updated description", "color": null, "created_at": "2026-12-24T10:00:00Z", "updated_at": "2026-12-24T10:30:00Z"}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `409 subject_name_conflict`; `422 validation_error`; `500 internal_error`.

#### `DELETE /api/v1/subjects/{subject_id}`

- **Purpose/auth:** delete owned subject and its dependent study data; bearer
  required. Audio is retained until this deletion is requested. The operation
  deletes child audio and derived private data under the lecture-deletion
  policy.
- **Path:** `subject_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **204 response:** no body.
- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `409 deletion_blocked` only if a future retention rule applies;
  `503 storage_unavailable` if audio cleanup fails (the subject and child
  database records remain and deletion can be retried); `500 internal_error`.

## 5. Lectures, upload, transcription, and processing

Lecture titles are trimmed and must contain 1-200 characters. Optional
descriptions are limited to 5,000 characters; blank descriptions are normalized
to `null`. `recorded_at`, when provided, must be a timezone-aware UTC
timestamp. Create and update requests reject unknown fields. Updates accept only
`title`, `description`, and `recorded_at`; `title` cannot be null, while
`description` and `recorded_at` may be set to `null`. Empty PATCH requests are
invalid. Metadata updates return `409 lecture_processing` while processing is
`queued`, `transcribing`, `generating_notes`, or `indexing`. Subject association
and processing/storage fields are read-only through these endpoints.

#### `GET /api/v1/subjects/{subject_id}/lectures`

- **Purpose/auth:** list lectures in an owned subject; bearer required.
- **Path:** `subject_id` UUID. **Query:** `limit`, `offset`.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"items": [{"id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "title": "Cell structure", "description": null, "recorded_at": null, "processing_status": "awaiting_upload", "created_at": "2026-12-24T10:05:00Z", "updated_at": "2026-12-24T10:05:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for
  missing or unowned subject; `422 validation_error` for pagination;
  `500 internal_error`.

#### `POST /api/v1/subjects/{subject_id}/lectures`

- **Purpose/auth:** create a lecture in an owned subject; bearer required.
- **Path:** `subject_id` UUID.
- **Request JSON:**

```json
{"title": "Cell structure", "description": "Week 1", "recorded_at": "2026-12-23T09:00:00Z"}
```

- **Validation:** `title` is required; `description` and `recorded_at` are
  optional. The `subject_id` is taken from the path and must belong to the
  authenticated user.
- **201 response:**

```json
{"data": {"id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "title": "Cell structure", "description": "Week 1", "recorded_at": "2026-12-23T09:00:00Z", "processing_status": "awaiting_upload", "created_at": "2026-12-24T10:05:00Z", "updated_at": "2026-12-24T10:05:00Z"}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for a
  missing or unowned subject; `422 validation_error`; `500 internal_error`.

#### `GET /api/v1/lectures/{lecture_id}`

- **Purpose/auth:** retrieve an owned lecture; bearer required.
- **Path:** `lecture_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "title": "Cell structure", "description": "Week 1", "recorded_at": null, "processing_status": "awaiting_upload", "created_at": "2026-12-24T10:05:00Z", "updated_at": "2026-12-24T10:05:00Z"}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `422 validation_error`; `500 internal_error`.

#### `PATCH /api/v1/lectures/{lecture_id}`

- **Purpose/auth:** update lecture metadata; bearer required.
- **Path:** `lecture_id` UUID.
- **Request JSON:**

```json
{"title": "Cell structure and function", "description": "Week 1 recording", "recorded_at": null}
```

- **Validation:** accepts only the documented metadata fields; `subject_id`,
  processing state, and storage fields cannot be changed.
- **200 response:**

```json
{"data": {"id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "title": "Cell structure and function", "description": "Week 1 recording", "recorded_at": null, "processing_status": "awaiting_upload", "created_at": "2026-12-24T10:05:00Z", "updated_at": "2026-12-24T10:30:00Z"}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `409 lecture_processing` during active processing; `422 validation_error`;
  `500 internal_error`.

#### `DELETE /api/v1/lectures/{lecture_id}`

- **Purpose/auth:** delete owned lecture and dependent private study assets;
  bearer required.
- **Path:** `lecture_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **204 response:** no body.
- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `503 storage_unavailable` if audio cleanup fails (the lecture and derived
  records remain and deletion can be retried); `500 internal_error`. Deletion
  cascades lecture-derived data; optional revision-task lecture references are
  set to `null`.

#### `POST /api/v1/lectures/{lecture_id}/audio`

- **Purpose/auth:** upload/replace audio for owned lecture; bearer required.
- **Path:** `lecture_id` UUID. **Query:** none.
- **Request:** multipart form field `file` (one audio file), and optional
  `language` field (`en`, `hi`, or `as`). Omit it for provider auto-detection.
  The selection is stored with the processing version and preserved on worker
  retries. Accepted
  extensions are `.mp3`, `.wav`, `.m4a`, and `.webm`, with matching audio MIME
  types (`audio/mpeg`, `audio/wav`/`audio/x-wav`, `audio/mp4`/`audio/x-m4a`,
  and `audio/webm`). Deployments may configure a subset. The server enforces
  the 100,000,000-byte maximum while streaming and validates the container
  signature and audio stream. `ffprobe` must be available on the server for
  stream verification and duration metadata. The configurable duration limit
  defaults to 7,200 seconds in development; production must set and approve its
  own maximum.
- **Request JSON:** not used. Example:
  `curl -X POST /api/v1/lectures/{lecture_id}/audio -H "Authorization: Bearer <token>" -F "file=@lecture-01.mp3" -F "language=as"`.
- **202 response:**

```json
{"data": {"lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "audio": {"display_name": "lecture-audio.mp3", "content_type": "audio/mpeg", "size_bytes": 8421, "duration_seconds": 12, "uploaded_at": "2026-12-23T09:00:00Z"}, "processing_status": "queued", "processing_stage": "queued", "processing_attempt": 0, "status_url": "/api/v1/lectures/627b3195-ec09-4c7a-8dcb-899422968b6d/processing"}}
```

- The response exposes no object key or local path. Upload acknowledgment only
  queues the lecture; it does not perform transcription or notes generation.
- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `409 processing_in_progress`; `413 payload_too_large`;
  `415 unsupported_media_type`; `422 validation_error`;
  `413 audio_duration_limit_exceeded`; `422 extension_content_type_mismatch`;
  `503 storage_unavailable`; `500 internal_error`.

#### `GET /api/v1/lectures/{lecture_id}/processing`

- **Purpose/auth:** poll current processing state; bearer required.
- **Path:** `lecture_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "processing_status": "transcribing", "processing_stage": "transcribing", "processing_attempt": 1, "processing_updated_at": "2026-12-24T10:10:00Z", "error": null}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `500 internal_error`.
- A failed job returns the same `200` status resource with
  `processing_status: "failed"` and `error: {"code": "processing_failed",
  "message": "Lecture processing failed."}`. The message is safe for display;
  internal provider details, credentials, raw provider responses, and
  transcript contents are not returned.
- `processing_status` is one of `awaiting_upload`, `queued`, `transcribing`,
  `generating_notes`, `indexing`, `ready`, or `failed`. `queued` includes new
  uploads, manual processing retries, and notes regeneration waiting for the
  worker. `transcribing` means the worker is transcribing audio.
  `generating_notes` means the transcript is stored and notes generation is in
  progress. `indexing` is reserved and is not currently entered by the worker.
  `ready` means the transcript and notes for the current processing version
  were committed successfully, with `processing_stage: "notes_complete"`.
  `failed` means the current job failed after the worker retry policy was
  applied. The frontend polls until `ready` or `failed`; use bounded backoff and
  do not infer completion from elapsed time.
- Transcription providers are disabled by default. Groq
  (`whisper-large-v3-turbo`) is the primary provider; Cloudflare Workers AI
  (`@cf/openai/whisper-large-v3-turbo`) is the optional backup. External
  requests require provider enablement, credentials, explicit free-tier
  confirmation, a positive application budget, and
  `TRANSCRIPTION_EXTERNAL_PROCESSING_ENABLED=true`. Missing Cloudflare
  credentials do not prevent Groq-only operation. The worker returns a lecture
  to `queued` or marks it `failed` according to safe failure/retry policy. The
  same convention applies to background notes generation, including provider
  rate limits and provider unavailability. These provider failures are
  asynchronous: queueing endpoints accept the job and do not return HTTP `429`
  or `503` for provider faults. The public status endpoint does not expose
  credentials, provider response bodies, transcript contents, or internal
  diagnostic text.
- Automatic routing uses the configured Groq/Cloudflare order and only falls
  back for safe rejections, rate/quota exhaustion, supported oversize inputs,
  or empty valid responses. Authentication failures, invalid media, ownership
  or database failures, and uncertain provider submissions do not fall back.
  Manual mode uses one environment-configured provider only. Restart the worker
  after changing provider settings; queued lecture versions remain intact.
- The upload language is preserved; providers are called in transcription
  mode only, with no automatic translation. Empty results are never persisted
  as transcript text. The provider usage ledger records estimated usage
  separately from provider-reported actual usage, and UTC daily budgets and
  atomic reservations apply before requests. Groq's organization-level limits
  vary by account; ClassSathi does not assert exact provider quota remaining.
- Requests with ambiguous outcomes are not automatically retried or sent to
  the backup. Their status is failed for operator review; the existing
  student retry endpoint rejects these outcomes to prevent blind duplicate
  submissions. No provider switch or quota-management endpoint is exposed.
- Audio is sent to external services only when the global external-processing
  setting is enabled. This phase does not implement per-student consent
  capture; obtain and document appropriate consent before enabling external
  processing. Never put audio on public URLs.

#### `POST /api/v1/lectures/{lecture_id}/processing/retry`

- **Purpose/auth:** queue a new transcription version for an owned failed
  lecture; bearer required.
- **Path:** `lecture_id` UUID.
- **Request JSON:** `{}`.
- **202 response:**

```json
{"data": {"lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "processing_status": "queued", "processing_stage": "queued", "processing_attempt": 0, "processing_updated_at": "2026-12-24T10:10:00Z", "error": null}}
```

- The request is accepted only for an owned failed lecture with an existing
  private audio object, and is subject to the configured retry cooldown. A
  retry increments `processing_version`; previous transcript versions are
  preserved. A failed request with an uncertain provider outcome is not
  eligible for this endpoint because provider status cannot be verified.
- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `409 processing_not_retryable` when the lecture is not failed, has no
  retrievable audio, or is still in cooldown; `503 storage_unavailable`;
  `500 internal_error`.

#### `GET /api/v1/lectures/{lecture_id}/transcript`

- **Purpose/auth:** retrieve the latest persisted transcript version for an
  owned lecture; bearer required. Unowned or missing lectures return `404`.
- **Path:** `lecture_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"id": "4fc2157e-50fc-4dcf-aa27-b6b92b15cedd", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "language": "en", "text": "The cell is the basic unit of life.", "segments": [{"start_seconds": 0.0, "end_seconds": 3.2, "text": "The cell is the basic unit of life."}], "created_at": "2026-12-24T10:09:00Z"}}
```

- The endpoint returns the highest persisted transcript version. It is
  read-only and does not delete an older transcript when a newer processing
  attempt fails.
- **Errors/statuses:** `401 authentication_required`; `404 not_found` if the
  lecture is missing or unowned, or if no transcript exists and processing is
  not active; `409 processing_not_complete` when processing is active and no
  transcript exists yet; `500 internal_error`.

## 6. Notes

Notes generation runs in the background worker. All notes endpoints require a
bearer token and check lecture ownership; missing and unowned resources both
return `404 not_found`.

#### `GET /api/v1/lectures/{lecture_id}/notes`

- **Purpose/auth:** list notes versions for an owned lecture, newest first;
  bearer required.
- **Path:** `lecture_id` UUID. **Query:** `limit` (1-100, default 20),
  `offset` (0 or greater, default 0).
- **Request JSON:** none.
- **200 response:** pagination object whose items have `id`, `lecture_id`,
  `summary`, `key_points`, `definitions`, `source_refs`, `created_at`.
- **Example response:**

```json
{"data": {"items": [{"id": "a57bb3c2-9cc6-42fb-946e-66ac8139042e", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "summary": "Cells are the basic units of life.", "key_points": ["Cells contain specialized structures."], "definitions": [{"term": "cell", "definition": "The basic unit of life."}], "source_refs": [{"start_seconds": 0.0, "end_seconds": 3.2}], "created_at": "2026-12-24T10:10:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `422 validation_error`; `500 internal_error`.

#### `GET /api/v1/notes/{note_id}`

- **Purpose/auth:** retrieve one owned note; bearer required. Missing and
  unowned notes both return `404 not_found`.
- **Path:** `note_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"id": "a57bb3c2-9cc6-42fb-946e-66ac8139042e", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "summary": "Cells are the basic units of life.", "key_points": ["Cells contain specialized structures."], "definitions": [{"term": "cell", "definition": "The basic unit of life."}], "source_refs": [{"start_seconds": 0.0, "end_seconds": 3.2}], "created_at": "2026-12-24T10:10:00Z"}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `500 internal_error`.

#### `POST /api/v1/lectures/{lecture_id}/notes/generate`

- **Purpose/auth:** queue notes regeneration from the transcript for the
  lecture's current processing version; bearer required. The lecture must be
  owned; missing and unowned lectures return `404 not_found`.
- **Path:** `lecture_id` UUID.
- **Request JSON:** optional; omit it, send `{}`, or send:

```json
{"include_definitions": true}
```

- **Behaviour:** unknown fields are rejected. `include_definitions` defaults to
  `true`. When `false`, the worker instructs the provider to return an empty
  definitions array and rejects nonempty definitions as invalid output. The
  server copies the transcript for the current processing version into a new
  processing version, sets `processing_status: "queued"`, `processing_stage:
  "queued"`, and `processing_attempt: 0`, and preserves older transcript and
  notes versions. It refuses to copy an older transcript when no transcript
  exists for the current processing version.
- **202 response:**

```json
{"data": {"lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "status": "queued", "status_url": "/api/v1/lectures/627b3195-ec09-4c7a-8dcb-899422968b6d/processing"}}
```

- Poll `status_url` (`GET /api/v1/lectures/{lecture_id}/processing`) for worker
  progress. Provider rate limits, timeouts, and provider unavailability happen
  asynchronously and use the worker retry and failure policy; they are visible
  through the processing status resource, not as synchronous `429` or `503`
  responses from this endpoint.
- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `409 transcript_not_ready` when no transcript matches the current processing
  version or `409 processing_in_progress` when processing is active;
  `422 validation_error`; `500 internal_error`.

## 7. AI tutor and chat

The lecture-specific tutor conversation and message-submission endpoints below
are implemented. Answers use lexical retrieval from the conversation's lecture
and grounded AI generation; semantic embedding search is not implemented yet.
The `/api/v1/chat/sessions` endpoints later in this section remain proposed.

All tutor endpoints require `Authorization: Bearer <access_token>`. Every
conversation lookup is scoped to the authenticated user. Unknown and unowned
conversation or lecture IDs both return `404 not_found`, so ownership is not
disclosed. Responses never include `user_id` or internal database fields.

#### `POST /api/v1/lectures/{lecture_id}/tutor/conversations`

- **Purpose/auth:** create a tutor conversation owned by the caller for an owned lecture; bearer required.
- **Path:** `lecture_id` UUID.
- **Request JSON:** optional `{"title": "Cell questions"}`; the body may be omitted. `title` is optional, maximum 200 characters, and surrounding whitespace is trimmed. A whitespace-only title becomes `null`. Unknown fields are rejected.
- **201 response:**

```json
{"data": {"id": "a76d120b-0491-4139-8be7-f75d09fb6b49", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "title": "Cell questions", "created_at": "2026-12-27T10:15:00Z", "updated_at": "2026-12-27T10:15:00Z"}}
```

- Conversation fields are `id`, `lecture_id`, `title`, `created_at`, and `updated_at`. Messages and `user_id` are not included.
- **Errors/statuses:** `401 authentication_required`; `404 not_found` for a missing or unowned lecture; `422 validation_error` for an invalid title, unknown fields, or malformed body; `500 internal_error`.

#### `GET /api/v1/tutor/conversations`

- **Purpose/auth:** list caller-owned tutor conversations; bearer required.
- **Query:** optional `lecture_id` UUID, `limit` (default 20, range 1–100), and `offset` (default 0, minimum 0).
- **Request JSON:** none.
- **200 response:** paginated conversation objects. Only the caller's conversations are returned, ordered by `updated_at` descending, then `id` descending, so pagination is stable. When `lecture_id` is supplied, only conversations for that owned lecture are returned; a missing or unowned lecture filter returns `404 not_found`.
- **Example response:**

```json
{"data": {"items": [{"id": "a76d120b-0491-4139-8be7-f75d09fb6b49", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "title": "Cell questions", "created_at": "2026-12-27T10:15:00Z", "updated_at": "2026-12-27T10:15:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for an unknown or unowned lecture filter; `422 validation_error` for invalid `lecture_id`, `limit`, or `offset`; `500 internal_error`.

#### `GET /api/v1/tutor/conversations/{conversation_id}`

- **Purpose/auth:** retrieve one caller-owned tutor conversation; bearer required. Unowned and missing conversations both return `404 not_found`.
- **Path:** `conversation_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"id": "a76d120b-0491-4139-8be7-f75d09fb6b49", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "title": "Cell questions", "created_at": "2026-12-27T10:15:00Z", "updated_at": "2026-12-27T10:15:00Z"}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`; `422 validation_error` for a malformed `conversation_id`; `500 internal_error`.

#### `GET /api/v1/tutor/conversations/{conversation_id}/messages`

- **Purpose/auth:** list messages in a caller-owned tutor conversation; bearer required. Ownership is checked on the conversation before any message is read. Unowned and missing conversations both return `404 not_found`.
- **Path:** `conversation_id` UUID.
- **Query:** optional `limit` (default 20, range 1–100) and `offset` (default 0, minimum 0).
- **Request JSON:** none.
- **200 response:** paginated message objects in chronological order: `created_at` ascending, then `id` ascending as a deterministic tie-breaker. A conversation with no messages returns an empty `items` array and `total` of `0`. Each message has `id`, `role`, `content`, `source_refs`, and `created_at`. `role` is `user` or `assistant`. `source_refs` is a JSON array and defaults to `[]`. Messages are UTC timestamps.
- **Example response:**

```json
{"data": {"items": [{"id": "f0309e1d-3e59-4839-9b9f-eb125dc0a554", "role": "assistant", "content": "A cell is the basic unit of life.", "source_refs": [{"start_seconds": 0.0, "end_seconds": 2.0}], "created_at": "2026-12-27T10:16:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`; `422 validation_error` for an invalid `conversation_id`, `limit`, or `offset`; `500 internal_error`. This endpoint is read-only.

#### `POST /api/v1/tutor/conversations/{conversation_id}/messages`

- **Purpose/auth:** submit a student question in a caller-owned tutor conversation, generate a grounded answer from that conversation's lecture, and persist both messages; bearer required.
- **Path:** `conversation_id` UUID. The lecture is taken only from the verified conversation; client-supplied lecture IDs are not accepted.
- **Request JSON:** `{"question": "What does the cell membrane do?"}`. `question` is required, trimmed, non-empty, contains no null characters, and is at most 2,000 characters. Unknown fields are rejected.
- **201 response:**

```json
{"data": {"user_message": {"id": "2ab17677-7567-4e31-bdba-6dcaef8002ba", "role": "user", "content": "What does the cell membrane do?", "source_refs": [], "created_at": "2026-12-27T10:15:30Z"}, "assistant_message": {"id": "f0309e1d-3e59-4839-9b9f-eb125dc0a554", "role": "assistant", "content": "The cell membrane controls what enters and leaves the cell.", "source_refs": [{"passage_id": "P1", "source_type": "transcript", "source_refs": [{"segment_id": 0, "start_seconds": 0.0, "end_seconds": 10.0}], "start_seconds": 0.0, "end_seconds": 10.0, "segment_ids": [0], "note_id": null, "transcript_id": "71f98074-6646-4c54-a38f-2adc35282f60"}], "created_at": "2026-12-27T10:15:31Z"}, "has_relevant_context": true}}
```

- Each message object contains only `id`, `role`, `content`, `source_refs`, and `created_at`. Responses never expose `user_id`, provider details, ranking scores, or internal database fields.
- **Grounding and citations:** retrieval uses the conversation lecture's current processing version only. The AI cites temporary passage IDs such as `P1`; the service validates the IDs and builds `assistant_message.source_refs` from the original retrieval passages, never from raw AI JSON. The user message always has an empty `source_refs` list. Invalid, duplicate, unknown, or missing citation IDs fail the request.
- **No-context behaviour:** when retrieval finds no relevant lecture passages, the AI provider is not called. The response returns `has_relevant_context: false`, an assistant message with the deterministic message that the available lecture material does not contain enough relevant information, and an empty assistant `source_refs` list. Both messages are persisted normally.
- **Ownership and privacy:** the conversation lookup requires both the conversation ID and the authenticated user's ID. Missing and unowned conversations both return `404 not_found`. External AI processing stays subject to `transcription_external_processing_enabled`; when disabled, no question or lecture text is sent to an external provider and the request returns `503 provider_unavailable` without persisting messages.
- **Persistence and failures:** answer generation completes before any write begins. Only after successful generation are the user message, assistant message, and conversation `updated_at` written in one transaction and committed once. If generation fails or the database write fails, neither message is stored and `updated_at` does not change. The GET message-history endpoint returns the persisted user message before the assistant message.
- **Errors/statuses:** `401 authentication_required`; `404 not_found` for a missing or unowned conversation or lecture; `422 validation_error` for a blank, oversized, malformed, or null-containing question or unknown fields; `429 rate_limited` (with `Retry-After` when available); `502 provider_invalid_response` for malformed output or invalid citations; `503 provider_unavailable` when external processing is disabled or the provider is unavailable; `504 provider_timeout`; `500 internal_error` for persistence failures. Raw provider errors, traces, and credentials are never returned.

#### `GET /api/v1/chat/sessions`

- **Purpose/auth:** list caller's chat sessions; bearer required.
- **Query:** `limit`, `offset`.
- **Request JSON:** none.
- **200 response:** paginated `items` with `id`, `subject_id`, `title`,
  `created_at`, `updated_at`.
- **Example response:**

```json
{"data": {"items": [{"id": "a76d120b-0491-4139-8be7-f75d09fb6b49", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "title": "Cell membranes", "created_at": "2026-12-24T10:15:00Z", "updated_at": "2026-12-24T10:15:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `422 validation_error`;
  `500 internal_error`.

#### `POST /api/v1/chat/sessions`

- **Purpose/auth:** create a chat with explicit owned context; bearer required.
- **Path/query:** none. `subject_id` is required; one chat session is scoped
  to exactly one subject in the MVP.
- **Request JSON:**

```json
{"subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "title": "Cell membranes"}
```

- **201 response:**

```json
{"data": {"id": "a76d120b-0491-4139-8be7-f75d09fb6b49", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "title": "Cell membranes", "created_at": "2026-12-24T10:15:00Z", "updated_at": "2026-12-24T10:15:00Z"}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for
  unowned subject; `422 validation_error` if `subject_id` is absent or invalid;
  `500 internal_error`.

#### `GET /api/v1/chat/sessions/{session_id}`

- **Purpose/auth:** retrieve caller-owned chat metadata; bearer required.
- **Path:** `session_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"id": "a76d120b-0491-4139-8be7-f75d09fb6b49", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "title": "Cell membranes", "created_at": "2026-12-24T10:15:00Z", "updated_at": "2026-12-24T10:15:00Z"}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `500 internal_error`.

#### `DELETE /api/v1/chat/sessions/{session_id}`

- **Purpose/auth:** delete caller-owned session and messages; bearer required.
- **Path:** `session_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **204 response:** no body.
- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `500 internal_error`.

#### `GET /api/v1/chat/sessions/{session_id}/messages`

- **Purpose/auth:** list messages in caller-owned session; bearer required.
- **Path:** `session_id` UUID. **Query:** `limit`, `offset`.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"items": [{"id": "f0309e1d-3e59-4839-9b9f-eb125dc0a554", "role": "assistant", "content": "The membrane controls what enters and leaves the cell.", "citations": [{"lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "start_seconds": 30.0, "end_seconds": 42.0}], "created_at": "2026-12-24T10:16:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `422 validation_error`; `500 internal_error`.

#### `POST /api/v1/chat/sessions/{session_id}/messages`

- **Purpose/auth:** ask a grounded tutor question; bearer required.
- **Path:** `session_id` UUID.
- **Request JSON:**

```json
{"content": "What does the cell membrane do?"}
```

- **200 response:**

```json
{"data": {"user_message": {"id": "2ab17677-7567-4e31-bdba-6dcaef8002ba", "role": "user", "content": "What does the cell membrane do?", "created_at": "2026-12-24T10:15:30Z"}, "assistant_message": {"id": "f0309e1d-3e59-4839-9b9f-eb125dc0a554", "role": "assistant", "content": "The membrane controls what enters and leaves the cell.", "citations": [{"lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "start_seconds": 30.0, "end_seconds": 42.0}], "created_at": "2026-12-24T10:16:00Z"}, "grounding": "supported"}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `422 validation_error`; `429 rate_limited`; `503 provider_unavailable`;
  `504 provider_timeout`; `500 internal_error`. On provider failure, do not
  return a fabricated assistant success. Persist/return a failed state only if
  the eventual implementation explicitly defines one; otherwise return the
  error and leave retry semantics documented.

## 8. Quizzes and attempts

### Quiz scoring policy

- Each multiple-choice question is worth 1 point.
- A correct answer earns 1 point. An incorrect answer earns 0 points.
- There is no partial credit.
- `score` is the number of points earned, from 0 to `question_count`. It is
  not a percentage.
- `correct_count` is the number of correctly answered questions.
- Grading is deterministic and uses only server-side database data: the
  private `Question.correct_answer` value is compared with the stored
  `QuizAnswer.answer` value. Client-supplied scores, correctness values, and
  answer keys are rejected.
- Correctness, points, total score, correct count, and explanations are not
  available before submission. Quiz generation and quiz retrieval responses
  omit `explanation` completely. After grading, students see per-answer
  `is_correct`, `points_awarded`, stored `explanation`, total `score`, and
  `correct_count`. The raw `correct_answer` field and answer-key dictionary
  are never exposed.
- Grading, answer persistence, and attempt closure happen in one transaction.
  An attempt is never left partially graded.
- Identical resubmission is idempotent. A previously submitted attempt with
  null grading fields is safely graded through an identical resubmission on
  the explicit POST submission workflow. GET attempt endpoints are strictly
  read-only and never grade or modify attempts. An already graded result is
  not overwritten. A conflicting resubmission returns
  `409 attempt_already_submitted`.

#### `POST /api/v1/lectures/{lecture_id}/quizzes`

- **Purpose/auth:** generate a quiz from an owned lecture; bearer required.
- **Path:** `lecture_id` UUID.
- **Request JSON:**

```json
{"title": "Cell review", "question_count": 5, "difficulty": "mixed", "question_types": ["multiple_choice"]}
```

- `question_count` is 1–20 (default 5); `difficulty` is `easy`, `medium`,
  `hard`, or `mixed` (default `mixed`); optional `question_types` defaults to
  `["multiple_choice"]` and MVP supports only `multiple_choice`.

- **201 response:** the created quiz and its safe question content. Question
  responses never include `correct_answer` or `explanation`:

```json
{"data": {"id": "ea4c3ae7-e68a-42db-a176-6ed6bbb32f94", "title": "Cell review", "questions": [{"id": "9e46f9f8-5147-4861-8aca-07fe9f448d9f", "position": 0, "question_type": "multiple_choice", "prompt": "What surrounds the cell?", "options": ["Cell membrane", "Ribosome"]}]}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `409 source_not_ready`; `422 validation_error` for invalid request input;
  `429 rate_limited`; `502 provider_invalid_response`; `503 provider_unavailable`;
  `504 provider_timeout`; `500 internal_error`. Generation has a bounded
  synchronous timeout in the MVP; it does not create an untracked job.

#### `GET /api/v1/quizzes`

- **Purpose/auth:** list caller-owned quizzes; bearer required.
- **Query:** optional `lecture_id`, plus `limit`, `offset`.
- **Request JSON:** none.
- **200 response:** paginated quiz metadata (`id`, `lecture_id`, `title`,
  `question_count`, `created_at`); no answer keys.
- **Example response:**

```json
{"data": {"items": [{"id": "ea4c3ae7-e68a-42db-a176-6ed6bbb32f94", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "title": "Cell review", "question_count": 5, "created_at": "2026-12-24T10:20:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for
  unowned filter lecture; `422 validation_error`; `500 internal_error`.

#### `GET /api/v1/quizzes/{quiz_id}`

- **Purpose/auth:** retrieve a quiz and safe question content; bearer required.
- **Path:** `quiz_id` UUID.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"id": "ea4c3ae7-e68a-42db-a176-6ed6bbb32f94", "title": "Cell review", "questions": [{"id": "9e46f9f8-5147-4861-8aca-07fe9f448d9f", "position": 0, "question_type": "multiple_choice", "prompt": "What surrounds the cell?", "options": ["Cell membrane", "Ribosome"]}]}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `500 internal_error`. `correct_answer` and `explanation` are never included.

#### `DELETE /api/v1/quizzes/{quiz_id}` — DEFERRED, NOT IMPLEMENTED

- **Status:** deferred; no matching backend route exists. Do not call this
  endpoint from the frontend.
- **Reason:** `Question.quiz_id`, `QuizAttempt.quiz_id`, and
  `QuizAnswer.question_id` use `ON DELETE CASCADE`. Deleting a quiz would
  recursively delete its questions, attempts, submitted answers, and graded
  results. Attempts and graded results are educational history and must not
  be destroyed silently by quiz deletion.
- **Required future design:** define an explicit retention policy and data
  model before implementing deletion. Options include a soft-delete/archive
  field on quizzes, with quiz listing, retrieval, and attempt creation
  excluding archived rows while preserving attempt history, or decoupling
  attempts from live quizzes with immutable snapshots and nullable/snapshot
  references. The design must define historical attempt access, ownership,
  retention, purge, and restore rules. No destructive quiz deletion endpoint
  is supported until then.

#### `POST /api/v1/quizzes/{quiz_id}/attempts`

- **Purpose/auth:** start a server-tracked attempt; bearer required.
- **Path:** `quiz_id` UUID.
- **Request JSON:** `{}`.
- **201 response:**

```json
{"data": {"id": "0cb4496e-dc44-40ed-9b51-88a94dbed72c", "quiz_id": "ea4c3ae7-e68a-42db-a176-6ed6bbb32f94", "status": "in_progress", "started_at": "2026-12-24T10:25:00Z", "question_count": 5}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `409 quiz_unavailable`; `500 internal_error`.

#### `GET /api/v1/quizzes/{quiz_id}/attempts`

- **Purpose/auth:** list caller's attempts for an owned quiz; bearer required.
- **Path:** `quiz_id` UUID. **Query:** `limit`, `offset`.
- **Request JSON:** none.
- **200 response:** paginated attempt summaries with `id`, `quiz_id`,
  `status`, `score`, `correct_count`, `question_count`, `started_at`,
  `submitted_at`. `score` is earned points, not a percentage. This GET endpoint
  is read-only and never grades or modifies attempts.
- **Example response:**

```json
{"data": {"items": [{"id": "0cb4496e-dc44-40ed-9b51-88a94dbed72c", "quiz_id": "ea4c3ae7-e68a-42db-a176-6ed6bbb32f94", "status": "submitted", "score": 4.0, "correct_count": 4, "question_count": 5, "started_at": "2026-12-24T10:25:00Z", "submitted_at": "2026-12-24T10:30:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `422 validation_error`; `500 internal_error`.

#### `GET /api/v1/quiz-attempts/{attempt_id}`

- **Purpose/auth:** retrieve caller's attempt and results if submitted; bearer required.
- **Path:** `attempt_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **200 response:** same attempt summary plus submitted answers. Before
  submission, `answers` is empty and score, correct count, correctness,
  points, and explanations are null. Active attempts and submitted ungraded
  legacy attempts never expose explanations. After grading, each answer includes
  `is_correct`, `points_awarded`, and the stored `explanation`; `score` is
  earned points and `correct_count` is the number correct. This GET endpoint is
  strictly read-only and never grades or modifies attempts. A legacy submitted
  attempt with null grading fields returns null score, correct count,
  correctness, points, and explanations until an identical resubmission
  recovers grading through POST. `correct_answer` is never exposed.
- **Example response:**

```json
{"data": {"id": "0cb4496e-dc44-40ed-9b51-88a94dbed72c", "quiz_id": "ea4c3ae7-e68a-42db-a176-6ed6bbb32f94", "status": "submitted", "score": 4.0, "correct_count": 4, "question_count": 5, "started_at": "2026-12-24T10:25:00Z", "submitted_at": "2026-12-24T10:30:00Z", "answers": [{"question_id": "9e46f9f8-5147-4861-8aca-07fe9f448d9f", "answer": "Cell membrane", "is_correct": true, "points_awarded": 1.0, "explanation": "The cell membrane controls what enters and leaves the cell."}]}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `500 internal_error`.

#### `POST /api/v1/quiz-attempts/{attempt_id}/submit`

- **Purpose/auth:** submit answers, grade them on the server, and close the
  attempt; bearer required. Answer persistence, correctness evaluation,
  points assignment, final score, and submission state commit in one
  transaction.
- **Path:** `attempt_id` UUID.
- **Request JSON:**

```json
{"answers": [{"question_id": "9e46f9f8-5147-4861-8aca-07fe9f448d9f", "answer": "Cell membrane"}]}
```

- **200 response:** the graded attempt summary and safe student feedback.
  Each answer includes `is_correct`, `points_awarded`, and the stored
  `explanation`. `score` is earned points (0 to `question_count`), not a
  percentage; `correct_count` is the number correct. `correct_answer` is never
  exposed.

```json
{"data": {"id": "0cb4496e-dc44-40ed-9b51-88a94dbed72c", "quiz_id": "ea4c3ae7-e68a-42db-a176-6ed6bbb32f94", "status": "submitted", "score": 4.0, "correct_count": 4, "question_count": 5, "started_at": "2026-12-24T10:25:00Z", "submitted_at": "2026-12-24T10:30:00Z", "answers": [{"question_id": "9e46f9f8-5147-4861-8aca-07fe9f448d9f", "answer": "Cell membrane", "is_correct": true, "points_awarded": 1.0, "explanation": "The cell membrane controls what enters and leaves the cell."}]}}
```

Repeating an identical submission returns the same graded result without
overwriting an already graded result. A previously submitted attempt with null
scores is safely graded on an identical resubmission through this explicit
POST workflow when its stored answer set is complete and valid. The original
`submitted_at` is preserved. A different resubmission returns conflict.
- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `409 attempt_already_submitted`; `422 validation_error` for unknown,
  duplicate, missing-required, or malformed answers; `500 internal_error`.
  Client score, correctness, points, or answer-key fields are rejected.

## 9. Flashcards

#### `POST /api/v1/lectures/{lecture_id}/flashcards/generate`

- **Purpose/auth:** generate cards from an owned lecture transcript; bearer required.
- **Path:** `lecture_id` UUID.
- **Request JSON:** `{"count": 10}`. `count` is optional, defaults to 10, and must be an integer from 1 to 20. Unknown fields are rejected.
- **201 response:** `data.items` contains the newly generated cards:

```json
{"data": {"items": [{"id": "2dd46221-2afc-4612-9f7a-f1e2c32fa98e", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "front": "What is a cell?", "back": "The basic unit of life.", "due_at": "2026-12-24T11:00:00Z", "source_refs": [{"start_seconds": 0.0, "end_seconds": 2.0}]}]}}
```

- Card fields are `id`, `lecture_id`, `front`, `back`, `due_at`, and `source_refs`. Responses do not expose `user_id`, scheduling internals such as `ease_factor` or `interval_days`, or review records.
- **Errors/statuses:** `401 authentication_required`; `404 not_found` for a missing or unowned lecture; `409 source_not_ready` for an unready lecture or stale/missing transcript; `422 validation_error` for invalid request input; `429 rate_limited`; `502 provider_invalid_response`; `503 provider_unavailable`; `504 provider_timeout`; `500 internal_error`. Generation is synchronous and bounded in the MVP; it does not create an untracked job.

#### `GET /api/v1/flashcards`

- **Purpose/auth:** list caller-owned cards; bearer required.
- **Query:** optional `lecture_id` UUID, `due_before` timezone-aware UTC timestamp, `limit` (default 20, range 1–100), and `offset` (default 0, minimum 0).
- **Request JSON:** none.
- **200 response:** paginated card objects with `id`, `lecture_id`, `front`, `back`, `due_at`, and `source_refs`. When `due_before` is supplied, only caller-owned cards with `due_at <= due_before` (inclusive) are returned. `due_before` must be timezone-aware; naive or malformed timestamps return `422 validation_error`. `limit` and `offset` must be in range; unknown or invalid filters return `422 validation_error`. Results are ordered by `created_at` descending, then `id` ascending, so pagination is stable. The endpoint never changes flashcard schedules or review history.
- **Example response:**

```json
{"data": {"items": [{"id": "2dd46221-2afc-4612-9f7a-f1e2c32fa98e", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "front": "What is a cell?", "back": "The basic unit of life.", "due_at": "2026-12-25T10:00:00Z", "source_refs": [{"start_seconds": 0.0, "end_seconds": 2.0}]}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for an unowned lecture filter; `422 validation_error`; `500 internal_error`.

#### `GET /api/v1/flashcards/progress/summary`

- **Purpose/auth:** return caller-owned flashcard progress counts; bearer required.
- **Path/query/body:** none. The static path is matched before `/api/v1/flashcards/{flashcard_id}`.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"total_flashcards": 12, "due_flashcards": 3, "upcoming_flashcards": 9, "total_reviews": 40, "reviews_today": 5, "reviewed_flashcards": 8}}
```

- **Definitions (all values count only the authenticated user's data, including only reviews on owned cards):** `total_flashcards` is all owned cards. `due_flashcards` counts cards with `due_at <= now` (current UTC timestamp). `upcoming_flashcards` counts cards with `due_at > now`. `total_reviews` is all owned-card reviews. `reviews_today` counts reviews with `reviewed_at` in the current UTC calendar day, from `00:00:00Z` inclusive to the next `00:00:00Z` exclusive. `reviewed_flashcards` counts distinct owned cards with at least one review. No mastery percentages or streaks are returned. The endpoint never changes schedules or review history.
- **Errors/statuses:** `401 authentication_required`; `500 internal_error`.

#### `GET /api/v1/flashcards/{flashcard_id}`

- **Purpose/auth:** retrieve one caller-owned card; bearer required.
- **Path:** `flashcard_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"id": "2dd46221-2afc-4612-9f7a-f1e2c32fa98e", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "front": "What is a cell?", "back": "The basic unit of life.", "due_at": "2026-12-25T10:00:00Z", "source_refs": [{"start_seconds": 0.0, "end_seconds": 2.0}]}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`; `500 internal_error`.

#### `GET /api/v1/flashcards/{flashcard_id}/reviews`

- **Purpose/auth:** list the review history of one caller-owned card, newest first; bearer required. Returns `404 not_found` for an unknown or unowned card.
- **Path:** `flashcard_id` UUID.
- **Query:** optional `limit` (default 20, range 1–100) and `offset` (default 0, minimum 0).
- **Request JSON:** none.
- **200 response:** paginated review history ordered by `reviewed_at` descending, then `review_id` descending for stable pagination. Each item has `rating`, `reviewed_at`, `interval_days_after`, and `due_at_after` (UTC timestamps). Responses never expose `user_id`, `idempotency_key`, `review_id`, or `flashcard_id` inside items.
- **Example response:**

```json
{"data": {"items": [{"rating": "good", "reviewed_at": "2026-12-24T10:40:00Z", "interval_days_after": 1, "due_at_after": "2026-12-25T10:40:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`; `422 validation_error` for invalid `limit`, `offset`, or `flashcard_id`; `500 internal_error`. The endpoint is read-only and never changes schedules or review history.

#### `POST /api/v1/flashcards/{flashcard_id}/reviews`

- **Purpose/auth:** record a caller-owned flashcard review, update its spaced-repetition schedule, and return the next due date; bearer required.
- **Path:** `flashcard_id` UUID.
- **Header:** required UUID `Idempotency-Key`. Replaying the same key with the same flashcard and rating returns the original result without changing the schedule. Reusing the key with a different rating or a different flashcard returns `409 idempotency_key_reused`.
- **Request JSON:** `{"rating": "good"}`. Allowed values are `again`, `hard`, `good`, and `easy`. Unknown fields are rejected. Ratings map to SM-2 quality values: `again` = 0 (failed recall), `hard` = 3, `good` = 4, and `easy` = 5.
- **201 response:**

```json
{"data": {"review_id": "70e6f4a8-f0e9-4ee9-88ae-f015cf4881ac", "flashcard_id": "2dd46221-2afc-4612-9f7a-f1e2c32fa98e", "rating": "good", "reviewed_at": "2026-12-24T10:40:00Z", "due_at": "2026-12-25T10:40:00Z", "interval_days": 1}}
```

- **Scheduling:** quality below 3 resets the consecutive successful repetition sequence and schedules the next review after 1 day. The first successful repetition schedules 1 day, the second schedules 6 days, and later successful repetitions use the previous interval multiplied by the current ease factor, rounded half up to a whole day. The ease factor uses the SM-2 adjustment formula and never goes below 1.30, with 2 decimal places. Timestamps are UTC.
- The response does not include `ease_factor`, repetition counts, `user_id`, or the internal idempotency key.
- **Errors/statuses:** `401 authentication_required`; `404 not_found`; `409 idempotency_key_reused`; `422 validation_error` for an invalid rating, missing/malformed `Idempotency-Key`, or unknown fields; `500 internal_error`.

## 10. Learning progress and revision planner

Phase 13.2 implements `POST /api/v1/learning/gaps/detect` and
`GET /api/v1/learning/gaps` below. Detection is deterministic and rule-based:
it uses submitted, server-graded quiz answers and flashcard review history,
with no AI calls or external services. The schema stores no topic taxonomy, so
each owned lecture currently acts as one lecture-level topic proxy
(`topic_key` is `lecture:<lecture UUID hex>` and `topic_name` is the lecture
title), not an individual concept. Phase 14.2 implements `POST /api/v1/revision/plans/generate`,
`GET /api/v1/revision/plans`, `GET /api/v1/revision/plans/{plan_id}`, and
`PATCH /api/v1/revision/tasks/{task_id}` below. The
`/api/v1/learning/progress` and `/api/v1/learning/topics` entries and the
older `/api/v1/revision-plans` and `/api/v1/revision-tasks` entries later in
this section remain proposed.

All learning gap endpoints require `Authorization: Bearer <access_token>`.
Missing and unowned subject or lecture filters both return `404 not_found`.
Responses never include `user_id`, `scope_key`, database row IDs, or other
internal fields.

A learning gap item has these fields: `topic_key`, `topic_name`, `subject_id`,
`mastery_score` (0 to 1), `classification` (`weak`, `developing`, `strong`, or
`insufficient_evidence`), `evidence_count`, `quiz_evidence_count`,
`flashcard_evidence_count`, `weak_reason`, and `last_assessed_at`.
Detection responses include the split quiz and flashcard evidence counts
(null when that signal has no evidence). `GET /api/v1/learning/gaps` returns
`null` for both split counts because `TopicPerformance` stores only the total
`evidence_count`. `subject_id` may be `null` only for account-wide rows not
created by the lecture-scoped detector. Timestamps are UTC.

#### `POST /api/v1/learning/gaps/detect`

- **Purpose/auth:** recalculate learning gaps for the authenticated user from
existing quiz and flashcard evidence, upsert `TopicPerformance` rows in one
transaction, and return the newly calculated results; bearer required. This is
rule-based, not machine learning. Existing `TopicPerformance` rows are updated
instead of duplicated.
- **Path/query:** none.
- **Request JSON:** optional; omit it, send `{}`, or send:

```json
{"subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d"}
```

Both fields are optional UUID filters. Omit them to detect across all owned
lectures. Unknown fields, including owner IDs, are rejected. Filters are
validated against the authenticated user by the detector; a missing, unowned,
or mismatched subject/lecture filter returns `404 not_found`.
- **200 response:** an object with `items`, ordered deterministically. Empty
learning history returns an empty `items` array.

```json
{"data": {"items": [{"topic_key": "lecture:627b3195ec094c7a8dcb899422968b6d", "topic_name": "Cell structure", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "mastery_score": 1.0, "classification": "strong", "evidence_count": 3, "quiz_evidence_count": 2, "flashcard_evidence_count": 1, "weak_reason": null, "last_assessed_at": "2026-12-24T10:45:00Z"}]}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for a
missing, unowned, or mismatched subject or lecture filter; `422 validation_error`
for invalid UUIDs, unknown fields, or malformed JSON; `500 internal_error` for
persistence failures. Error responses never include database details or
another user's data.

#### `GET /api/v1/learning/gaps`

- **Purpose/auth:** read persisted `TopicPerformance` rows for the authenticated
user only; bearer required. This endpoint is strictly read-only: it never runs
detection, scores evidence, or modifies records.
- **Path:** none.
- **Query:** optional `subject_id` UUID, optional `classification` (`weak`,
`developing`, `strong`, or `insufficient_evidence`), `limit` (default 20,
range 1-100), and `offset` (default 0, minimum 0). Results are always filtered
by the authenticated user's ID. A missing or unowned `subject_id` filter
returns `404 not_found`. Unknown query parameters are ignored under the
contract-wide rule that clients must not rely on ignored fields; no query can
select another user's rows.
- **Request JSON:** none.
- **Ordering:** `mastery_score` ascending (lowest mastery first), then
`topic_key` ascending, then `scope_key` ascending, then row ID ascending, so
pagination is deterministic. `topic_name` is the current owned lecture title
for `lecture:` keys, or the stored `topic_key` when no owned lecture matches
(for example, legacy or non-lecture keys).
- **200 response:** paginated learning gap items. `quiz_evidence_count` and
`flashcard_evidence_count` are `null` on this endpoint.

```json
{"data": {"items": [{"topic_key": "lecture:627b3195ec094c7a8dcb899422968b6d", "topic_name": "Cell structure", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "mastery_score": 0.4, "classification": "weak", "evidence_count": 5, "quiz_evidence_count": null, "flashcard_evidence_count": null, "weak_reason": "low_quiz_accuracy", "last_assessed_at": "2026-12-24T10:45:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for a
missing or unowned `subject_id`; `422 validation_error` for invalid
`subject_id`, `classification`, `limit`, or `offset`; `500 internal_error`.

### Revision planner endpoints (implemented)

All revision planner endpoints require
`Authorization: Bearer <access_token>`. Plans and tasks are always scoped to
the authenticated user; missing and unowned resources both return
`404 not_found`. Responses never include `user_id` or internal database-only
fields. Priority is computed from stored task type using the Phase 14.1
planner rules, not stored or supplied by clients.

Planning is rule-based and does not run learning-gap detection. Weak topics
create high-priority `review_weak_topic` tasks and developing topics create
normal-priority `review_developing_topic` tasks on the current local date;
strong and insufficient-evidence topics create no task. Owned flashcards due
before the horizon end are grouped into one task per lecture: overdue cards
create a high-priority `review_flashcards_overdue` task on the current local
date, and other due cards create a normal-priority
`review_flashcards_upcoming` task on the earliest local due date. The default
horizon is 7 days, range 1-30, and dates use the user's stored IANA timezone
(UTC fallback). Existing active plans are reused only when owner, subject
scope, start date, and end date match; existing generated tasks are matched by
stable source foreign keys and are never updated or deleted, so completion
and user edits are preserved. Sequential calls are idempotent; the schema has
no unique source constraint, so concurrent generation could race.

A plan object has `id`, `subject_id`, `title`, `start_date`, `end_date`,
`target_date`, `status` (`active`, `completed`, `archived`), `total_tasks`,
`pending_tasks`, `completed_tasks`, `created_at`, and `updated_at`. A task
object has `id`, `title`, `task_type`, `priority` (`high` or `normal`),
`description`, `scheduled_for`, `status` (`pending`, `completed`, `skipped`),
`position`, `completed_at`, `lecture_id`, `lecture_title`, and `topic_key`.
Timestamps are UTC.

#### `POST /api/v1/revision/plans/generate`

- **Purpose/auth:** generate or reuse an active revision plan from persisted
topic performance and flashcard schedules; bearer required. This never runs
learning-gap detection and implements no scheduling in the route. Repeated
requests reuse the active plan and existing tasks according to the planner
idempotency rules.
- **Path/query:** none.
- **Request JSON:** optional; omit it, send `{}`, or send:

```json
{"subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "horizon_days": 7}
```

`subject_id` and `lecture_id` are optional UUID filters. `horizon_days`
defaults to 7 and must be an integer from 1 to 30. Unknown fields, including
owner IDs, are rejected. Missing, unowned, or mismatched filters return
`404 not_found`.
- **200 response:** the plan detail plus `created_tasks`, the number of tasks
newly added by this request. Empty learning history returns a valid plan with
an empty `tasks` array and zero counts.

```json
{"data": {"id": "a10e5531-2776-4cde-9421-fd0c74dcc931", "subject_id": null, "title": "Revision plan (2026-12-27 to 2027-01-02)", "start_date": "2026-12-27", "end_date": "2027-01-02", "target_date": null, "status": "active", "total_tasks": 1, "pending_tasks": 1, "completed_tasks": 0, "created_tasks": 1, "created_at": "2026-12-27T10:00:00Z", "updated_at": "2026-12-27T10:00:00Z", "tasks": [{"id": "80475370-0024-47b6-a52b-297410b808a7", "title": "Review weak topic: Cell structure", "task_type": "review_weak_topic", "priority": "high", "description": "Revise this lecture because its stored topic mastery is weak.", "scheduled_for": "2026-12-27", "status": "pending", "position": 0, "completed_at": null, "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "lecture_title": "Cell structure", "topic_key": "lecture:627b3195ec094c7a8dcb899422968b6d"}]}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for a
missing, unowned, or mismatched subject or lecture filter;
`422 validation_error` for invalid UUIDs, horizon, unknown fields, or
malformed JSON; `500 internal_error` for persistence failures.

#### `GET /api/v1/revision/plans`

- **Purpose/auth:** list caller-owned plans; bearer required. Strictly
read-only: never generates a plan or runs learning-gap detection.
- **Path:** none.
- **Query:** optional `status` (`active`, `completed`, `archived`), optional
`subject_id` UUID, `limit` (default 20, range 1-100), and `offset` (default 0,
minimum 0). An unowned or missing `subject_id` filter returns `404 not_found`.
- **Ordering:** `updated_at` descending, then `id` descending, for stable
pagination. Each item has the plan summary fields including task counts and
no task array.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"items": [{"id": "a10e5531-2776-4cde-9421-fd0c74dcc931", "subject_id": null, "title": "Revision plan (2026-12-27 to 2027-01-02)", "start_date": "2026-12-27", "end_date": "2027-01-02", "target_date": null, "status": "active", "total_tasks": 1, "pending_tasks": 1, "completed_tasks": 0, "created_at": "2026-12-27T10:00:00Z", "updated_at": "2026-12-27T10:00:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for a
missing or unowned `subject_id`; `422 validation_error` for invalid `status`,
`subject_id`, `limit`, or `offset`; `500 internal_error`.

#### `GET /api/v1/revision/plans/{plan_id}`

- **Purpose/auth:** retrieve one owned plan and its tasks; bearer required.
Unowned and missing plans both return `404 not_found`. Strictly read-only.
- **Path:** `plan_id` UUID. **Query/body:** none except the path ID.
- **Ordering:** tasks are ordered by `position` ascending, then task `id`
ascending. A plan with no tasks returns `"tasks": []`. The response uses the
plan detail fields and includes all safe task fields. Task priority and
description are computed from the planner rules and stored task type.
- **Request JSON:** none.
- **200 response:** same plan detail shape without `created_tasks`.
- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
`422 validation_error` for malformed `plan_id`; `500 internal_error`.

#### `PATCH /api/v1/revision/tasks/{task_id}`

- **Purpose/auth:** update completion status of an owned task; bearer
required. Ownership is checked through
`RevisionTask -> RevisionPlan -> RevisionPlan.user_id`. Missing and unowned
tasks both return `404 not_found`.
- **Path:** `task_id` UUID.
- **Request JSON:** only `status` is accepted. Unknown fields are rejected.

```json
{"status": "completed"}
```

Allowed values are `pending`, `completed`, and `skipped`. Clients cannot
change title, priority, task type, schedule, position, lecture/topic links,
plan fields, or ownership.
- **Status behaviour:** changing to `completed` sets `completed_at` to the
current UTC timestamp. Changing to `pending` or `skipped` clears
`completed_at`. Repeating `completed` on an already completed task keeps the
existing `completed_at`. Repeating the same status is safe and does not
change other task fields; title, schedule, position, task type, source links,
and plan fields are never modified by this endpoint.
- **200 response:**

```json
{"data": {"id": "80475370-0024-47b6-a52b-297410b808a7", "title": "Review weak topic: Cell structure", "task_type": "review_weak_topic", "priority": "high", "description": "Revise this lecture because its stored topic mastery is weak.", "scheduled_for": "2026-12-27", "status": "completed", "position": 0, "completed_at": "2026-12-27T11:00:00Z", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d", "lecture_title": "Cell structure", "topic_key": "lecture:627b3195ec094c7a8dcb899422968b6d"}}
```

- **Transactions and errors:** the update uses one transaction, row locking
where supported by the database (MySQL row locking semantics are not verified
in SQLite tests), and rolls back on persistence failure. Errors:
`401 authentication_required`; `404 not_found`; `422 validation_error` for
invalid status or unknown fields; `500 internal_error` with a safe generic
message.

#### `GET /api/v1/learning/progress`

- **Purpose/auth:** return caller's learning summary; bearer required.
- **Query:** optional `subject_id`, `from`, `to` (UTC instants, inclusive start,
  exclusive end).
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"period": {"from": "2026-12-01T00:00:00Z", "to": "2027-01-01T00:00:00Z"}, "quiz_attempts": 4, "average_score": 78.5, "flashcards_reviewed": 23, "lectures_ready": 3, "weak_topics": [{"topic_key": "cell_membrane", "mastery_score": 0.42, "evidence_count": 5}]}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for
  unowned subject; `422 validation_error`; `500 internal_error`.

#### `GET /api/v1/learning/topics`

- **Purpose/auth:** list topic mastery/weak-topic signals; bearer required.
- **Query:** optional `subject_id`, `weak_only` (default false),
  `limit`, `offset`.
- **Request JSON:** none.
- **200 response:** pagination of `{topic_key, subject_id, mastery_score,
  evidence_count, weak_reason, last_assessed_at}`. `mastery_score` and
  `weak_reason` come from configurable, transparent rules; this API does not
  claim machine-learning weakness detection.
- **Example response:**

```json
{"data": {"items": [{"topic_key": "cell_membrane", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "mastery_score": 0.42, "evidence_count": 5, "weak_reason": "low_recent_quiz_score", "last_assessed_at": "2026-12-24T10:45:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for
  unowned subject; `422 validation_error`; `500 internal_error`.

#### `GET /api/v1/revision-plans`

- **Purpose/auth:** list caller's plans; bearer required.
- **Query:** `limit`, `offset`, optional `status` and `subject_id`.
- **Request JSON:** none.
- **200 response:** pagination of `{id,title,start_date,end_date,target_date,
  status,created_at}`.
- **Example response:**

```json
{"data": {"items": [{"id": "a10e5531-2776-4cde-9421-fd0c74dcc931", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "title": "Biology review", "start_date": "2026-12-24", "end_date": "2026-12-31", "target_date": null, "status": "active", "created_at": "2026-12-24T10:50:00Z"}], "pagination": {"limit": 20, "offset": 0, "total": 1}}}
```

- **Errors/statuses:** `401 authentication_required`; `422 validation_error`;
  `500 internal_error`.

#### `POST /api/v1/revision-plans`

- **Purpose/auth:** create a plan and initial schedule from caller's weak topics;
  bearer required.
- **Path/query:** none. `subject_id` is optional; when omitted, planning uses
  all of the caller's subjects.
- **Request JSON:**

```json
{"title": "Biology review", "start_date": "2026-12-24", "end_date": "2026-12-31", "target_date": null, "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "available_minutes_per_day": 30}
```

- **201 response:** `data` contains the plan object and `tasks` array. If
  `subject_id` was omitted, its response value is `null`:

```json
{"data": {"id": "a10e5531-2776-4cde-9421-fd0c74dcc931", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "title": "Biology review", "start_date": "2026-12-24", "end_date": "2026-12-31", "target_date": null, "status": "active", "tasks": [{"id": "80475370-0024-47b6-a52b-297410b808a7", "title": "Review cell membrane notes", "task_type": "review_notes", "scheduled_for": "2026-12-24", "status": "pending", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d"}]}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found` for
  unowned subject; `409 active_plan_exists` only if that policy is approved;
  `422 validation_error`; `500 internal_error`.

#### `GET /api/v1/revision-plans/{plan_id}`

- **Purpose/auth:** retrieve owned plan and tasks; bearer required.
- **Path:** `plan_id` UUID. **Query/body:** none.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"id": "a10e5531-2776-4cde-9421-fd0c74dcc931", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "title": "Biology review", "start_date": "2026-12-24", "end_date": "2026-12-31", "target_date": null, "status": "active", "tasks": [{"id": "80475370-0024-47b6-a52b-297410b808a7", "title": "Review cell membrane notes", "task_type": "review_notes", "scheduled_for": "2026-12-24", "status": "pending", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d"}]}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `500 internal_error`.

#### `PATCH /api/v1/revision-plans/{plan_id}`

- **Purpose/auth:** update plan metadata/status; bearer required.
- **Path:** `plan_id` UUID.
- **Request JSON:**

```json
{"title": "Biology final review", "status": "active"}
```

- **200 response:**

```json
{"data": {"id": "a10e5531-2776-4cde-9421-fd0c74dcc931", "subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "title": "Biology final review", "start_date": "2026-12-24", "end_date": "2026-12-31", "target_date": null, "status": "active", "tasks": [{"id": "80475370-0024-47b6-a52b-297410b808a7", "title": "Review cell membrane notes", "task_type": "review_notes", "scheduled_for": "2026-12-24", "status": "pending", "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d"}]}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `409 plan_not_editable`; `422 validation_error`; `500 internal_error`.

#### `PATCH /api/v1/revision-tasks/{task_id}`

- **Purpose/auth:** complete, skip, or reschedule an owned task; bearer required.
- **Path:** `task_id` UUID.
- **Request JSON:**

```json
{"status": "completed", "scheduled_for": "2026-12-24"}
```

- **200 response:**

```json
{"data": {"id": "80475370-0024-47b6-a52b-297410b808a7", "revision_plan_id": "a10e5531-2776-4cde-9421-fd0c74dcc931", "title": "Review cell membrane notes", "task_type": "review_notes", "scheduled_for": "2026-12-24", "status": "completed", "completed_at": "2026-12-24T11:00:00Z"}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `409 plan_not_editable`; `422 validation_error`; `500 internal_error`.

## 11. Analytics

Phase 15.2 implements `GET /api/v1/analytics/overview` below. The
`GET /api/v1/analytics/subjects/{subject_id}` entry at the end of this section
remains proposed.

### `GET /api/v1/analytics/overview` (implemented)

- **Purpose/auth:** return caller-owned learning analytics for the dashboard;
  `Authorization: Bearer <access_token>` required. The route delegates to the
  existing read-only analytics service and performs no calculations, gap
  detection, revision-plan generation, database writes, caching, or external
  provider calls. Every source query is scoped to the authenticated user.
- **Path/query:** no path parameter. Query parameters:
  - `period_days`: `7`, `30`, or `90`; default `30`. Other values and malformed
    values return `422 validation_error`.
  - `subject_id`: optional owned subject UUID. The service validates ownership;
    a missing or unowned subject returns `404 not_found` with the same safe
    message, so another user's subject existence is not revealed. A malformed
    UUID returns `422 validation_error`. When supplied, overall metrics,
    learning-gap counts, subject breakdown, and timeline are filtered to that
    subject.
- **Request JSON:** none.
- **200 response envelope:** a top-level `data` object with `period`,
  `overall`, `learning_gaps`, `subjects`, and `activity_timeline`. Responses
  never expose `user_id`, credentials, provider details, raw question text, or
  raw flashcard content. Only `subject_id` is included as a subject identifier.

```json
{"data": {"period": {"period_days": 30, "start_date": "2026-11-28", "end_date": "2026-12-27", "start_at": "2026-11-28T00:00:00Z", "end_at": "2026-12-28T00:00:00Z", "timezone": "Asia/Kolkata", "timezone_fallback": false}, "overall": {"quizzes": {"submitted_attempts": 1, "graded_questions": 1, "correct_answers": 1, "accuracy_percentage": 100.0, "average_quiz_percentage": 100.0}, "flashcards": {"total_reviews": 1, "rating_counts": {"again": 0, "hard": 0, "good": 1, "easy": 0}, "distinct_reviewed_flashcards": 1, "due_flashcards": 1, "overdue_flashcards": 1}, "revision": {"total_tasks": 2, "completed_tasks": 1, "pending_tasks": 1, "skipped_tasks": 0, "completion_percentage": 50.0}}, "learning_gaps": {"weak": 1, "developing": 0, "strong": 0, "insufficient_evidence": 0, "total_topics": 1}, "subjects": [{"subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "subject_name": "Biology", "quizzes": {"submitted_attempts": 1, "graded_questions": 1, "correct_answers": 1, "accuracy_percentage": 100.0, "average_quiz_percentage": 100.0}, "flashcards": {"total_reviews": 1, "rating_counts": {"again": 0, "hard": 0, "good": 1, "easy": 0}, "distinct_reviewed_flashcards": 1, "due_flashcards": 1, "overdue_flashcards": 1}, "revision": {"total_tasks": 2, "completed_tasks": 1, "pending_tasks": 1, "skipped_tasks": 0, "completion_percentage": 50.0}, "learning_gaps": {"weak": 1, "developing": 0, "strong": 0, "insufficient_evidence": 0, "total_topics": 1}}], "activity_timeline": [{"activity_date": "2026-11-28", "quiz_attempts": 0, "flashcard_reviews": 0, "completed_revision_tasks": 0, "total_events": 0}, {"activity_date": "2026-12-27", "quiz_attempts": 1, "flashcard_reviews": 1, "completed_revision_tasks": 1, "total_events": 3}]}}
```

The example timeline is shortened to two entries; real responses include one
bucket for every local date in the selected period.

- **Fields and metric behaviour:**
  - `period.period_days`, `start_date`, and `end_date` describe inclusive local
    calendar days ending on the current date in the user's stored IANA timezone.
    `start_at` and `end_at` are the corresponding UTC bounds, with `end_at`
    exclusive. `timezone` is the effective timezone. Invalid or empty stored
    timezones fall back to `UTC` and set `timezone_fallback: true`. Only 7, 30,
    and 90 day periods are supported; all-time is not available.
  - `overall.quizzes`: `submitted_attempts` counts owned submitted attempts with
    non-null `submitted_at` in the period; expired and in-progress attempts do
    not count. `graded_questions` counts non-null `QuizAnswer.is_correct` values
    on those attempts; `correct_answers` counts true values;
    `accuracy_percentage = correct_answers / graded_questions * 100`.
    `average_quiz_percentage` averages `score / question_count * 100` over
    submitted attempts with non-null `score` and positive `question_count`.
    Accuracy and average are `null` when no valid denominator exists.
  - `overall.flashcards`: `total_reviews` and the actual rating counts in
    `rating_counts` (`again`, `hard`, `good`, `easy`) cover owned reviews on
    owned flashcards in the period. `distinct_reviewed_flashcards` counts
    distinct reviewed cards in the period. `due_flashcards` counts owned cards
    with `due_at <= now`; `overdue_flashcards` counts owned cards due before the
    start of the current local day. Due counts are current snapshots, not
    period-limited. Absent rating counts are `0`.
  - `overall.revision`: current counts across owned plan tasks (`total_tasks`,
    `completed_tasks`, `pending_tasks`, `skipped_tasks`);
    `completion_percentage = completed_tasks / total_tasks * 100`. These counts
    are not period-limited. Completion is `null` when there are no tasks, not
    `0`.
  - `learning_gaps`: counts of stored owned `TopicPerformance` rows classified
    with existing thresholds: `weak`, `developing`, `strong`,
    `insufficient_evidence`, and `total_topics`. Analytics never runs gap
    detection or changes stored rows. Counts are `0` when no records exist; this
    is a count, not a performance score.
  - `subjects`: owned subjects ordered by name ascending, then subject ID
    ascending. Each entry contains `subject_id`, `subject_name`, and the same
    quiz, flashcard, revision, and learning-gap structures. Subject attribution
    uses reliable owned links: lecture links for quizzes/cards, owned plan
    subject for tasks, and owned subject for topic rows. Unattributed records
    remain in overall owner totals where applicable but are not assigned to a
    subject. An owned subject with no activity is included with zero counts and
    `null` percentages.
  - `activity_timeline`: one deterministic entry per local date in the period,
    ascending, including zero-event days. `activity_date` is a local date;
    `quiz_attempts`, `flashcard_reviews`, and `completed_revision_tasks` count
    owned events inside the UTC period bounds and bucket them on the effective
    timezone's local date; `total_events` is their sum. Pending and skipped tasks
    and tasks without `completed_at` are not counted.
  - Empty datasets return a valid response with zero counts, `null` percentage
    metrics where no denominator exists, `subjects: []` or empty subject rows,
    and zero-event timeline days.
- **Errors/statuses:** `401 authentication_required`; `404 not_found` for a
  missing or unowned `subject_id`; `422 validation_error` for unsupported or
  malformed `period_days` or malformed `subject_id`; `500 internal_error` with a
  safe generic message for analytics persistence failures. Unexpected failures
  are not swallowed or replaced with fake analytics. SQL errors, stack traces,
  user IDs, and database details are never exposed.
- **Limitations:** quiz attempts and flashcard reviews are period-limited,
  while revision progress, gap distribution, and due/overdue counts are current
  snapshots. Timeline bucketing reads period event timestamps into the service
  to preserve IANA timezone correctness. There are no attendance, study-time,
  lecture-view, or AI-usage metrics. No caching is used, so responses cannot
  leak owner data across users.

### `GET /api/v1/analytics/subjects/{subject_id}` (proposed)

- **Purpose/auth:** aggregate learning activity for one owned subject; bearer required.
- **Path:** `subject_id` UUID. **Query:** optional `from`, `to`.
- **Request JSON:** none.
- **200 response:**

```json
{"data": {"subject_id": "61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3", "lectures_count": 4, "ready_lectures_count": 3, "quiz_attempts": 6, "average_quiz_score": 72.0, "flashcard_reviews": 42, "topics": [{"topic_key": "cell_membrane", "mastery_score": 0.42, "evidence_count": 5}]}}
```

- **Errors/statuses:** `401 authentication_required`; `404 not_found`;
  `422 validation_error`; `500 internal_error`.

## 12. Error/status reference and client behavior

| HTTP | Stable code | Client behavior |
|---|---|---|
| 400 | `bad_request` | Correct request format; do not retry unchanged. |
| 401 | `authentication_required`, `invalid_token`, `invalid_credentials`, `invalid_refresh_session` | Attempt refresh once where appropriate; otherwise sign in. |
| 403 | `forbidden`, `csrf_failed` | Do not retry without permission/CSRF correction. |
| 404 | `not_found` | Treat resource as unavailable; includes not-owned resources. |
| 409 | operation-specific conflict | Refresh state or ask user to resolve; do not blindly retry. |
| 413 | `payload_too_large`, `audio_duration_limit_exceeded` | Ask user to select smaller/shorter audio. |
| 415 | `unsupported_media_type` | Ask user to choose supported audio type. |
| 422 | `validation_error`, `extension_content_type_mismatch` | Display field-level details and ask the student to check the selected audio file. |
| 429 | `rate_limited`, `quota_exceeded` | Respect `Retry-After` if present; back off or show quota reset time. |
| 502 | `provider_invalid_response` | Do not display malformed model output; report the request ID. |
| 500 | `internal_error` | Show request ID; retry only idempotent operations. |
| 503/504 | provider/storage availability error | Show processing state; retry only as documented. |

Error codes are stable API values; messages may become more descriptive.
`Retry-After` is seconds when applicable. Pagination, auth, and ownership rules
apply uniformly to every resource, including resources returned by AI workflows.

## 13. Human approval required before release

Confirm email verification/reset flows, brute-force/rate-limit policy, exact
production cookie domain/SameSite/CSRF deployment, CORS origins, production
maximum audio duration (the supported extension/MIME pairs, 100 MB size limit,
and retain-until-lecture-deletion policy are approved), rate limits,
non-audio/account/provider retention, provider error
semantics, usage quotas, and whether generated resources are editable. Until
configured, examples are contract proposals, not evidence that these services
or limits are live.