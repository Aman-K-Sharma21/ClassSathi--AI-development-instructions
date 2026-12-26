# ClassSathi Project Specification

## Project overview

ClassSathi is an AI-powered classroom learning companion. It helps a learner
turn their own lecture material into searchable notes, grounded explanations,
practice quizzes, flashcards, and a manageable revision plan. The product is a
single modular application: a frontend maintained by three frontend teammates,
and a REST backend, database, AI integrations, testing, and deployment owned by
the backend team.

The approved backend stack is Python, FastAPI, SQLAlchemy 2.x, Pydantic 2.x,
MySQL with PyMySQL, Alembic, JWT authentication, Argon2 password hashing, and
Pytest. SQLite remains an optional lightweight testing alternative. AI,
speech-to-text, and retrieval capabilities must be behind internal
provider/service interfaces. LLM, Whisper-compatible speech-to-text, and vector
retrieval providers will be selected before implementing their integrations;
no external provider is configured by this document. Vector retrieval remains
database/provider-neutral, and no vector database or search solution is
selected here.

## Problem statement

Students often receive long recordings and unstructured class materials, then
must separately write notes, identify important topics, create practice
questions, and decide what to revise. That work is time-consuming, inconsistent,
and difficult to track. Generic AI answers may also be unrelated to the
student's course material or may confidently invent details.

## Proposed solution

ClassSathi organizes material by user-owned subjects and lectures. A learner
uploads a lecture recording (initial maximum 100 MB), follows its processing
status, and receives a transcript and generated study assets. Recordings are
retained until the owner deletes the associated lecture. A contextual tutor retrieves only
material the authenticated learner can access and returns answers with source
references. Quizzes, flashcard reviews, topic performance, and revision tasks
help turn study activity into measurable follow-up.

AI output is an assistive draft, not an authoritative academic record. The
backend validates structured outputs, marks processing failures, and retains
source links so the user can inspect and correct generated material.

## Target users

- Students who need to organize course content and prepare for classes or exams.
- Students who want to query their own lecture notes rather than a generic
  knowledge base.
- The frontend team, which needs a stable, documented, versioned REST contract.
- The backend team and future AI coding agents, which need explicit security,
  data, workflow, and acceptance boundaries.

## Core functionality

1. Register, sign in, refresh and revoke a session, and manage a profile.
2. Create, edit, list, and delete subjects and their lectures.
3. Upload audio to a lecture and inspect asynchronous processing status.
4. Transcribe audio using a Whisper-compatible service.
5. Generate lecture notes, summaries, key points, definitions, and source links.
6. Ask a contextual tutor questions grounded in accessible lecture material.
7. Generate quizzes and flashcards from lecture content.
8. Submit quiz attempts; have the backend validate answers and calculate scores.
9. Record flashcard reviews and use them to calculate what is due.
10. Track topic performance, identify weak topics with transparent,
    configurable rule-based thresholds (not machine learning), and propose
    revision tasks.
11. View learning progress and aggregate analytics.

## Complete user journey

1. A student registers and signs in. The backend returns a short-lived access
   token and establishes a securely managed refresh session; password material
   is never returned. Browser clients keep access tokens in memory, not
   persistent `localStorage`.
2. The student creates a subject (for example, Biology) and one or more lectures.
3. The student uploads an allowed audio file (no larger than the configured
   100 MB initial maximum) to a lecture. The API validates the extension,
   detected content type, size, and configured duration limit, then returns an
   upload result and processing job state; the client polls the processing
   resource rather than waiting for transcription or AI generation in the
   upload request.
4. A worker validates/stores the file, transcribes it, creates notes and
   searchable chunks, and records each stage. The student can inspect a
   transcript and generated notes when the lecture is ready.
5. The student opens a chat scoped to one owned subject and asks a question.
   The backend verifies ownership, retrieves only chunks belonging to that
   subject and the student's accessible lectures, and
   returns an answer with source lecture/time references. If evidence is weak,
   the tutor says so rather than presenting an unsupported answer as grounded.
6. The student generates a quiz, starts an attempt, submits answers, and sees
   server-calculated results and explanations. Correct answers are not accepted
   from the client as scoring input.
7. The student reviews due flashcards. Each rating and review time is recorded;
   review history updates due dates and topic-performance signals.
8. The student views progress, rule-based weak-topic signals, and a revision
   plan. Schedule dates are calculated with the user's IANA timezone while
   timestamps remain UTC. The student completes or reschedules tasks and
   returns to the relevant lecture material.
9. The student can update their profile or log out/revoke a refresh session.
   Self-service account deletion is outside the MVP until the retention and
   provider-deletion policy is approved.

## MVP scope

The MVP should deliver a secure, reliable end-to-end loop before adding
advanced automation:

- Registration, login, refresh/logout, profile read/update.
- User-owned subject and lecture CRUD.
- Audio upload with an initial configurable 100 MB maximum, extension/content
  type validation, a configurable recording-duration limit, and explicit
  processing states.
- Transcription and one generated notes artifact per processing run, with
  retries for retryable failures.
- Lecture-scoped retrieval and tutor answers with citations.
- Quiz generation, attempt submission, backend scoring, and attempt history.
- Flashcard generation, review recording, and due-card listing.
- A transparent, configurable rule-based weak-topic calculation (no ML claim),
  a small revision plan, and
  progress/overview analytics.
- REST API versioning, structured errors, health checks, ownership checks,
  migrations, tests, logging, and a deployable configuration.

The first release may limit accepted audio formats, maximum recording duration,
concurrent processing, generated quiz/card counts, and per-user AI usage. The
100 MB maximum upload size is approved; the duration, format allowlist,
concurrency, quota values, and rate limits must be explicit configuration and
documented to frontend users before launch. Recording retention is not
time-limited: keep audio until its lecture is deleted.

## Post-MVP features

- Multiple courses/instructors, class collaboration, sharing, and roles.
- Direct integrations with learning-management systems or cloud drives.
- More file types, slides/PDF OCR, multilingual transcription, and live capture.
- Streaming tutor responses, conversation exports, and richer source previews.
- Adaptive/spaced-repetition algorithms tuned with real usage data.
- Calendar integrations, notifications, and exam-date-aware planning.
- Advanced cohort or teacher analytics (only with a separately approved privacy
  and authorization model).
- High-volume vector storage, provider failover, and distributed worker scaling.

## Non-functional requirements

- **API consistency:** all client-facing endpoints live under `/api/v1/`; use
  JSON, UUID identifiers, ISO-8601 UTC timestamps, pagination, and one error
  envelope.
- **Reliability:** long-running operations are asynchronous, idempotent where
  possible, status-tracked, timeout-bounded, retryable only when safe, and
  visible as failed rather than silently successful.
- **Performance targets (MVP):** ordinary database-backed API requests should
  have p95 latency below 500 ms under the agreed test load, excluding
  third-party AI/transcription work. Upload acknowledgement should not wait for
  that processing. Targets must be re-baselined on actual deployment hardware.
- **Capacity:** enforce the 100 MB upload cap, a configurable duration cap,
  per-user AI quotas and rate limits; do not load unbounded files, transcripts,
  or chat history into memory.
- **Maintainability:** separate HTTP, validation, persistence, business rules,
  provider adapters, and background processing; document migrations and
  configuration.
- **Portability:** SQLite may be used for lightweight relational tests only.
  MySQL is the primary relational database; keep all relational
  access behind SQLAlchemy. Keep retrieval independent of MySQL and SQLite;
  select a separate vector database or search solution during AI/RAG
  implementation.
- **Observability:** structured logs carry a request ID and job ID; metrics
  cover API errors/latency, queue age, processing outcomes, and provider
  latency/cost without logging secrets or unnecessary user content.
- **Accessibility and usability:** API failures and asynchronous status must be
  clear enough for the frontend to show a useful recovery action.

## Security and privacy requirements

- Hash passwords with Argon2; never store or log plaintext passwords.
- Sign JWTs with a strong secret held only in server-side environment/secret
  storage. Validate signature, issuer, audience, expiry, and token purpose.
- Use 15-minute access JWTs and revocable, rotated refresh sessions with a
  proposed 30-day absolute expiry. Store only refresh-token hashes or
  identifiers, not reusable raw refresh tokens. Revoke the current session on
  logout; do not persist access tokens in browser `localStorage`.
- Require an explicit credentialed CORS origin allowlist; never combine
  wildcard origins with credentials. Protect cookie-authenticated refresh and
  logout with Secure/HttpOnly/SameSite settings and CSRF validation.
- Require authenticated ownership checks for every private resource, including
  nested IDs, chat context, generated assets, and background jobs. A random ID
  is not authorization.
- Scope retrieval candidates to the requesting user before ranking; never allow
  another user's chunks to enter a prompt or citation list.
- Keep provider credentials, database credentials, signing keys, and storage
  credentials out of frontend bundles, source control, API responses, and logs.
- Configure MySQL through a SQLAlchemy `mysql+pymysql` connection URL supplied
  through the runtime environment or secret manager. Never commit database
  usernames, passwords, hosts, or a credential-bearing URL.
- Validate uploads against the 100 MB cap, configured duration, extension, and
  detected content type; use generated storage keys, private storage, and
  authorized retrieval. Do not execute uploaded files. Retain the recording
  until the owner deletes the lecture.
- Lecture deletion must remove the audio object and all lecture-derived private
  data (transcript, notes, chunks/embeddings, quizzes/attempts, flashcards and
  dependent private artifacts) under an idempotent cleanup policy. Failed
  storage cleanup must be visible and retryable; never silently report complete
  deletion while private audio remains.
- Store timestamps in UTC and each user's validated IANA timezone preference;
  use that timezone for revision scheduling and date display.
- Track AI/STT usage without storing prompts or content in usage records.
  Enforce configurable per-user quotas and rate limits before provider calls,
  and protect retry paths from uncontrolled provider spend.
- Treat transcripts and all retrieved content as untrusted input. Defend prompt
  boundaries; do not let instructions inside lecture text override system
  policies or authorization.
- Validate AI JSON against strict Pydantic schemas and semantic constraints
  before persistence. Do not trust model-generated IDs, scores, citations, or
  ownership metadata.
- Enforce TLS in deployed environments, restrictive CORS, rate limits, secure
  headers, and safe database parameterization.
- Define retention, account deletion, backup, provider data-processing, and
  incident-response policies before collecting real student recordings.
- Collect only the data necessary for study features; do not use student
  material to train a provider model unless separately consented and approved.

## Measurable acceptance criteria

1. A new user can register, log in, access their profile, refresh their session,
   and revoke it. Invalid credentials do not reveal whether an email exists.
2. A user can CRUD their own subjects and lectures; requests for another user's
   IDs return the same not-found behavior as unknown IDs.
3. Upload requests reject unsupported/mismatched extension and actual content
   type, files over 100 MB, and recordings over the configured duration before
   enqueueing; accepted files return a job/lecture status promptly.
4. A processing job records each stage and a terminal `ready` or `failed`
   state. A retry does not create duplicate completed transcripts/notes for the
   same processing version.
5. Transcript and notes endpoints return only resources owned through the
   authenticated user's subject/lecture chain.
6. Given a question answerable from one of the user's processed lectures, tutor
   responses include at least one valid source reference. With no relevant
   evidence, the response explicitly reports insufficient lecture evidence.
7. A second user's lecture content never appears in retrieval candidates,
   response citations, or prompt context in cross-user isolation tests.
8. Quiz attempts are scored server-side; forged correctness, points, or answer
   keys in request JSON are rejected or ignored and cannot alter score.
9. Invalid AI-generated quiz, note, or flashcard structures are not persisted
   and produce a visible failed-generation state/error.
10. Flashcard review events record rating and UTC timestamp; due-card queries
    are scoped to the current user and use the user's IANA timezone for
    scheduling/date display.
11. Analytics and revision endpoints return only the authenticated user's
    derived data and handle a user with no study history without server errors.
12. All API errors follow the documented envelope; validation errors identify
    fields without leaking secrets or stack traces.
13. Automated tests cover authentication, ownership isolation, upload
    validation, status transitions, retrieval isolation, server-side scoring,
    and retry/idempotency behavior.
14. Lecture deletion removes the private audio object and derived database data;
    injected storage failures leave a visible retryable deletion state.
15. AI usage is recorded per operation and configurable quotas/rate limits
    prevent calls when usage exceeds policy; rate-limited responses follow the
    API error contract.
16. The service passes the agreed lint/type/test/build checks and deployment
    health checks before release. Recording duration, format allowlist, quota,
    rate-limit, CORS, and cost thresholds are explicit and documented before
    production use.

## Scope boundary

This specification defines planned behavior and acceptance expectations only.
It does not assert that a provider, database, worker, deployment, or frontend is
configured or tested. The approved stack is fixed; unresolved vendor choices,
recording-duration and AI quota values, and deployment/security settings are recorded in
[`docs/project-decisions.md`](docs/project-decisions.md).
