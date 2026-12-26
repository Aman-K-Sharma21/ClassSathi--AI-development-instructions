# ClassSathi Development Roadmap

This is an ordered implementation plan, not a completion report. Files named
below are existing scaffold paths unless explicitly labelled **proposed**.
The approved stack is Python/FastAPI, SQLAlchemy 2.x, Pydantic 2.x, MySQL with
PyMySQL, optional SQLite for lightweight tests, Alembic, JWT, Argon2, and
Pytest. The API contract is
[`api-contract.md`](api-contract.md); schema details are in
[`database-design.md`](database-design.md). No phase should claim an external
service is configured until credentials, adapter, integration tests, and
deployment settings exist.

## Phase 0: Project documentation and setup

- **Objective:** agree on product boundaries, API/data contracts, local setup,
  coding conventions, secret handling, and decisions requiring approval.
- **Files:** `PROJECT_SPEC.md`; `README.md`; `docs/architecture.md`;
  `docs/api-contract.md`; `docs/database-design.md`;
  `docs/development-roadmap.md`; `docs/project-decisions.md`;
  `backend/requirements.txt`; `backend/.env.example`.
- **Dependencies:** none.
- **Deliverables:** reviewed six-document blueprint; environment variable
  inventory with placeholders only; dependency/version policy; decision log
  incorporating approved provider-neutral adapters, local-storage interface,
  MySQL/InnoDB/utf8mb4 and safe connection configuration, authentication
  controls, upload/retention policy, timezone handling, AI cost controls, and
  service boundaries.
- **Testing:** documentation cross-check for endpoint/table/name consistency;
  verify setup instructions contain no secrets and reference approved stack.
- **Acceptance:** the approved decisions agree across all six documents; no
  vendor is described as configured without evidence. Vendor selection and
  deployment-specific numeric settings remain gates for their integration
  phases, not blockers to closing the architecture/documentation phase.
- **Gate:** technical lead confirms this approved baseline; close Phase 0 before
  beginning Phase 1.

## Phase 1: Backend foundation

- **Objective:** establish a runnable FastAPI app, validated settings, request
  IDs, standard errors, and the application-level health endpoint.
- **Files:** `backend/app/main.py`, `config.py`, `database.py`,
  `routes/health.py`, `schemas/health.py`,
  `core/__init__.py`, `core/exceptions.py`, `core/dependencies.py`,
  `core/security.py`, `utils/helpers.py`; `backend/.env.example`;
  `backend/requirements.txt`.
- **Dependencies:** Phase 0 decisions; Python environment.
- **Deliverables:** app factory/start command, configuration validation,
  `/api/v1` router mounting, consistent error envelope, request ID, safe
  logging setup, `GET /api/v1/health` (application process only; no database or
  AI-provider readiness check), explicit CORS allowlist settings, UTC/IANA
  timezone settings, 15-minute access JWT and
  30-day refresh defaults, 100 MB upload cap, configurable duration/quota/rate
  settings.
- **Testing:** app startup/config tests; health endpoint tests; malformed
  request/error envelope tests; ensure missing production secrets fail safely.
- **Acceptance:** the health endpoint reports application status and service
  identity without claiming database or AI-provider availability; all errors
  include request ID and no stack trace/secrets.
- **Gate:** foundation tests pass and local config cannot be mistaken for
  production config.

## Phase 2: Database and migrations

- **Objective:** define portable relational models and repeatable migrations.
- **Files:** `backend/app/database.py`; `models/user.py`, `subject.py`,
  `lecture.py`, `note.py`, `quiz.py`, `flashcard.py`, `progress.py`,
  `models/__init__.py`; `backend/alembic.ini`; `backend/migrations/`;
  `backend/tests/`.
- **Dependencies:** Phase 1.
- **Deliverables:** SQLAlchemy 2.x models for the MVP entities in
  `database-design.md` including `ai_usage_events`; Alembic environment and
  initial MySQL-compatible migration; PyMySQL driver and safe environment-based
  `DATABASE_URL` configuration using `mysql+pymysql`; InnoDB tables with
  `utf8mb4`; optional SQLite setup for lightweight tests.
- **Testing:** migrate an empty MySQL database to head; verify key unique/FK/
  check constraints on MySQL; create/use/drop a disposable SQLite database
  only for portable behavior; test migration idempotency and recovery policy
  against MySQL.
- **Acceptance:** one documented migration creates every essential table and
  index; no production `create_all()` path; ownership relationships and delete
  behavior match the design.
- **Gate:** migrations and relational integration tests pass against the
  supported MySQL version; SQLite tests cover only explicitly portable
  behavior before routes persist data.

## Phase 3: Core data models

- **Objective:** define the relational entities and constraints required by
  authentication, lectures, and learning workflows.
- **Files:** `models/`, `database.py`, `migrations/`, model tests, and
  `docs/database-design.md`.
- **Dependencies:** Phase 2 database foundation.
- **Deliverables:** user/session, subject/lecture/transcript/note, quiz,
  flashcard, progress, and learning-support models with ownership relationships
  and named constraints; Alembic migrations matching the model metadata.
- **Testing:** model constraints and relationships; migration upgrade and
  schema-drift checks against disposable test databases.
- **Acceptance:** the application models and migration head agree; ownership
  and cascade behavior match the database design.
- **Gate:** schema and migration checks pass before authenticated APIs.

## Phase 4: Authentication

- **Objective:** deliver registration, login, refresh, logout, and profile
  retrieval/update with secure session revocation.
- **Files:** `routes/auth.py`, `schemas/auth.py`, `schemas/user.py`,
  `models/user.py`, `services/auth_service.py`, `core/security.py`,
  `core/dependencies.py`, `tests/test_auth.py`.
- **Dependencies:** Phases 1-3; approved cookie/CSRF/CORS pattern.
- **Deliverables:** Argon2 password verification; 15-minute JWT access tokens;
  hashed rotating refresh-JWT sessions with a 30-day expiry;
  in-memory-only browser access tokens; protected current-user dependency;
  `/users/me`; explicit credentialed CORS origins and CSRF checks.
- **Testing:** success and invalid-credential flows; password hash not exposed;
  expired/tampered/wrong-purpose JWTs; refresh rotation/reuse/revocation;
  CSRF checks; account/session isolation; email normalization race.
- **Acceptance:** token and revocation behavior matches API contract; unknown
  email and wrong password are indistinguishable; private endpoints reject
  unauthenticated callers.
- **Gate:** security tests pass before adding user-owned content.

## Phase 5: Subject and lecture management

- **Objective:** enable authenticated CRUD and ownership-safe catalog reads.
- **Files:** `routes/subjects.py`, `routes/lectures.py`,
  `schemas/subject.py`, `schemas/lecture.py`, `models/subject.py`,
  `models/lecture.py`, `tests/`, and approved additions
  `backend/app/services/subject_service.py` and
  `backend/app/services/lecture_service.py`.
- **Dependencies:** Phases 1-4. Service additions are approved; do not create
  `catalog_service.py`.
- **Deliverables:** list/create/get/update/delete subjects and lectures;
  pagination; parent/owner-aware access; defined cascade behavior.
- **Testing:** CRUD validation, pagination boundaries, duplicate subject name,
  malformed IDs, non-owner/unknown ID equivalence, cascade semantics.
- **Acceptance:** a caller can only see/change/delete their own tree; no route
  accepts an owner ID from request JSON.
- **Gate:** ownership and deletion tests pass before uploads.

## Phase 6: Audio upload

- **Objective:** accept private, validated audio for an owned lecture and
  persist upload metadata safely.
- **Files:** `routes/lectures.py`, `services/file_service.py`,
  `models/lecture.py`, `schemas/lecture.py`, `config.py`, `tests/`;
  `backend/uploads/.gitkeep` (local-only storage root).
- **Dependencies:** Phase 5; configure the approved 100 MB maximum, accepted
  extension/content-type pairs, and maximum recording duration. Local private
  storage and retain-until-lecture-deletion are approved.
- **Deliverables:** streaming multipart endpoint; generated object key;
  extension, detected actual content type, size, and duration checks; private
  local storage behind `file_service.py`; API response with queued status and
  status URL.
- **Testing:** accepted/unsupported/mislabeled/oversized/empty uploads;
  interrupted stream cleanup; path traversal and filename collision defenses;
  owner checks; file metadata not exposed to other users; lecture/subject
  deletion cleans audio and all derived private records, and failed object
  deletion preserves retryable state.
- **Acceptance:** upload acknowledgement does not wait on transcription; no
  client path becomes a storage path; failure leaves a safe, consistent state.
- **Gate:** upload limits and cleanup tests pass before invoking STT.

## Phase 7A: Transcription pipeline and worker

- **Objective:** provide a provider-neutral transcription contract and a
  separate polling worker for queued private lecture audio. No real
  speech-recognition vendor is selected in this phase.
- **Files:** `services/transcription.py`, `workers/lecture_processor.py`,
  existing `models/lecture.py` transcript entity, `routes/lectures.py`,
  `schemas/lecture.py`, `tests/`.
- **Dependencies:** Phase 6 uploads and existing Phase 3 transcript schema.
- **Deliverables:** async `TranscriptionProvider` protocol, normalized
  transcript/segment result types, validation and safe retryable errors;
  `unconfigured` default and clearly marked development/test mock; worker
  command `python -m app.workers.lecture_processor`; atomic claims, bounded
  retries, stale-job recovery, owner-scoped private storage access; processing
  status and authorized retry endpoints. In this phase `ready` means the
  transcript transaction committed; it does not imply notes or indexing.
- **Testing:** provider contract/mock/configuration, timeout and invalid result;
  queued success/failure, retry budget/backoff, duplicate claims, idempotent
  transcript persistence, stale jobs, missing/foreign audio references,
  owner-scoped status/retry, and graceful shutdown on isolated SQLite/private
  storage.
- **Acceptance:** provider absence is explicit and fails safely; no external
  provider is called; no duplicate transcript is created for a processing
  version; a worker restart recovers stale work within the configured timeout.
  The polling MVP provides bounded at-least-once attempts, not exactly-once
  execution.
- **Gate:** worker status, retry, ownership, and transcript-persistence tests
  pass before notes generation.

## Phase 7B: Dual-provider transcription

- **Objective:** add Groq primary and optional Cloudflare Workers AI backup to
  the Phase 7A worker without changing the private-audio or transcript-version
  guarantees.
- **Files:** `services/transcription.py`, new provider adapters and
  `services/provider_manager.py`, `services/audio_chunking.py`,
  `services/transcription_usage.py`, `workers/lecture_processor.py`,
  `models/lecture.py`, additive migration, `routes/lectures.py`,
  `schemas/lecture.py`, `.env.example`, and focused tests.
- **Dependencies:** Phase 7A; verify official provider schemas, request
  limits, response structures, retention terms, and free-tier policies first.
- **Deliverables:** Groq `whisper-large-v3-turbo` primary; optional Cloudflare
  `@cf/openai/whisper-large-v3-turbo` backup; automatic/manual routing;
  safe fallback classification; English/Hindi/Assamese and auto-detection;
  language persisted per processing version; bounded private FFmpeg chunking;
  UTC per-student and application usage reservations; free-tier-only
  configuration gates; explicit uncertain-submission recovery.
- **Testing:** mocked provider responses and routing only; quota and concurrent
  reservations; Unicode; empty results; safe/unsafe fallback cases; chunk
  ordering, overlap and cleanup; worker stale recovery, ownership and retry
  protections; isolated SQLite migration and full backend suite. Live tests
  require both explicit live-test and external-processing flags and never run
  automatically.
- **Acceptance:** provider absence is explicit; no unsupported oversized file
  reaches a provider; no blind duplicate request follows a timeout or stale
  submission; no fake transcript is persisted; no automatic paid fallback or
  billing upgrade occurs; prior transcript versions remain intact.
- **Gate:** all backend tests and isolated migration drift checks pass before
  note generation work.

## Phase 7C: AI notes and summaries

- **Objective:** create validated summary, key points, definitions, and source
  references from a stored transcript.
- **Files:** `prompts/notes.txt`, `services/ai_service.py`,
  `services/quiz_service.py` only if shared structured-output helpers are
  approved; `workers/lecture_processor.py`, `routes/notes.py`,
  `schemas/note.py`, `models/note.py`, tests, and approved addition
  `backend/app/services/notes_service.py`.
- **Dependencies:** Phase 7B; select AI provider and budget/timeout policy
  before implementation.
- **Deliverables:** provider-neutral structured generation; Pydantic and
  semantic validation; note version persistence; safe failure state; note
  list/detail endpoints.
- **Testing:** valid/invalid/malformed/oversized output; source reference
  bounds; timeout/retry behavior; owner-scoped note access; prompt not logged.
- **Acceptance:** only validated notes persist; generation is tied to a
  transcript/processing version; failure is never represented as success.
- **Gate:** output validation and source ownership tests pass before RAG.

## Phase 8: Lecture indexing and retrieval

- **Objective:** split processed source into bounded citeable chunks and store
  embeddings through the provider abstraction.
- **Files:** `services/rag_service.py`, `services/ai_service.py`,
  `workers/lecture_processor.py`, `models/lecture.py` or `models/note.py`
  (document chunk mapping), `database.py`, tests.
- **Dependencies:** Phase 7C; select an embedding provider and a separate
  vector database or search solution for the provider-neutral retrieval
  adapter. No specific retrieval vendor is assumed.
- **Deliverables:** deterministic chunking/versioning; provider-neutral
  embedding and retrieval interfaces; adapter for the vector database/search
  solution selected in this phase; scoped candidate filtering/ranking;
  deletion/re-index behavior. MySQL remains the relational source of truth.
- **Testing:** chunk boundaries and timestamps; empty/long inputs; embedding
  adapter errors; ranking determinism; cross-user and cross-subject retrieval
  isolation; re-index idempotency.
- **Acceptance:** retrieval candidates are filtered for caller ownership and
  explicit scope before ranking; each candidate has a valid source reference.
- **Gate:** isolation tests pass even with deliberately similar cross-user text.

## Phase 9: AI tutor

- **Objective:** provide persistent, contextual chat with grounded answers and
  validated citations.
- **Files:** `routes/chat.py`, `schemas/learning.py`,
  `services/rag_service.py`, `services/ai_service.py`, chat entities in
  `models/progress.py` or related existing model modules, prompts in
  `prompts/explanation.txt`, tests.
- **Dependencies:** Phase 8; chat retention and content policy approval.
- **Deliverables:** session CRUD/listing, message history, scope validation,
  retrieval-grounded prompt, citation validation, bounded context and timeout.
- **Testing:** owner isolation, prompt injection in source text, no-evidence
  response, invalid citations, provider timeout/rate limit, message ordering,
  deleted lecture references.
- **Acceptance:** tutor uses only accessible lecture material; unsupported
  answers report insufficient evidence; frontend receives citations matching
  the agreed contract.
- **Gate:** adversarial ownership/prompt tests pass before quizzes.

## Phase 10: Quiz generation

- **Objective:** generate valid quiz questions from an owned processed lecture.
- **Files:** `routes/quizzes.py`, `schemas/quiz.py`, `models/quiz.py`,
  `services/quiz_service.py`, `services/ai_service.py`, `prompts/quiz.txt`,
  tests.
- **Dependencies:** Phase 7B; AI provider and generation cost limits.
- **Deliverables:** strict generated question schema; validated choices,
  answer key, explanation, source references; safe quiz response excluding key.
- **Testing:** provider output parsing and semantic validation; invalid options,
  duplicate/empty questions, wrong source references, provider timeout, owner
  checks, no key leakage.
- **Acceptance:** only valid questions persist; quiz delivery never exposes
  correct answers before submission.
- **Gate:** answer-key confidentiality tests pass before attempt scoring.

## Phase 11: Quiz evaluation

- **Objective:** track attempts and score answers exclusively on the backend.
- **Files:** `routes/quizzes.py`, `schemas/quiz.py`, `models/quiz.py`,
  `services/quiz_service.py`, tests.
- **Dependencies:** Phase 10; approved question type and scoring policy.
- **Deliverables:** start attempt, get attempt/history, submit endpoint,
  deterministic scoring, answer/result persistence, idempotent submission rule.
- **Testing:** correct/incorrect/partial answers; forged score/correctness;
  unknown/duplicate/missing question IDs; resubmission; quiz/attempt ownership;
  concurrent submissions.
- **Acceptance:** DB score equals recomputation from authoritative answer keys;
  client-supplied scoring fields never influence result.
- **Gate:** scoring and concurrency tests pass before flashcard personalization.

## Phase 12: Flashcards

- **Objective:** generate and manage cards and record revision reviews.
- **Files:** `routes/flashcards.py`, `schemas/learning.py`,
  `models/flashcard.py`, `services/flashcard_service.py`,
  `prompts/flashcards.txt`, tests.
- **Dependencies:** Phase 7B; approved card-generation and schedule policies.
- **Deliverables:** generation, list/detail/edit/delete, due-card query, review
  event history, next-due calculation.
- **Testing:** malformed AI output, owner and lecture scope, allowed ratings,
  duplicate review/idempotency behavior, due-date/timezone boundaries.
- **Acceptance:** review history is append-only; only caller-owned due cards are
  returned; schedule changes are transactional.
- **Gate:** deterministic schedule tests pass before weak-topic analysis.

## Phase 13: Weak-topic detection

- **Objective:** infer topic mastery from quiz and review evidence using
  transparent, configurable MVP rules; do not describe it as machine learning.
- **Files:** `services/gap_detector.py`, `models/progress.py`,
  `routes/learning.py`, `schemas/learning.py`, tests.
- **Dependencies:** Phases 11-12; a documented topic taxonomy and
  configurable thresholds/weights.
- **Deliverables:** topic-performance update/query, configurable thresholds
  and weights, evidence count, reason, recency handling, weak-only filter.
- **Testing:** empty/sparse evidence, correct and incorrect attempts, repeat
  reviews, ownership, stable thresholds, recalculation idempotency.
- **Acceptance:** every weak-topic signal has a transparent evidence basis;
  no cross-user aggregation; uncertainty is not mislabeled as mastery; no
  machine-learning claim is made.
- **Gate:** thresholds/weights and API field meanings are documented before
  release.

## Phase 14: Revision planner

- **Objective:** create and manage a user-specific schedule using weak topics,
  due cards, and available time.
- **Files:** `services/revision_planner.py`, `routes/learning.py`,
  `schemas/learning.py`, `models/progress.py`, tests.
- **Dependencies:** Phase 13; stored IANA timezone preference and UTC
  timestamp policy. Workload, target-date, DST, and active-plan parameters are
  configured before release.
- **Deliverables:** plan CRUD, generated task schedule in the user's timezone
  using date-only values, UTC event timestamps, complete/skip/reschedule task
  action, owner-safe lecture/topic references.
- **Testing:** date range validity, capacity constraints, DST/timezone behavior,
  no evidence/no topics, invalid references, task state transitions, owner
  isolation.
- **Acceptance:** tasks fit configured availability; each task has an actionable
  source/topic; plans can be edited without losing completed history.
- **Gate:** user timezone drives schedule dates/display; remaining DST and
  scheduling parameters are documented and tested.

## Phase 15: Analytics

- **Objective:** expose consistent per-user learning summaries and per-subject
  rollups.
- **Files:** `services/analytics_service.py`, `services/ai_service.py`,
  `services/transcription.py`, `routes/analytics.py`, `routes/learning.py`,
  `schemas/learning.py`, `models/progress.py`, `models/user.py`, tests.
- **Dependencies:** Phases 11-14.
- **Deliverables:** overview, subject analytics, time range filters, weak topics,
  due cards, clear zero-activity response, privacy-minimized AI/STT usage
  accounting, configurable quota enforcement, and rate-limit responses.
- **Testing:** aggregate correctness, UTC/timezone boundaries, empty datasets,
  deleted/cascaded data, isolation, quota/rate-limit enforcement, usage-event
  accounting, and query performance on seeded data.
- **Acceptance:** aggregates match source events and are scoped by actor; no
  unsupported predictive claims are shown.
- **Gate:** API contract and aggregate definitions reviewed by frontend team.

## Phase 16: Frontend integration

- **Objective:** connect the three frontend teammates' UI to the stable API and
  complete primary student journeys.
- **Files:** `docs/api-contract.md`, `frontend/README.md` (documentation);
  backend contract tests and `backend/tests/`; frontend implementation remains
  owned by the frontend team and is not specified as backend code here.
- **Dependencies:** Phases 1-15; frontend/backend agree on base URL, CORS,
  cookies/CSRF, API version, upload limits, and polling cadence.
- **Deliverables:** registered-user flow through upload, notes, tutor, quiz,
  flashcard review, revision plan, and analytics; actionable loading/error
  states.
- **Testing:** contract smoke tests, browser/API integration in shared dev
  environment, expired-token/refresh, empty states, slow/failed job recovery.
- **Acceptance:** frontend calls only documented endpoints; no provider secret
  is bundled; all sample/error/status shapes render correctly.
- **Gate:** end-to-end journey passes with test providers and isolated test
  accounts before production deployment.

## Phase 17: Testing and deployment

- **Objective:** harden the MVP, deploy the API and worker, and verify recovery
  and operational controls.
- **Files:** `backend/tests/`, `backend/requirements.txt`, `backend/.env.example`,
  `backend/alembic.ini`, `backend/migrations/`, docs, hosting configuration.
  **Proposed additions requiring approval:** CI workflow (for example
  `.github/workflows/ci.yml`), deployment/container manifests, and an
  operational runbook; none are created by this blueprint.
- **Dependencies:** Phases 0-16; approved provider, database, storage, domain,
  secret manager, retention, and budget decisions.
- **Deliverables:** unit/integration/security tests; migration gate; staging
  deployment; production secrets and TLS; API/worker health, structured logs,
  alerting, backup/restore and rollback plan.
- **Testing:** full Pytest suite; MySQL migration/integration suite;
  auth/ownership/RAG/scoring/upload/deletion security suite; quota and
  rate-limit/cost-accounting tests; load and failure-injection tests at approved
  targets; backup restore and worker restart tests.
- **Acceptance:** documented release checklist passes; no secrets in repo;
  application health and alarms work; any deployment-level probes are
  configured separately; p95 and cost limits meet approved targets;
  rollback restores a known-good API and schema state.
- **Gate:** technical lead and product owner approve release readiness; unresolved
  data/privacy risks block production.
