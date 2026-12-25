# ClassSathi Architecture

## 1. System overview

ClassSathi is a modular monolith with a separate worker process, not a
microservice system. The frontend calls a versioned FastAPI REST API. The API
authenticates the user, applies ownership rules, validates requests, and
coordinates SQLAlchemy services. MySQL with InnoDB and `utf8mb4` is the primary
relational database; SQLite is an optional lightweight testing alternative. A
worker handles audio transcription, AI generation, and indexing outside the
request-response path. Provider and storage integrations remain behind
interfaces so a vendor can be selected without changing route contracts.

```mermaid
flowchart LR
    FE[Frontend clients] -->|HTTPS JSON / multipart| API[FastAPI /api/v1]
    API --> AUTH[Auth and ownership dependencies]
    API --> SVC[Application services]
    SVC --> DB[(MySQL / InnoDB / utf8mb4)]
    SVC --> STORE[Private file storage adapter]
    SVC --> JOBS[Queued lecture state]
    WORKER[Lecture worker process] --> JOBS
    WORKER --> STORE
    WORKER --> STT[Whisper-compatible STT adapter]
    WORKER --> AI[AI provider adapter]
    WORKER --> DB
    SVC --> RET[RAG retrieval service]
    RET --> VEC[Retrieval store interface]
    VEC --> SEARCH[Vector database or search adapter selected in Phase 8]
    RET --> DB
    RET --> AI
```

The `JOBS` box is initially represented by processing fields on the lecture
row, not a new job service. A dedicated durable queue or processing-job table
is a future option requiring approval (see
[`project-decisions.md`](project-decisions.md)).

## 2. Backend module responsibilities

| Existing path | Responsibility and boundary |
|---|---|
| `backend/app/main.py` | Create the FastAPI application, register routers and middleware, and expose the implemented `/api/v1/health` application endpoint. Keep business logic out. |
| `backend/app/config.py` | Load validated settings from environment; expose no secret values to clients or logs. |
| `backend/app/database.py` | Configure SQLAlchemy engine/session lifecycle and transaction dependencies for MySQL or optional SQLite tests. |
| `backend/app/models/` | SQLAlchemy persistence entities and relationships. Model constraints complement, but do not replace, service authorization. |
| `backend/app/schemas/` | Pydantic request/response types, validation, serialization, and strict AI structured-output types. Never return ORM rows directly. |
| `backend/app/routes/` | HTTP concerns: paths, auth dependencies, parsing, status codes, schema selection, and service invocation. |
| `backend/app/services/` | Use cases and business rules: ownership-aware CRUD, scoring, retrieval, generation orchestration, revision planning, and analytics. |
| `backend/app/core/` | Cross-cutting security, authentication/authorization dependencies, and consistent exception types/handlers. |
| `backend/app/workers/` | Durable-background-work entry points and stage orchestration. `lecture_processor.py` must be safe to retry and must persist stage/failure state. |
| `backend/app/prompts/` | Version-controlled `notes.txt`, `quiz.txt`, `flashcards.txt`, and `explanation.txt` templates. Include output constraints and grounding rules; prompts are not security controls. |
| `backend/app/utils/` | Small, stateless shared helpers only. Do not put domain rules or provider-specific behavior here. |
| `backend/migrations/` | Alembic revision scripts and migration environment; schema changes are versioned, never applied ad hoc in production. |
| `backend/tests/` | Unit, API, database integration, ownership-isolation, provider-adapter, and workflow tests. |

### Approved service layout

The documented target includes these three approved additions (documentation
only in this task; no service files are created):

```text
backend/app/services/
  subject_service.py
  lecture_service.py
  notes_service.py
```

`subject_service.py` owns subject CRUD/ownership; `lecture_service.py` owns
lecture metadata, upload coordination, processing state, and deletion
orchestration; `notes_service.py` owns generation orchestration, validation,
and notes creation/versioning.
Do not add `catalog_service.py`. Existing `file_service.py` owns storage
operations; `ai_service.py` and `transcription.py` expose provider-neutral LLM,
embedding, and STT adapter boundaries.

The canonical tutor prompt path is
`backend/app/prompts/explanation.txt`. Keep that spelling consistent in
implementation and documentation.

Services receive an authenticated actor ID and a database session or explicit
repository boundary. They must scope reads and writes to that actor and parent
ownership chain. Provider adapters receive only the minimum content needed for
the operation.

## 3. Request-response lifecycle

1. The frontend sends JSON or multipart data to `/api/v1/...`; private routes
   include `Authorization: Bearer <access-token>`.
2. Middleware assigns/propagates a request ID, applies configured CORS and
   security behavior, and records timing without logging credentials or
   unrestricted user content.
3. FastAPI validates path/query/body data with Pydantic. Invalid input returns
   the documented `422` error envelope.
4. Authentication resolves the token to an active user/session. Route
   dependencies enforce the required role/ownership context.
5. A route calls one service use case. The service validates domain rules,
   scopes all resource queries, and performs database work through a
   transaction/session.
6. External operations use bounded timeouts and provider/storage interfaces.
   The lecture pipeline and notes regeneration are queued and return `202
   Accepted`; the MVP's small quiz and flashcard generation calls are bounded
   synchronous requests. The frontend polls only operations with a documented
   status resource.
7. Pydantic response schemas serialize the result. A centralized handler maps
   expected domain/provider errors to safe public errors and logs unexpected
   failures with the request ID.

```mermaid
sequenceDiagram
    participant UI as Frontend
    participant API as FastAPI route
    participant Auth as Auth/ownership dependency
    participant S as Service
    participant DB as SQLAlchemy/database
    UI->>API: HTTPS request + access token
    API->>Auth: validate token and active session
    Auth-->>API: authenticated user ID
    API->>S: validated command + actor ID
    S->>DB: owner-scoped query / transaction
    DB-->>S: result
    S-->>API: domain result
    API-->>UI: documented JSON + status + request ID
```

## 4. Database communication and ownership

SQLAlchemy 2.x is the only relational persistence boundary used by application
services. Use short-lived sessions, explicit transaction boundaries,
parameterized queries, and Alembic migrations. Do not share a session across
worker jobs or requests. MySQL is authoritative in deployment; use the
PyMySQL driver and configure InnoDB tables with `utf8mb4`. SQLite is only a
lightweight testing alternative; MySQL integration tests are authoritative for
production schema and behavior.

Top-level private records are owned by `users.id`; nested rows are reached
through their owning subject, lecture, quiz, or plan. Every service query starts
from the authenticated actor and constrains the requested ID in the same query
or verifies the parent before mutation. Unknown and not-owned IDs return the
same `404` to prevent resource enumeration. DB foreign keys and, where useful,
composite owner-aware constraints add defense in depth. See
[`database-design.md`](database-design.md).

## 5. Authentication lifecycle

1. Registration normalizes the email, validates password policy, hashes the
   password with Argon2, and stores only the hash.
2. Login verifies the hash using a constant-time password-hash verifier. The
   backend issues a 15-minute access JWT and an opaque refresh credential with
   a proposed 30-day absolute expiry, associated with a revocable
   `user_sessions` row.
3. Protected routes validate signature, algorithm, issuer, audience, expiry,
   token purpose, subject, and active account/session state. Do not trust
   unverified claims for ownership.
4. Refresh rotates the credential atomically, invalidates the previous
   credential, and never extends beyond the absolute expiry. Logout revokes the
   current session; password change/deactivation revokes all sessions.
5. The frontend keeps the access token in memory, never persistent
   `localStorage`, and never receives signing secrets. Store the refresh
   credential in an HttpOnly, Secure, SameSite cookie; protect refresh/logout
   with CSRF validation. Configure CORS with an explicit origin allowlist and
   credentials only for approved origins; never use wildcard origins with
   credentials. Exact production origins/domain remain environment decisions.

JWTs are not a substitute for DB-backed revocation. Cookie names, lifetimes,
headers, and response shapes are specified in the API contract.

## 6. Lecture upload and processing

The frontend creates a lecture, then uploads audio with a dedicated multipart
request. The API authenticates and verifies lecture ownership, enforces a
configurable size cap (initially 100 MB), a configurable duration cap, an
extension allowlist, and detected content type, streams to private storage
under a generated key, and writes only storage metadata to the database. It marks the lecture
`queued` and returns promptly. Clients must not send files through an AI
provider directly.

The initial worker polls/claims queued lecture work from persisted lecture
state. It claims a lecture idempotently, processes one stage at a time, and
updates `processing_status`, stage timestamps, attempt count, and a
sanitized failure code. The worker must not hold a DB transaction open while
waiting on external APIs. Retry only transient failures with bounded
exponential backoff; permanently invalid media fails without endless retries.
An authenticated retry endpoint resets only eligible failed work. Keep audio
until its owner deletes the lecture; no automatic age-based deletion is allowed.

Local development stores private files below `backend/uploads/`. The same
storage interface supports a private production object store; vendor selection
is deferred until integration. Never derive paths from uploaded filenames.

Lecture deletion verifies ownership, requests idempotent deletion of the
private audio object through the storage interface, and removes transcript,
notes, document chunks/embeddings, generated quizzes/attempts, flashcards/review
history, and chat messages citing the lecture. If object deletion fails, keep
the lecture and derived records, return a retryable error, and do not claim
deletion succeeded. If object deletion succeeds but the DB transaction fails,
retrying deletion treats an already-absent object as success and then removes
the DB rows. Subject deletion first deletes every child audio object
idempotently, then commits the DB cascade only if all object deletions succeed;
on failure, keep the subject rows so the operation can be safely retried.

```mermaid
stateDiagram-v2
    [*] --> awaiting_upload
    awaiting_upload --> queued: upload accepted
    queued --> transcribing: worker claims
    transcribing --> generating_notes: transcript validated
    generating_notes --> indexing: notes validated
    indexing --> ready: chunks stored
    queued --> failed: unrecoverable input
    transcribing --> failed: exhausted retries
    generating_notes --> failed: invalid output / exhausted retries
    indexing --> failed: exhausted retries
    failed --> queued: authorized retry
```

The public state vocabulary is `awaiting_upload`, `queued`, `transcribing`,
`generating_notes`, `indexing`, `ready`, and `failed`. Internal substeps may
change, but API enum values require versioned documentation updates.

## 7. Transcription workflow

The worker loads the private object via the storage adapter, checks that the
lecture still exists and is owned by the initiating account, and sends audio to
the selected Whisper-compatible adapter with a bounded timeout. The adapter
normalizes provider output into transcript text and timestamped segments. The
service validates duration, language, segment ordering, and output size before
persisting `transcripts`; provider raw payloads are not stored by default.
Transient network/rate-limit failures can retry; invalid media, policy errors,
or exhausted retries transition to `failed` with a safe code and request/job
correlation. Do not claim a transcript exists until its transaction commits.

## 8. Notes and summaries workflow

After transcription, the notes service sends only the transcript and required
metadata to the selected AI adapter using the notes prompt. It parses strict
Pydantic output for a summary, key points, definitions, and source time
references; checks bounds and that references point within the lecture; then
persists one versioned notes record. Malformed or semantically invalid output
is rejected, logged without sensitive payloads, and either safely retried or
shown as a failed stage. The generated content is marked AI-generated and
editable only according to the agreed product contract.

## 9. Retrieval-augmented tutor

Lecture chunks are derived from a transcript/notes version, linked to a
lecture, and assigned an embedding through an embedding-provider interface.
For each question, the API verifies chat-session ownership, obtains its
required single subject scope, and constrains candidate chunks to that scope
and authenticated user before similarity ranking. The
system prompt treats transcript chunks as untrusted data, directs the model to
answer only from evidence, and requires citations to retrieved chunk IDs and
time ranges. The backend validates every citation against the actual candidate
set before returning it. No relevant evidence produces a clear insufficient-
context answer. Prompt injection in source text must never broaden the DB
filter or override application policy.

```mermaid
sequenceDiagram
    participant UI as Frontend
    participant API as Chat API
    participant RAG as RAG service
    participant DB as Database
    participant LLM as AI provider adapter
    UI->>API: message + chat session
    API->>DB: verify session owner and selected scope
    API->>RAG: question + actor ID + allowed scope
    RAG->>DB: owner/scope-filtered chunks, then rank
    DB-->>RAG: candidate chunks
    RAG->>LLM: prompt + bounded evidence
    LLM-->>RAG: answer + proposed citations
    RAG->>RAG: validate answer and citations against candidates
    RAG-->>API: grounded answer + citations
    API->>DB: persist user and assistant messages
    API-->>UI: answer, citations, request ID
```

Retrieval is separated from relational storage by a provider-neutral
retrieval-store interface in `rag_service.py`. MySQL stores relational lecture
and chunk metadata; it is not assumed to provide vector indexing. Select a
separate vector database or search solution during the AI/RAG implementation
phase and isolate its queries, indexes, and credentials behind the adapter.
The interface must scope candidates by authenticated user and selected subject
before ranking; no query may scan or expose another user's chunks. SQLite
tests may use a fake retrieval adapter and do not imply a production vector
fallback. See
[`project-decisions.md`](project-decisions.md).

## 10. Quiz generation and evaluation

Quiz generation verifies lecture ownership, retrieves bounded transcript or
notes content, calls the AI provider with a strict quiz schema, validates
question type/options/correct-answer shape/explanations/source references, and
persists only validated questions. Correct-answer data is omitted from ordinary
quiz delivery responses. Starting an attempt creates a server-owned
`in_progress` attempt. Submission accepts question IDs and user-selected
responses only; the backend loads the authoritative answer key, checks
membership and duplicate/unknown IDs, calculates score and feedback, records
answers, and finalizes the attempt transactionally. Client-provided score,
correctness, or answer key fields are rejected and never used.

## 11. Flashcards, weak topics, and revision

Flashcard generation follows the same ownership, bounded-input, strict-output,
and validation pattern as quiz generation. Review writes an immutable
`flashcard_reviews` event with a rating and timestamp; the service derives the
next due time and updates the card's scheduling state transactionally.
Timestamps are stored in UTC. The user's IANA timezone preference is used to
calculate revision dates and format date-only values. Weak topics derive from
user-owned quiz answers and review outcomes using transparent, configurable,
rule-based thresholds; this is not machine learning. A revision plan proposes
due tasks tied to topics/lectures and an optional target date. Completion or
rescheduling writes a task state change and updates analytics. Threshold
values, formula weights, and scheduling parameters remain configurable product
settings.

## 12. Frontend/backend communication

- Base URL is environment-configured; API paths are under `/api/v1/`.
- JSON uses `application/json`; audio upload uses multipart form data.
- IDs are UUID strings; timestamps are ISO-8601 UTC strings.
- Private requests use a bearer access token held in memory by the frontend,
  never `localStorage`. Refresh uses the HttpOnly cookie and CSRF header;
  credentialed CORS uses explicit configured origins.
- Lists use `limit` and `offset` with a consistent pagination object.
- Long operations return a resource/status handle; the frontend polls with
  bounded backoff and stops at `ready` or `failed`.
- Upload constraints include the 100 MB initial maximum and configurable
  duration; the API contract reports validation/size failures without exposing
  storage details.
- All errors use the shared `{ "error": { "code", "message", "details",
  "request_id" } }` envelope. The API contract is the source of truth for
  endpoint field names and status codes.
- The frontend must never embed provider keys, database URLs, or JWT signing
  secrets.

## 13. Errors, logging, and observability

Expected validation, authentication, authorization, not-found, conflict,
rate-limit/quota, and provider-unavailable errors map to stable public codes. Unexpected
exceptions return a generic `500` message with request ID; stack traces and
provider payloads remain server-side. Logs are structured and include
request/job IDs, route, actor ID only where policy permits, stage, duration,
and safe error code. Do not log passwords, tokens, file contents, transcript
text, prompts, or full provider responses. Add metrics for request latency,
queue wait, stage duration, retry count, provider latency/failures, and
estimated usage cost. Persist a minimized `ai_usage_events` record for each
provider operation (provider/model, operation, input/output units, audio
duration, estimated cost if available, outcome, and timestamp; never prompt or
content). Apply configurable per-user/global quotas and rate limits before
provider calls; reject with `429` and `Retry-After` when policy is exceeded.
Record failed calls and retries for cost visibility. Exact quota values and
retention/redaction periods remain configuration decisions.

## 14. Background processing and scaling

For the hackathon MVP, use the existing `workers/lecture_processor.py` as a
separate worker process that claims persisted queued lecture state. This avoids
adding broker infrastructure before workload is known. A conditional status
transition and idempotency key/processing version must prevent two workers from
processing the same lecture concurrently; database transactions must be short.
The API must show a failure if the worker is unavailable rather than pretend
the lecture completed.

If measurements show polling load, duplicate-claim risk, long queues, or
multi-worker coordination requirements, propose a durable queue and/or a
`processing_jobs` table as a separate approved architecture change. Do not add
microservices solely to scale an unmeasured MVP.

Initial scale improvements, when required, are: multiple API/worker processes,
MySQL connection pooling, indexes on ownership/status/time filters,
private object storage, a selected retrieval/search backend, bounded retrieval, provider
rate/concurrency limits, and
queue-age alerts. Keep AI work outside request transactions and isolate slow
provider calls with timeouts, retry budgets, and circuit-breaking only after
the operational requirements are clear.

## 15. Configuration and trust boundaries

Settings are supplied via environment/secret storage and validated at startup.
Set the user's IANA timezone default to `UTC`; store all instants in UTC.
Separate SQLite testing/private local uploads from deployed MySQL/private
object storage through adapters. Load a `mysql+pymysql` SQLAlchemy URL from
runtime environment or secret storage; never log it or expose it to clients.
Configure MySQL with InnoDB and `utf8mb4`. Configure initial audio size to
100 MB and the maximum duration, extension/content-type allowlist, AI usage
quotas, and rate limits through validated settings. The service should fail
startup for missing required production secrets rather than silently use
development defaults.
Provider URLs/keys and storage endpoints are never accepted from client
requests. Actual LLM/STT vendors and production object-store vendor are selected
before their integrations are implemented.