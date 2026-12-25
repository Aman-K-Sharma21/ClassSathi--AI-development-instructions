# ClassSathi Project Decisions

This log separates human-approved architecture choices from implementation-time
configuration. Approved interfaces and policies do not mean a provider,
credential, account, storage bucket, deployment, or integration is configured.
Record remaining vendor and operational choices before their implementation.

**Phase 0 status:** the architecture baseline below is approved and ready for
closure. Remaining items are vendor selection, numeric configuration, privacy
and deployment details that must be resolved at the roadmap phase gates.

## 1. Selected technology stack

| Area | Decision | Rationale / boundary |
|---|---|---|
| Language/runtime | Python | Approved; ecosystem for API, data, and AI integrations. Pin the supported Python version before Phase 1 setup. |
| API | FastAPI | Approved; typed request/response contract and async-capable HTTP layer. |
| ORM | SQLAlchemy 2.x | Approved; explicit session/transaction boundary with MySQL as primary and SQLite limited to lightweight tests. |
| Validation | Pydantic 2.x | Approved; validate API and AI-generated structured outputs before persistence. |
| Primary relational DB | MySQL | Human-approved source of truth for deployed environments; use InnoDB and `utf8mb4`. |
| SQLAlchemy driver | PyMySQL | Approved MySQL DBAPI driver; URL driver name is `mysql+pymysql`. |
| Local/test DB | SQLite optional | Lightweight testing alternative only; it is not the primary development or deployment database and does not provide equivalent locking/index behavior. |
| Migrations | Alembic | Approved; version every schema change and test upgrades. |
| Authentication | Short-lived JWT access plus securely managed rotating refresh sessions; Argon2 passwords | Approved. Browser access tokens remain in memory, not persistent localStorage. |
| Tests | Pytest | Approved; include service, API, database integration, ownership, failure, and provider-adapter tests. |
| AI integration | Provider-neutral LLM and embedding interfaces | Approved. Actual vendors are selected before implementing their integrations; none is configured here. |
| Speech-to-text | Provider-neutral Whisper-compatible interface | Approved. Actual vendor is selected before implementing the integration; none is configured here. |
| Retrieval storage | Provider-neutral retrieval interface | No vector database or search product is selected. Choose a separate vector database or search solution during AI/RAG implementation; keep retrieval independent of MySQL and SQLite. |
| Development file storage | Private local storage | Approved for development. Keep access behind a storage interface for private production object storage. |

## 2. AI provider abstraction strategy

Keep application use cases dependent on internal interfaces in
`services/ai_service.py`, not vendor SDKs directly from routes/models. Normalize
provider inputs/outputs, timeouts, retryability, usage metadata, and errors.
Use separate capability methods/adapters for text generation and embeddings
where provider capabilities differ. Provider-specific output must pass strict
Pydantic schema validation and domain checks before it can be stored.

Use one provider per capability for the MVP; avoid speculative multi-provider
failover. Select actual vendors before implementing the corresponding adapter,
after comparing data-processing terms,
retention/training defaults, supported regions, rate limits, structured output,
latency, and cost. Store provider names/model versions, not secrets, with
generation metadata. No provider is claimed configured or tested by this
blueprint.

## 3. Transcription integration strategy

`services/transcription.py` defines a provider-neutral Whisper-compatible
adapter boundary. The adapter returns normalized text, language, and timestamped
segments. The worker applies bounded timeouts, retry limits, output size checks,
and safe failure codes. Store only normalized transcript data by default; do
not persist raw provider responses unless an approved debugging/retention need
exists.

The vendor, region, retention/training terms, configurable maximum recording
duration, accepted codecs/extensions, language expectations, pricing, and
handling of recordings containing other people must be settled before the STT
integration. No STT provider is currently configured or verified.

## 4. Vector retrieval strategy

Use a provider-neutral retrieval-store interface called by
`services/rag_service.py`. MySQL remains the relational source of truth for
users, lectures, chunks, and ownership metadata; do not assume it has vector
indexing. Select a separate vector database or search solution during the
AI/RAG implementation phase, before implementing its adapter. Keep vendor APIs,
index types, and credentials behind that adapter. Filter candidates by
authenticated owner and explicit subject scope before similarity ranking; do
not fetch a global corpus and filter afterward. Bound candidate count and
prompt context. Select the embedding model/dimension with the chosen retrieval
solution, persist model/version metadata, and re-index when it changes. SQLite
may use a fake adapter in lightweight tests; it is not a production vector
fallback.

## 5. File storage strategy

- **Local development:** use private files under `backend/uploads/`, excluded
  from source control except `.gitkeep`; use generated object keys, not
  submitted filenames as paths.
- **Storage interface:** `services/file_service.py` owns read/write/delete and
  authorization-aware object operations. Production implementation can use
  private object storage selected before deployment; no provider/bucket is
  selected. Never expose a public bucket or permanent public URL.
- Store file metadata/object key in the DB, not large audio bytes. Enforce
  extension, detected actual content type, size, and configured duration before
  enqueueing. Maximum upload size is initially 100 MB.
- Retain recordings until their owner deletes the associated lecture. Lecture
  deletion removes the audio object and all associated private derived data.
  Cleanup is idempotent and retryable; failed storage deletion must not be
  reported as successful or cascade away the object key needed for retry.
- Production storage region, encryption, malware scanning, backup, object
  deletion guarantees, accepted audio extensions, and maximum duration remain
  to be configured/selected. No production storage integration is configured.

## 6. Authentication approach

- Store Argon2 password hashes only. Keep JWT signing keys in deployment secret
  storage; validate issuer, audience, signature, expiry, and purpose.
- **Operational defaults in the API contract:** 15-minute bearer access JWT
  kept in frontend memory; opaque high-entropy rotating refresh credential with
  30-day absolute expiry stored only as a hash/fingerprint in `user_sessions`;
  HttpOnly, Secure, SameSite refresh cookie; double-submit CSRF token for
  refresh/logout. Each refresh invalidates the previous credential. Logout
  revokes the current session; password change/deactivation revokes all.
- CORS must use an explicit configured origin allowlist and never wildcard
  origins with credentials. Frontend must not persist access tokens in
  `localStorage`; refresh credentials are never returned in ordinary JSON.
- Exact production cookie domain, cross-site SameSite configuration, allowed
  CORS origins, email verification/reset, password policy, brute-force limits,
  key rotation procedure, and confirmation of numeric token lifetimes are
  deployment/security settings to finalize before release. Cross-site cookies
  require `SameSite=None; Secure` and
  reviewed CSRF protections.

## 7. Database migration strategy

Use SQLAlchemy 2.x models and Alembic revision scripts under the existing
`backend/migrations/` directory. Every schema change receives a migration;
production startup does not mutate schema automatically. MySQL with InnoDB and
`utf8mb4` is authoritative for migrations and integration tests. CI should
test upgrades on the supported MySQL version; use SQLite only for explicitly
portable lightweight tests.

Use named constraints/indexes and MySQL-compatible `CHAR(32)` UUID storage,
`DATETIME(6)` UTC timestamps, native `JSON`, and InnoDB foreign keys. Test
Alembic upgrades against an empty MySQL database and a representative prior
revision. MySQL DDL may auto-commit, so migrations must be staged, backed up,
and recoverable; do not assume the whole migration is transactionally rolled
back after failure.

Do not edit applied migrations. Deploy backward-compatible schema changes
before relying on new columns; coordinate destructive changes with backup,
rollback, and data migration plans. Keep SQLite migration behavior limited to
features shared by the tested subset.

## 8. Background processing approach

**MVP decision:** the existing `workers/lecture_processor.py` runs as a separate
worker process and claims lecture work from persisted `lectures.processing_status`
fields. The API acknowledges accepted uploads and the frontend polls
`GET /lectures/{id}/processing`. Use conditional state transitions and
processing versions to avoid concurrent duplicate work; keep DB transactions
short and make completed stages idempotent. Retry only bounded transient
failures, persist a safe terminal failure, and allow explicit retry for eligible
failures.

Do not add Redis/Celery or another broker before queue scale/coordination
requirements are measured. If independent quiz/flashcard generation becomes
too slow for bounded synchronous API requests, or lecture polling is
insufficient, propose a durable `processing_jobs` table/queue and update the
API/database contract before implementing it. The MVP's quiz and flashcard
generation endpoints should be synchronous with strict provider timeouts; the
lecture audio pipeline and notes regeneration are status-tracked background
work. This distinction must be kept in the API contract.

## 9. Development versus deployment configuration

- Local development uses MySQL for relational behavior; SQLite may be used for
  lightweight tests. Private local uploads and fake/mock AI and STT adapters
  are supported. `.env.example` contains names/placeholders only; real `.env`
  files are ignored and never committed.
- Deployment uses MySQL with InnoDB and `utf8mb4`, TLS, a private storage
  adapter, a production secret manager, explicit CORS origins, secure cookies,
  a separate API and worker process, migrations, monitoring, backups, and
  provider credentials supplied at runtime.
- Supply `DATABASE_URL` through the process environment or secret manager. It
  must use the SQLAlchemy PyMySQL dialect, for example the template
  `mysql+pymysql://<user>:<url-encoded-password>@<host>:3306/<database>?charset=utf8mb4`.
  Build URLs from components with SQLAlchemy `URL.create()` when possible so
  special characters are safely encoded. Never put actual credentials in
  source control, frontend bundles, logs, or documentation.
- Required production configuration should fail fast when absent; never fall
  back silently to a development signing key, database, or file directory.
- Selecting MySQL does not mean a host, credential, or connection has been
  provisioned, connected, or tested.
- Exact Python version, dependency pins, environment names, hosting provider,
  region, domains, process manager, and observability vendor are not chosen.

## 10. AI cost management

Likely variable costs include transcription minutes, text/embedding tokens,
stored audio/transcript data, outbound bandwidth, database compute/storage,
and optional vector indexing. Provider rate limits, context size, latency,
availability, and model behavior can affect user-visible workflows. Large
recordings and repeated regeneration can make costs unpredictable.

Persist minimized `ai_usage_events` for each LLM, embedding, and transcription
operation: provider/model identifiers, operation, reported units, audio
duration, outcome, and estimate when available. Never persist prompts,
transcripts, generated content, or credentials in usage accounting.

Enforce configurable per-user/global quotas and rate limits before provider
calls, with an atomic usage check/reservation to prevent concurrent requests
from bypassing a quota. Apply request caps to upload, tutor, regeneration,
quiz/card generation, and retries; bound timeouts, concurrency, and retries.
Return `429` with `Retry-After` when policy is exceeded. Record failures and
retries for cost visibility. Quota values, windows, provider cost estimates,
and alert thresholds are configuration to set before launch; no provider
accounts, measured costs, or live quotas are claimed here.

## 11. Approved service-file additions

These three modules are approved additions to the documented backend structure
and should be added during their roadmap phases. No source files are created by
this documentation task:

1. `backend/app/services/subject_service.py` — subject CRUD and ownership.
2. `backend/app/services/lecture_service.py` — lecture CRUD, upload
   coordination, processing state, and deletion orchestration.
3. `backend/app/services/notes_service.py` — notes generation, validation,
   retrieval/versioning, and integration with the lecture processor.

Do not add `catalog_service.py`; subject and lecture responsibilities are split
between the approved service modules. Existing model modules can group related entities:
`user.py` (sessions), `lecture.py` (transcripts/chunks), `quiz.py` (questions
and attempts), and `progress.py` (topic performance/plans/tasks/chat entities)
unless implementation review justifies separately approved files.

## 12. Unresolved decisions requiring human approval

| Decision | Needed from | Blocking phase |
|---|---|---|
| Which supported Python version should be pinned for the MVP? | Technical lead | Before Phase 1 setup |
| Which LLM, embedding, and Whisper-compatible vendors/models, regions, terms, and retention settings? | Product owner/security lead | Before integration phases 6-10 |
| Which production private object-storage provider/region and deletion guarantee? | Technical lead/security lead | Before deployment |
| Which audio extensions/content types are supported, and what is the configurable maximum recording duration? | Product/technical lead and chosen STT adapter | Before upload/STT release |
| What per-user/global AI quotas, rate windows, concurrency caps, cost alert threshold, and usage-event retention period apply? | Product owner/technical lead | Before provider integration release |
| What exact production cookie domain/SameSite/CORS origins and credential policy fit the frontend deployment? | Frontend/backend leads and security owner | Before integration deployment |
| Email verification/reset, password composition, brute-force limits, and key rotation runbook? | Product/security owner | Before public release |
| Classroom consent/notice, backup retention, account-deletion policy, and provider-side deletion guarantees? | Product/privacy owner | Before real student data |
| What configurable rule thresholds/weights and flashcard scheduling parameters should launch with? | Product/learning lead | Before learning phases 12-14 |
| What IANA timezone validation library/source and DST policy are used? | Technical lead/product owner | Before revision planner |
| Which MySQL host/version, connection limits, and production backup/restore guarantees are available? | Technical lead/operations owner | Before Phase 2 migrations/deployment |
| Which default collation should MySQL text columns use, and should subject-name uniqueness be case-sensitive? | Product/technical lead | Before Phase 2 schema migrations |
| Which separate vector database or search solution, region, and retention terms will be used? | Technical lead/security lead | Before Phase 8 retrieval integration |
| Hosting provider/region, process sizing, secrets manager, backups, logs, alerts, and budget ceiling? | Technical lead/operations owner | Before deployment |
| CI/deployment manifests and operations runbook paths? | Technical lead | Before deployment |

The architecture decisions in this log are approved. Remaining entries are
implementation-time vendor, numeric policy, and deployment settings; they do
not reopen the approved MySQL/SQLAlchemy/PyMySQL stack, InnoDB/`utf8mb4`,
SQLite testing-only role, provider-neutral retrieval boundary, 100 MB upload
cap, lecture-deletion retention rule, timezone behavior, or three
service-module additions. No external service is represented as configured
or tested.
