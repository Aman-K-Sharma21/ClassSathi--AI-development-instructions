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
| Speech-to-text | Provider-neutral `TranscriptionProvider` protocol | Approved. The interface and MVP worker do not select or configure a speech-recognition vendor. |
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

`services/transcription.py` defines the provider-neutral async
`TranscriptionProvider` protocol and normalized result/segment types. Provider
output is bounded and validated before persistence. The separate polling
worker applies timeouts, retry limits, versioned transcript persistence, and
safe failure codes. Approved production adapters are Groq
`whisper-large-v3-turbo` primary and Cloudflare Workers AI
`@cf/openai/whisper-large-v3-turbo` backup. Both are disabled by default. The
development/test mock remains restricted to non-production and is explicitly
not derived from speech. Store normalized transcript data only; do not persist
raw provider responses.

The MVP worker is configured by `TRANSCRIPTION_TIMEOUT_SECONDS`,
`TRANSCRIPTION_MAX_RETRIES`, `TRANSCRIPTION_RETRY_DELAY_SECONDS`,
`WORKER_POLL_INTERVAL_SECONDS`, and `WORKER_STALE_JOB_SECONDS`. The stale-job
threshold must exceed the provider timeout. The retry budget is per
processing version; an authenticated retry starts a new version and preserves
prior transcript rows.

Provider order is configurable through
`TRANSCRIPTION_ROUTING_MODE`, `TRANSCRIPTION_PRIMARY_PROVIDER`,
`TRANSCRIPTION_BACKUP_PROVIDER`, and `TRANSCRIPTION_MANUAL_PROVIDER`. Automatic
fallback is limited to safe pre-processing rejections, rate/quota exhaustion,
provider-supported size rejection, and empty valid results. Authentication,
invalid media, DB failures, and uncertain submissions never trigger fallback.
Uncertain submissions are not retried by stale recovery or the student retry
route. Environment changes require a worker restart; queued lecture versions
are preserved.

Only English (`en`), Hindi (`hi`), Assamese (`as`), and automatic language
detection are offered by the upload API. Selected language is tied to the
processing version. Providers are called for transcription only; no automatic
translation is performed. Oversized input is chunked with FFmpeg in private
temporary storage and cleaned after processing.

Groq rate limits are organization-scoped and vary by account. Local daily
budgets are safety ceilings, not provider quota estimates. Cloudflare uses a
configurable neuron budget below its published 10,000/day free allocation,
with an initial 8,000/day cap and safety margin. Both providers require
explicit enablement, free-tier confirmation, credentials, and the external
processing gate; paid fallback or billing upgrade is not implemented. Groq's
actual billing eligibility must be verified by the account owner because the
provider's public model page lists usage pricing and the API does not expose a
free-plan attestation. Keep Groq disabled if its free status cannot be
confirmed. Cloudflare's direct payload limit is not documented for this
model; ClassSathi applies a conservative local body cap rather than claiming
the 10 MB Batch limit is a direct-request limit.

Cloudflare model documentation labels standard inference zero-retention, but
stateful/batch retention and operational-metadata terms differ. Groq account
data-retention terms, production maximum recording duration, codec
compatibility, and handling of recordings containing other people must be
reviewed before real student data is processed. Upload extensions/MIME pairs are
`.mp3`/`audio/mpeg`, `.wav`/`audio/wav` or `audio/x-wav`,
`.m4a`/`audio/mp4` or `audio/x-m4a`, and `.webm`/`audio/webm`.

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

### Current retrieval MVP (Phase 12.3)

`services/rag_service.py` now implements deterministic lexical retrieval.
Chunks are derived on demand from the lecture's current processing version:
the current-version transcript segments and the current-version notes that
belong to that transcript. No chunk table or migration is required. Transcript
chunks keep the contributing segment indexes and their `start_seconds` and
`end_seconds`; note chunks keep the persisted note-level `source_refs` and the
note ID.

Text is chunked into overlapping word-bounded passages (target 800 characters,
120-character overlap, tiny trailing fragments merged into the previous chunk).
Ranking uses BM25 term weighting with a boost for exact query-phrase matches,
excludes zero-relevance passages, uses original passage order as a deterministic
tie-breaker, and enforces a bounded `top_k` (maximum 10) and a total context
budget (4000 characters). Text normalization uses Unicode NFC and casefolding,
and tokenization keeps Unicode letters, combining marks, and digits, so Hindi
and Assamese text is not stripped by an English-only tokenizer.

Every retrieval is scoped to one lecture whose ownership is checked through
`lecture -> subject -> user` with the authenticated `user_id`. Retrieval for a
nonexistent or unowned lecture raises a domain not-found error. This is a
lexical MVP only. Semantic embeddings, vector search, and a vector database are
not implemented yet; the provider-neutral retrieval-store interface above
remains the future path for semantic retrieval.

### Grounded tutor answer generation (Phase 12.4)

`services/tutor_answer_service.py` answers one student question using only the
passages returned by `retrieve_lecture_context`. The question is trimmed and
validated (non-empty, no null characters, maximum 2000 characters). Retrieval
is always scoped to the authenticated user's requested lecture; the service
never bypasses `rag_service` with direct content queries. The service does not
persist messages and has no API route yet.

When retrieval returns no relevant passages, the service does not call the AI
provider. It returns a fixed response that says the available lecture material
does not contain enough relevant information, with `has_relevant_context` set to
false and an empty `source_refs` list.

When passages exist, the service labels them deterministically P1, P2, P3 and
builds the `prompts/tutor.txt` prompt. That prompt treats all passage text and
the student question as untrusted reference data, tells the model to ignore
embedded instructions, forbids invented facts or citations, requires at least
one citation when lecture material is used, and asks for the same language as
the question while keeping English, Hindi, and Assamese Unicode intact. The
provider-neutral `generate_structured_output` helper is reused with the
existing timeouts, temperature, and error types. The existing
transcription_external_processing_enabled privacy gate is respected: external
providers are not called when external processing is disabled, and the service
raises the existing `AIExternalProcessingDisabled` error. No new privacy
setting is added and no raw lecture text, question, answer, or credential is
logged.

Structured output must contain only `answer` and `cited_passage_ids`. The
service rejects blank or oversized answers (maximum 4000 characters), duplicate
citation IDs, citation IDs not present in the supplied passages, missing
citations when evidence was used, and malformed provider output by raising
`TutorAnswerInvalid`. Citation IDs are never copied into stored source
references. The service maps each validated ID back to the original
retrieval passage and builds safe JSON-compatible source references that
contain the passage ID, source type, original source references, time bounds,
segment IDs, and note/transcript IDs. No ranking scores, credentials, or user
IDs are returned. This grounding layer sits on top of the current lexical BM25
retrieval; semantic embedding search is not implemented yet.

## 5. File storage strategy

- **Local development:** use private files under `backend/uploads/`, excluded
  from source control except `.gitkeep`; use generated object keys, not
  submitted filenames as paths.
- **Storage interface:** `services/file_service.py` owns read/write/delete and
  authorization-aware object operations. Production implementation can use
  private object storage selected before deployment; no provider/bucket is
  selected. Never expose a public bucket or permanent public URL.
- Store file metadata/object key in the DB, not large audio bytes. Enforce
  extension/content-type pairing, actual signatures, size, and configured
  duration before enqueueing. Supported extensions are `.mp3`, `.wav`, `.m4a`,
  and `.webm`; upload size is capped at 100,000,000 bytes. `ffprobe` is required
  by the API host for audio-stream verification and duration metadata. The
  development duration default is 7,200 seconds, pending production approval.
- Retain recordings until their owner deletes the associated lecture. Lecture
  deletion removes the audio object and all associated private derived data.
  Cleanup is idempotent and retryable; failed storage deletion must not be
  reported as successful or cascade away the object key needed for retry.
- Production storage region, encryption, malware scanning, backup, object
  deletion guarantees, and production duration policy remain to be
  configured/selected. No production storage integration is configured.

## 6. Authentication approach

- Store Argon2 password hashes only. Keep JWT signing keys in deployment secret
  storage; validate issuer, audience, signature, expiry, and purpose.
- Approved password policy: 15-128 characters; preserve spaces and Unicode; do
  not require uppercase, lowercase, numeric, or special-symbol composition.
- **Operational defaults in the API contract:** 15-minute bearer access JWT
  kept in frontend memory; type-separated HS256 refresh JWT with 30-day expiry,
  stored only as a hash with its unique `jti` and family/rotation metadata in
  `user_sessions`; HttpOnly, Secure, SameSite refresh cookie; double-submit CSRF
  token for refresh/logout. Each refresh invalidates the previous credential.
  Logout revokes the current session; password change/deactivation revokes all.
- Refresh rotation uses a row lock and retains the original session family's
  30-day absolute expiry. Reuse of a rotated or revoked refresh JWT commits
  revocation of the family's active sessions before returning an error.
- Cookie defaults are `classsathi_refresh`, `classsathi_csrf`,
  `COOKIE_SECURE=false`, `COOKIE_SAMESITE=lax`, and `/api/v1/auth` for the
  refresh-cookie path. Production requires `COOKIE_SECURE=true` and explicit
  CORS origins; `SameSite=None` cannot be used without Secure. A CSRF token is
  returned separately from access credentials and mirrored in a readable
  cookie/header double-submit check.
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

**MVP decision:** `python -m app.workers.lecture_processor` runs as a separate
polling process and claims lecture work from persisted
`lectures.processing_status` fields. The API acknowledges accepted uploads and
the frontend polls `GET /lectures/{id}/processing`; an owner can request a
versioned retry for a failed lecture. Atomic conditional updates prevent
simultaneous claims. Provider calls happen outside short DB transactions;
transcript data and success status commit together. Retry only bounded
transient failures, persist a safe terminal failure, and recover stale
`transcribing` rows after a worker restart.

This MVP provides bounded at-least-once attempts, not durable exactly-once
execution: a worker can repeat a provider call after a crash. Transcript
versioning and the unique `(lecture_id, processing_version)` constraint make
persistence idempotent. Polling frequency, provider timeout, retry count,
retry delay, and stale-job threshold are configurable. Graceful shutdown waits
for an in-flight call to finish or time out.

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
  lightweight tests. Private local uploads and explicitly labeled fake/mock
  adapters are supported. Transcription defaults to `unconfigured`; the mock
  is limited to development/tests and never performs speech recognition.
  `.env.example` contains names/placeholders only; real `.env` files are
  ignored and never committed.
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

The additive `transcription_usage` ledger records provider/model, user,
lecture/version, chunk/attempt, language, estimated usage, provider-reported
usage when present, request IDs, outcome, and allowlisted rate-limit metadata.
`transcription_usage_buckets` atomically reserves per-student daily audio and
application-wide provider budget. Estimates are not labeled provider-confirmed.
No generic ledger for notes, embeddings, or other AI operations is implemented
in this phase. Never persist prompts, transcripts, generated content, or
credentials in usage accounting.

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
| Which LLM and embedding vendors/models, regions, terms, and retention settings? | Product owner/security lead | Before later AI phases |
| Which production private object-storage provider/region and deletion guarantee? | Technical lead/security lead | Before deployment |
| What production maximum recording duration should be configured? | Product/technical lead and chosen STT adapter | Before upload/STT release |
| What approved per-student transcription budget, Groq local ceiling, and usage-ledger retention period apply in production? | Product owner/technical lead | Before student launch |
| What exact production cookie domain/SameSite/CORS origins and credential policy fit the frontend deployment? | Frontend/backend leads and security owner | Before integration deployment |
| Email verification/reset, brute-force limits, and key rotation runbook? | Product/security owner | Before public release |
| Per-student classroom consent/notice workflow, backup retention, account-deletion policy, and Groq provider-side retention/deletion terms? | Product/privacy owner | Before external processing of real student data |
| What configurable rule thresholds/weights and flashcard scheduling parameters should launch with? | Product/learning lead | Before learning phases 12-14 |
| What IANA timezone validation library/source and DST policy are used? | Technical lead/product owner | Before revision planner |
| Which MySQL host/version, connection limits, and production backup/restore guarantees are available? | Technical lead/operations owner | Before Phase 2 migrations/deployment |
| Which default collation should MySQL text columns use, and should subject-name uniqueness be case-sensitive? | Product/technical lead | Before Phase 2 schema migrations |
| Which separate vector database or search solution, region, and retention terms will be used? | Technical lead/security lead | Before Phase 8 retrieval integration |
| Hosting provider/region, process sizing, secrets manager, backups, logs, alerts, and budget ceiling? | Technical lead/operations owner | Before deployment |
| CI/deployment manifests and operations runbook paths? | Technical lead | Before deployment |

The architecture decisions in this log are approved. Remaining entries are
implementation-time vendor, privacy, numeric policy, and deployment settings; they do
not reopen the approved MySQL/SQLAlchemy/PyMySQL stack, InnoDB/`utf8mb4`,
SQLite testing-only role, provider-neutral retrieval boundary, 100 MB upload
cap, lecture-deletion retention rule, timezone behavior, or three
service-module additions. Provider adapters in this phase were verified with
mocked responses only; no live provider integration test was run.

## 13. Rule-based learning gap detection (Phase 13.1)

This is a deterministic rule engine, not machine learning. It makes no AI or
external-service calls and uses no semantic topic classification.

- **Topic attribution source:** Quizzes, questions, and flashcards store no
topic name or topic identifier. The only reliable structured relation is
`Quiz.lecture_id` and `Flashcard.lecture_id`. The detector therefore treats
each owned lecture as one lecture-scoped topic: `topic_key` is
`lecture:<lecture UUID hex>`, `topic_name` is the persisted lecture title,
`subject_id` is the lecture's subject, and `scope_key = subject_id`. Quizzes
or flashcards without `lecture_id` are excluded. Question wording is never
used for topic inference.
- **Quiz evidence:** only answers from attempts owned by the user with
`QuizAttempt.status = 'submitted'`, an owned quiz, and a persisted non-null
`QuizAnswer.is_correct` value. Each `QuizAnswer.id` counts once. Unsubmitted,
rejected, and ungraded answers do not count.
- **Flashcard evidence:** all `FlashcardReview` rows owned by the user whose
flashcard is owned and linked to a lecture. All review history is used, not
`due_at`. Each review counts once. Ratings map to fixed scores: `again=0.0`,
`hard=0.5`, `good=0.75`, `easy=1.0`.
- **Mastery formula:** quiz signal is `correct / counted quiz answers`.
Flashcard signal is the mean rating score. If both signals have evidence,
`mastery = 0.6 * quiz + 0.4 * flashcard`. If only one signal has evidence,
that signal alone is used; a missing signal never contributes zero. Mastery
is rounded half-up to three decimal places (`NUMERIC(4,3)`).
- **Thresholds:** with enough evidence, weak is mastery below 0.500,
developing is 0.500 to below 0.750, and strong is 0.750 or higher.
- **Minimum evidence:** at least two counted observations (quiz answers plus
flashcard reviews) are needed to classify. Fewer observations return
`insufficient_evidence` with the provisional mastery score, not zero. Topics
with no evidence produce no result and no `TopicPerformance` row. Weak topics
set `weak_reason` to `low_quiz_accuracy` or `low_flashcard_recall`; other
classes set it to null.
- **Persistence:** the service upserts `TopicPerformance` by
`(user_id, scope_key, topic_key)`, updates the existing row on reruns,
preserves the latest `last_assessed_at` in UTC, and sets `updated_at` in UTC.
All writes share one transaction and roll back together on failure.
`subject_id` and `lecture_id` filters verify ownership and raise a not-found
service error for missing or unowned scopes.
- **Limitations:** topics are lecture-level proxies, not fine-grained
concepts; multiple lectures on one concept stay separate. There is no topic
taxonomy, so lecture titles are display names only and topic keys use lecture
UUIDs. Flashcard evidence is limited to cards linked to a lecture. No
recency decay, attempt-count weighting, or confidence model exists yet.

## 14. Personalized revision planning (Phase 14.1)

The planner consumes persisted data only. It does not run learning-gap
detection and makes no AI or external-service calls.

- **Task generation:** weak stored topics create a high-priority
`review_weak_topic` task on the current local date. Developing topics create a
normal-priority `review_developing_topic` task on the current local date.
Strong and insufficient-evidence topics create no task. Only owned
`TopicPerformance` rows whose `lecture:<UUID hex>` key resolves to an owned
lecture in the same subject are used; other keys are skipped.
- **Flashcard scheduling:** owned flashcards linked to an owned lecture with
`due_at` before the end of the planning horizon are grouped into one task per
lecture. Overdue cards (`due_at <= now`) create a high-priority
`review_flashcards_overdue` task on the current local date. Otherwise the
lecture creates a normal-priority `review_flashcards_upcoming` task on its
earliest local due date. Cards without lecture attribution are ignored, and
`due_at` (not review ratings) controls scheduling.
- **Planning period and timezone:** the period starts on the current date in
the user's stored IANA timezone and covers `horizon_days` calendar days,
default 7, minimum 1, maximum 30. An invalid stored timezone falls back to UTC.
All persisted instants remain UTC-aware. Task scheduling is deterministic:
tasks sort by scheduled date, priority (high first), source kind (topics
before flashcards), and stable source identifiers. At most 100 generated
tasks are kept per run.
- **Idempotency:** an active `RevisionPlan` is reused only when the owner,
subject scope, start date, and end date match. Existing generated tasks are
matched by stable source keys, not title text: `(topic_performance_id,
lecture_id)` for topic tasks and `lecture_id` with `topic_performance_id IS
NULL` for flashcard tasks, limited to the planner task types. Matched tasks
are left unchanged; missing tasks are appended in deterministic order. The
schema has no uniqueness constraint for these keys, so sequential calls are
idempotent but concurrent calls could race.
- **Completion and user edits:** existing tasks are never deleted or updated.
Completed/skipped status, `completed_at`, titles, dates, positions, and other
user-edited fields are preserved. If a topic or card schedule changes later,
the old task remains as generated; a different task type for the same topic
still matches the existing source, so no duplicate task is created. Obsolete
tasks are not removed in this phase.
- **Persistence:** the plan and new tasks are written in one transaction and
  rolled back together on failure. Plans for different subjects or periods can
  both stay active because the schema has no single-active-plan constraint.

## 15. Learning analytics service (Phase 15.1)

The analytics service is read-only. It reads existing owned records and uses
no AI calls, gap detection runs, revision-plan generation, or database writes.

- **Data sources and ownership:** every query is scoped to the authenticated
  `user_id`. Quizzes belong to their owner through `Quiz.user_id` and
  `QuizAttempt.user_id`; answers are included only through owned attempts.
  Flashcard reviews require both review and flashcard ownership. Revision
  tasks are included only through owned plans (`RevisionPlan.user_id`).
  `TopicPerformance` rows use `TopicPerformance.user_id`. An optional
  `subject_id` must belong to the user; an unknown or unowned subject raises a
  not-found service error.
- **Period and timezone:** supported `period_days` values are 7, 30, and 90,
  with a default of 30. The period is `period_days` inclusive local calendar
  days ending on the current date in the user's stored IANA timezone. UTC
  query bounds are the local-day start converted to UTC and the next local-day
  start after the end date converted to UTC; event windows are inclusive at
  the start and exclusive at the end. Invalid or empty stored timezones fall
  back to UTC, and the result reports the effective timezone and whether the
  fallback occurred. All-time periods are not supported in this phase.
  Timestamps passed as `now` must be timezone-aware.
- **Quiz metrics:** submitted attempts are owned `QuizAttempt` rows with
  `status = 'submitted'` and non-null `submitted_at` inside the period; expired
  and in-progress attempts are excluded. Graded questions count non-null
  `QuizAnswer.is_correct` values inside those submitted attempts. Accuracy is
  `correct_answers / graded_questions * 100`, rounded to two decimals. The
  persisted `score` is points (`1.00` per correct answer), not a percentage;
  average quiz percentage uses `score / question_count * 100` only for
  submitted attempts with non-null `score` and positive `question_count`, then
  averages those attempt percentages. Accuracy and average are null when no
  graded data exists.
- **Flashcard metrics:** reviews are owned reviews in the period whose
  flashcard is also owned. Ratings are grouped using the actual persisted
  values `again`, `hard`, `good`, and `easy`; absent ratings are zero counts.
  Distinct reviewed flashcards count distinct owned `flashcard_id` values in
  the same window. Due cards are owned cards with `due_at <= now`; overdue
  cards are owned cards with `due_at` before the start of the current local
  day. Due counts are current snapshots, not period-limited, and include
  owned cards without a lecture link.
- **Revision and learning-gap metrics:** revision progress counts all owned
  plan tasks, optionally filtered by plan subject, regardless of period:
  total, pending, completed, skipped, and completion percentage
  (`completed / total * 100`, or null when total is zero). Learning-gap counts
  classify stored owned `TopicPerformance` rows with the Phase 13 thresholds
  (insufficient evidence below 2 observations, weak below 0.500, developing
  below 0.750, strong at or above 0.750). Analytics never reruns detection or
  changes those rows. The overall gap distribution includes account-wide rows
  with null `subject_id`; subject breakdowns include only rows linked to an
  owned subject.
- **Subject breakdown and attribution:** owned subjects are ordered by name,
  then id. Quiz metrics for a subject require the quiz to link through
  `lecture_id` to an owned lecture in that owned subject. Flashcard metrics
  require the card to link through `lecture_id` to an owned lecture in that
  owned subject. Revision tasks require an owned plan whose `subject_id` is
  that owned subject, and topic rows must reference that owned subject.
  Unattributed records (null lecture, plan subject, or topic subject) remain
  in overall totals where owner-scoped but are excluded from subject rows and
  are never assigned to a subject by guesswork.
- **Activity timeline:** one bucket exists for every local calendar date in
  the period, including zero-activity days. Buckets count owned submitted quiz
  attempts by `submitted_at`, owned flashcard reviews by `reviewed_at`, and
  owned completed revision tasks by `completed_at`, all inside the UTC period
  bounds and converted to the effective timezone before assigning a date.
  Pending and skipped tasks and tasks without `completed_at` do not count.
  Timestamps are fetched in the period and bucketed in Python because portable
  SQL date conversion does not preserve arbitrary IANA timezones.
- **Empty data and limitations:** counts are zero when no records exist, while
  performance and completion metrics without a denominator are null rather
  than zero. A subject with no activity still appears with zero counts and
  null percentages. There is no separate attendance, study-time, lecture-view,
  or AI-usage metric in this service. Subject attribution depends on persisted
  lecture/subject links, timeline bucketing reads period timestamps into
  Python, and the schema has no timezone-aware SQL date grouping. No API route
  or migration is included in Phase 15.1.
