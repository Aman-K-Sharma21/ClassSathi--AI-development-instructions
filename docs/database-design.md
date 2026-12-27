# ClassSathi Database Design

## 1. Design principles

- MySQL with the InnoDB storage engine and `utf8mb4` is the primary relational
  database. SQLite is an optional lightweight testing alternative only.
- Use SQLAlchemy 2.x models and Alembic migrations; do not create production
  schema by calling `metadata.create_all()`.
- Use UUID primary keys represented by MySQL-compatible character columns,
  `DATETIME(6)` UTC timestamps, explicit foreign keys, bounded strings, and
  transactions for related state changes.
- Store normalized relational data for ownership, workflows, and scoring.
  JSON is reserved for bounded generated structures and provider-independent
  payloads, not for core relationships.
- Every private resource must be reached through authenticated ownership
  constraints. UUIDs are identifiers, not access controls.
- Record provider usage metadata (not prompts/content) so quotas and cost
  limits can be enforced and audited.
- Use `ON DELETE CASCADE` for private child data that has no independent
  retention value. Use `RESTRICT` where deletion would destroy records that
  must be retained for audit/analytics; account-deletion policy must be
  approved before production.

**Notation:** table `UUID` fields are logical UUIDs stored as
`CHAR(32) CHARACTER SET ascii COLLATE ascii_bin` using a SQLAlchemy UUID
abstraction configured for that MySQL representation; serialize them as
hyphenated UUID strings in APIs. All corresponding foreign-key columns must
use the identical MySQL type, character set, and collation. `DATETIME(6)`
stores UTC wall-clock values; services normalize to UTC before persistence and
restore UTC awareness when reading. `BOOLEAN` maps to MySQL `TINYINT(1)`;
`NUMERIC(p,s)` maps to `DECIMAL(p,s)`; `JSON` means MySQL's native JSON type.
`TEXT`, `VARCHAR(n)`, `INTEGER`, `BIGINT`, and `DATE` use their corresponding
MySQL types. No vector type or vector index is part of this relational schema.
SQLite mappings are only for lightweight tests. `PK` = primary key, `FK` =
foreign key, `UQ` = unique.

### MySQL connection and table configuration

The application connects through SQLAlchemy 2.x using the PyMySQL driver and
the `mysql+pymysql` dialect. The deployment connection is supplied as the
`DATABASE_URL` environment variable from a secret manager or protected runtime
configuration; never commit a credential-bearing URL or log it. Its URL shape
is:

```text
mysql+pymysql://<user>:<url-encoded-password>@<host>:3306/<database>?charset=utf8mb4
```

Construct the URL from separate environment values with SQLAlchemy
`URL.create()` using driver name `mysql+pymysql`, username, password, host,
port, database, and `query={"charset": "utf8mb4"}` where possible, so reserved
characters in credentials are encoded safely. The example is a template, not
configured credentials.

All production tables use `ENGINE=InnoDB DEFAULT CHARSET=utf8mb4`. Use a MySQL
release that enforces `CHECK` constraints (MySQL 8.0.16 or later is the design
baseline); confirm the exact server/hosted version before migrations. Configure
database sessions and application timestamp conversion for UTC. SQLite must
not be treated as the production database or as proof of MySQL migration
compatibility.

## 2. Essential MVP tables

### `users` — essential

Purpose: account identity, password verification, and profile.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `email` | VARCHAR(320) | required; normalized lowercase; UQ |
| `password_hash` | VARCHAR(512) | required Argon2 encoded hash; never return |
| `display_name` | VARCHAR(120) | required |
| `timezone` | VARCHAR(64) | required IANA timezone; default `UTC` |
| `is_active` | BOOLEAN | required, default true |
| `created_at`, `updated_at` | DATETIME(6) | required, UTC |

Indexes: UQ on `email`. Do not store plaintext password, access JWT, provider
credential, or unnecessary demographic information.

### `user_sessions` — essential for refresh/revocation

Purpose: revoke/rotate refresh credentials and record active login sessions.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK; session identifier |
| `user_id` | UUID | FK `users.id` ON DELETE CASCADE |
| `family_id` | UUID | required; groups refresh-token rotations |
| `jti` | VARCHAR(128) | required; unique refresh JWT identifier |
| `refresh_token_hash` | VARCHAR(128) | required SHA-256 hash of the signed refresh JWT; never raw token |
| `created_at`, `expires_at` | DATETIME(6) | required |
| `last_used_at`, `revoked_at` | DATETIME(6) | nullable |
| `replaced_by_session_id` | UUID | nullable self-FK; rotation lineage |

Constraints/indexes: UQ `jti` and `refresh_token_hash`; indexes
`(user_id, revoked_at, expires_at)`, `(family_id, revoked_at)`, and `expires_at`.
Refresh JWTs are type-separated from access JWTs. Refresh rotation invalidates
the old session in the same transaction that creates its successor. Reuse
detection can locate and revoke the token family using `family_id`; token
issuance and rotation routes are implemented in a later phase. Use the
configured 30-day refresh expiry. User-agent details are not stored.

### `subjects` — essential

Purpose: a user's course/subject collection.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `user_id` | UUID | FK `users.id` ON DELETE CASCADE |
| `name` | VARCHAR(120) | required |
| `description` | TEXT | nullable |
| `color` | VARCHAR(16) | nullable presentation value |
| `created_at`, `updated_at` | DATETIME(6) | required |

Constraints / indexes: UQ `(user_id, name)` for MVP; index `(user_id,
updated_at)`. ORM index direction stays implicit because Alembic's MySQL
inspector compares the indexed columns but does not preserve sort direction;
MySQL can scan the composite index in reverse for descending date ordering.
Product approval is needed if duplicate subject names or soft deletion should
be allowed.

### `lectures` — essential

Purpose: metadata, private audio object reference, and current processing state.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `subject_id` | UUID | FK `subjects.id` ON DELETE CASCADE |
| `title` | VARCHAR(200) | required |
| `description` | TEXT | nullable |
| `recorded_at` | DATETIME(6) | nullable |
| `audio_object_key` | VARCHAR(512) | nullable until uploaded; generated private key |
| `audio_content_type` | VARCHAR(128) | nullable; server-detected actual type |
| `audio_size_bytes` | BIGINT | nullable, positive when present |
| `audio_duration_seconds` | INTEGER | nullable, positive when known |
| `processing_language` | VARCHAR(16) | nullable `en`, `hi`, or `as`; null requests auto-detection |
| `processing_status` | VARCHAR(32) | required; default `awaiting_upload` |
| `processing_stage` | VARCHAR(32) | nullable internal stage |
| `processing_attempt` | INTEGER | required, default 0 |
| `processing_version` | INTEGER | required, default 1; idempotency/version marker |
| `processing_error_code` | VARCHAR(64) | nullable, safe public code |
| `processing_updated_at` | DATETIME(6) | nullable |
| `created_at`, `updated_at` | DATETIME(6) | required |

Constraints/indexes: check status against API enum; check sizes/duration are
positive or null; enforce `audio_size_bytes <= 100000000` for accepted audio
(100 MB, decimal); UQ `audio_object_key` when not null; index `(subject_id,
created_at)` and `(processing_status, processing_updated_at)` for lists
and worker claims. Owner is derived through `subjects.user_id`; every query
must enforce it. If composite owner FKs are adopted, add `subjects` UQ
`(id,user_id)` and matching owner columns/FKs consistently in child tables.
Audio retention has no time-based expiry: keep the object until the owner
deletes the lecture. The configured maximum duration and accepted extensions
are validated at upload but need not be duplicated as per-row policy fields.

### `transcripts` — essential

Purpose: normalized transcription result for a lecture processing version.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `lecture_id` | UUID | FK `lectures.id` ON DELETE CASCADE |
| `processing_version` | INTEGER | required |
| `text` | TEXT | required transcript |
| `language` | VARCHAR(16) | nullable language code |
| `segments` | JSON | required bounded array of `{start_seconds,end_seconds,text}` |
| `provider` | VARCHAR(64) | nullable non-secret provider name |
| `created_at` | DATETIME(6) | required |

Constraints/indexes: UQ `(lecture_id, processing_version)`; index
`(lecture_id, created_at)`. Do not store credentials or full raw provider
payload by default. Segment start must be nonnegative and end greater than
start; validate in schema/service and as DB checks where portable.

### `notes` — essential

Purpose: generated study notes tied to a transcript version.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `lecture_id` | UUID | FK `lectures.id` ON DELETE CASCADE |
| `transcript_id` | UUID | FK `transcripts.id` ON DELETE CASCADE |
| `processing_version` | INTEGER | required |
| `summary` | TEXT | required |
| `key_points` | JSON | required bounded array |
| `definitions` | JSON | required bounded array |
| `source_refs` | JSON | required bounded time/source references |
| `created_at`, `updated_at` | DATETIME(6) | required |

Constraints/indexes: UQ `(lecture_id, processing_version)`; index
`(lecture_id, created_at)`. AI-generated structures must validate before
insert; model output never chooses the owner or foreign keys.

### `document_chunks` — essential for lecture-grounded tutor

Purpose: bounded, citeable relational chunk text and metadata; vector/search
index storage is selected separately during AI/RAG implementation.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `lecture_id` | UUID | FK `lectures.id` ON DELETE CASCADE |
| `transcript_id` | UUID | FK `transcripts.id` ON DELETE CASCADE |
| `chunk_index` | INTEGER | required, zero-based |
| `text` | TEXT | required, bounded chunk |
| `start_seconds`, `end_seconds` | NUMERIC(10,3) | nullable source range |
| `retrieval_ref` | VARCHAR(512) | nullable opaque reference in the selected retrieval/search backend |
| `embedding_model` | VARCHAR(128) | nullable model/version identifier |
| `content_hash` | VARCHAR(64) | required deterministic chunk/version hash |
| `created_at` | DATETIME(6) | required |

Constraints/indexes: UQ `(transcript_id, chunk_index)`; index
`(lecture_id, transcript_id)`; optional UQ `(transcript_id, content_hash)`.
The owning user is derived via `lecture -> subject -> user`; relational reads
must enforce that ownership. The separate retrieval/search adapter must filter
by authenticated owner and selected subject before ranking, and return stable
chunk IDs. Verify every returned ID again through a MySQL ownership-scoped
query before sending content to the tutor. Keep provider-specific vector
representation, indexes, and query syntax outside the relational schema.
SQLite tests may use a fake retrieval adapter; no SQLite vector-ranking
fallback is assumed.

Implementation note (Phase 12.3): this table is not created yet. The current
retrieval MVP derives bounded lexical chunks on demand in
`services/rag_service.py` from the lecture's current-version transcript and
current-version notes, preserving segment timestamps and note source
references. It performs BM25 lexical ranking without embeddings or a vector
store. Persisting chunks and embeddings remains a future change only when
semantic retrieval is implemented.

### `chat_sessions` — essential for persisted tutor conversations

Purpose: conversation metadata and explicit lecture/subject context.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `user_id` | UUID | FK `users.id` ON DELETE CASCADE |
| `subject_id` | UUID | required FK `subjects.id` ON DELETE CASCADE |
| `title` | VARCHAR(160) | nullable |
| `created_at`, `updated_at` | DATETIME(6) | required |

Constraints/indexes: index `(user_id, updated_at DESC)`. Verify the subject
owner equals `user_id` before create/update and retrieval. The MVP requires
exactly one subject scope per chat; arbitrary global retrieval is not allowed.

### `chat_messages` — essential

Purpose: ordered user/assistant turns with validated references.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `chat_session_id` | UUID | FK `chat_sessions.id` ON DELETE CASCADE |
| `role` | VARCHAR(16) | required, `user` or `assistant` |
| `content` | TEXT | required, bounded |
| `citations` | JSON | nullable validated list of chunk/lecture/time references |
| `created_at` | DATETIME(6) | required |

Constraints/indexes: index `(chat_session_id, created_at, id)`. Citations are
validated against the retrieval candidates at write time. Do not return or
accept internal prompt/system messages as user messages.

### `quizzes` — essential

Purpose: generated or curated quiz metadata and source ownership.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `user_id` | UUID | FK `users.id` ON DELETE CASCADE |
| `lecture_id` | UUID | nullable FK `lectures.id` ON DELETE CASCADE |
| `title` | VARCHAR(200) | required |
| `status` | VARCHAR(24) | required, e.g. `ready` |
| `generation_version` | INTEGER | required |
| `created_at`, `updated_at` | DATETIME(6) | required |

Constraints/indexes: index `(user_id, created_at DESC)` and
`(lecture_id, created_at DESC)`. Verify lecture ownership matches `user_id`.
Do not expose answer keys in ordinary quiz reads.

### `questions` — essential

Purpose: validated question content and authoritative scoring key.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `quiz_id` | UUID | FK `quizzes.id` ON DELETE CASCADE |
| `position` | INTEGER | required, nonnegative |
| `question_type` | VARCHAR(24) | required; MVP `multiple_choice`, future `short_answer` only after scoring policy approval |
| `prompt` | TEXT | required |
| `options` | JSON | nullable bounded list |
| `correct_answer` | JSON | required private scoring data |
| `explanation` | TEXT | nullable |
| `source_refs` | JSON | nullable validated lecture references |

Constraints/indexes: UQ `(quiz_id, position)`; index `(quiz_id, position)`.
Never serialize `correct_answer` in the general quiz response schema.

### `quiz_attempts` — essential

Purpose: one user's attempt at a quiz and server-calculated outcome.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `quiz_id` | UUID | FK `quizzes.id` ON DELETE CASCADE |
| `user_id` | UUID | FK `users.id` ON DELETE CASCADE |
| `status` | VARCHAR(24) | required: `in_progress`, `submitted`, `expired` |
| `started_at` | DATETIME(6) | required |
| `submitted_at` | DATETIME(6) | nullable |
| `score` | NUMERIC(5,2) | nullable, server-calculated points (`1.00` per correct answer; divide by `question_count` for percentage) |
| `correct_count`, `question_count` | INTEGER | nullable until submitted |

Constraints/indexes: index `(user_id, started_at DESC)`, `(quiz_id,
started_at DESC)`. Verify quiz ownership/access before starting. Unique
`(id,user_id)` may be used for owner-aware composite FKs.

### `quiz_answers` — essential

Purpose: submitted response and correctness for one question in one attempt.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `attempt_id` | UUID | FK `quiz_attempts.id` ON DELETE CASCADE |
| `question_id` | UUID | FK `questions.id` ON DELETE CASCADE |
| `answer` | JSON | required user response |
| `is_correct` | BOOLEAN | required, server-calculated |
| `points_awarded` | NUMERIC(6,2) | required, server-calculated |
| `answered_at` | DATETIME(6) | required |

Constraints/indexes: UQ `(attempt_id, question_id)`; index
`(question_id, is_correct)`. Verify the question belongs to the attempt's quiz;
never accept `is_correct` or `points_awarded` from the client.

### `flashcards` — essential

Purpose: generated question/answer cards, source, and current due scheduling.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `user_id` | UUID | FK `users.id` ON DELETE CASCADE |
| `lecture_id` | UUID | nullable FK `lectures.id` ON DELETE CASCADE |
| `front` | TEXT | required |
| `back` | TEXT | required |
| `source_refs` | JSON | nullable validated lecture references |
| `interval_days` | INTEGER | required, default 0 |
| `ease_factor` | NUMERIC(4,2) | required, default 2.50; bounded by service |
| `due_at` | DATETIME(6) | required; generated cards are due immediately |
| `created_at`, `updated_at` | DATETIME(6) | required |

Constraints/indexes: index `(user_id, due_at)` and `(lecture_id, created_at)`.
Verify lecture ownership matches user.

### `flashcard_reviews` — essential

Purpose: append-only history of review ratings and scheduling inputs.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `flashcard_id` | UUID | FK `flashcards.id` ON DELETE CASCADE |
| `user_id` | UUID | FK `users.id` ON DELETE CASCADE |
| `idempotency_key` | VARCHAR(64) | required UUID supplied by client |
| `rating` | VARCHAR(16) | required, initially `again`, `hard`, `good`, `easy` |
| `reviewed_at` | DATETIME(6) | required |
| `interval_days_after` | INTEGER | required, service-calculated |
| `due_at_after` | DATETIME(6) | required, service-calculated |

Constraints/indexes: UQ `(user_id, idempotency_key)`; index `(user_id, reviewed_at DESC)` and
`(flashcard_id, reviewed_at DESC)`. Verify card ownership; updates to current
card scheduling and insertion of review event are one transaction.

### `topic_performance` — essential for weak-topic/revision MVP

Purpose: explainable per-user mastery summary derived from completed activity.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `user_id` | UUID | FK `users.id` ON DELETE CASCADE |
| `subject_id` | UUID | nullable FK `subjects.id` ON DELETE CASCADE |
| `scope_key` | CHAR(32) CHARACTER SET ascii COLLATE ascii_bin | required; subject UUID hex or reserved all-zero UUID for account-wide scope |
| `topic_key` | VARCHAR(160) | required normalized topic |
| `mastery_score` | NUMERIC(4,3) | required 0..1, calculated by service |
| `evidence_count` | INTEGER | required, default 0 |
| `weak_reason` | VARCHAR(64) | nullable explainable reason |
| `last_assessed_at` | DATETIME(6) | nullable |
| `updated_at` | DATETIME(6) | required |

Constraints/indexes: UQ `(user_id, scope_key, topic_key)`; index
`(user_id, mastery_score)`. `scope_key` is the canonical non-null uniqueness
scope derived from `subject_id`; use the reserved all-zero UUID only when
`subject_id` is null, and reject that reserved value as a real subject ID.
Validate the mapping in the service and migration so MySQL's behavior of
allowing multiple `NULL` values in a unique index cannot permit duplicate
account-wide topics. Verify subject ownership.

The existing schema stores no topic taxonomy or topic field on quizzes,
questions, or flashcards. Those rows link only to a lecture. Phase 13.1
therefore uses subject-scoped, lecture-level topics with
`scope_key = subject_id` and `topic_key = 'lecture:<lecture UUID hex>'`.
`topic_key` remains an arbitrary normalized service key; no migration is
needed for this use.

### `revision_plans` — essential for personalized planning

Purpose: user plan for a date range and optional exam/target date.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `user_id` | UUID | FK `users.id` ON DELETE CASCADE |
| `subject_id` | UUID | nullable FK `subjects.id` ON DELETE SET NULL; optional plan scope |
| `title` | VARCHAR(160) | required |
| `start_date`, `end_date` | DATE | required, end not before start |
| `target_date` | DATE | nullable |
| `status` | VARCHAR(24) | required: `active`, `completed`, `archived` |
| `created_at`, `updated_at` | DATETIME(6) | required |

Constraints/indexes: index `(user_id, status, start_date)` and optional
`(subject_id, start_date)`. Verify subject ownership matches `user_id`. One
active plan per user may be enforced only if product behavior is approved.
Phase 14.1 reuses an active plan only when owner, subject scope, `start_date`,
and `end_date` match, so multiple active plans can exist for different
periods or scopes.

### `revision_tasks` — essential

Purpose: ordered, actionable tasks tied to a plan and optionally a topic or
lecture.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `revision_plan_id` | UUID | FK `revision_plans.id` ON DELETE CASCADE |
| `topic_performance_id` | UUID | nullable FK `topic_performance.id` ON DELETE SET NULL |
| `lecture_id` | UUID | nullable FK `lectures.id` ON DELETE SET NULL |
| `title` | VARCHAR(200) | required |
| `task_type` | VARCHAR(32) | required e.g. `review_notes`, `quiz`, `flashcards` |
| `scheduled_for` | DATE | required |
| `status` | VARCHAR(24) | required: `pending`, `completed`, `skipped` |
| `position` | INTEGER | required, nonnegative |
| `completed_at` | DATETIME(6) | nullable |
| `created_at`, `updated_at` | DATETIME(6) | required |

Constraints/indexes: index `(revision_plan_id, scheduled_for, position)` and
`(revision_plan_id, status)`. Verify every optional related resource belongs
to the plan owner before insertion or update. Phase 14.1 matches existing
tasks by stable foreign keys (`topic_performance_id` plus `lecture_id` for
topic tasks; `lecture_id` for flashcard tasks) and task type. There is no
unique constraint on these generated-source combinations, so sequential
regeneration is idempotent in one transaction; concurrent planner calls need
application locking or a future product-approved constraint.

### `transcription_usage` — provider request ledger

Purpose: record one row per provider/chunk attempt, reserve estimated usage
before submission, and retain sanitized outcomes and rate-limit metadata.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `request_identifier` | UUID | unique ClassSathi correlation ID |
| `user_id`, `lecture_id` | UUID | cascading FKs to owner and lecture |
| `provider`, `model` | VARCHAR | non-secret provider and model identifiers |
| `language` | VARCHAR(16) | requested `en`, `hi`, `as`, or null for detection |
| `audio_duration_seconds` | NUMERIC(12,3) | estimated chunk duration |
| `processing_version`, `attempt_number`, `chunk_index` | INTEGER | processing/request idempotency key |
| `usage_date` | DATE | UTC accounting day |
| `usage_unit` | VARCHAR(32) | `audio_seconds` for Groq; `neurons` for Cloudflare |
| `estimated_usage_units` | NUMERIC(14,3) | local reservation estimate, never provider-confirmed |
| `actual_usage_units`, `actual_usage_source` | NUMERIC / VARCHAR | nullable; populated only when reported by provider |
| `provider_request_id` | VARCHAR(128) | nullable provider correlation ID |
| `outcome` | VARCHAR(24) | `reserved`, `succeeded`, `empty`, `rejected`, `failed`, `uncertain`, or `released` |
| `safe_error_code` | VARCHAR(64) | nullable sanitized error code |
| `rate_limit_metadata` | JSON | allowlisted rate/usage headers only |
| `created_at` | DATETIME(6) | required UTC |

The request ID is unique, and `(lecture_id, processing_version, provider,
chunk_index, attempt_number)` is unique. Provider request IDs are not used for
blind retries. No transcript, audio, credential, raw response body, or private
audio path is stored in this ledger. A missing provider-reported usage value
remains null; local estimates are never presented as actual usage.

### `transcription_usage_buckets` — concurrent quota reservations

Purpose: serialize daily per-student and application-wide reservations.

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | UUID | PK |
| `scope_key` | VARCHAR(64) | `user:<UUID>` or `application` |
| `user_id` | UUID | nullable FK for per-student buckets; cascade on user deletion |
| `provider` | VARCHAR(32) | `all` for student audio, otherwise provider name |
| `usage_unit` | VARCHAR(32) | daily accounting unit |
| `usage_date` | DATE | UTC reset date |
| `reserved_units`, `consumed_units` | BIGINT | nonnegative atomic counters |
| `blocked_until` | DATETIME(6) | nullable provider rate-limit cooldown |

Unique key `(scope_key, provider, usage_unit, usage_date)` ensures one bucket
per quota scope. Reservations update counters conditionally in a transaction;
success and uncertain outcomes consume reserved capacity, while confirmed
pre-submission rejection releases it. Provider quota exhaustion does not
rewrite provider usage as known; it can block that provider until a reported
reset time. Budgets are operator-configured and provider limits remain
account-specific.

Migration `4ef7cabe9d26` adds `lectures.processing_language` and these two
tables without rewriting earlier revisions or removing the existing
application tables.

## 3. Relationships

```mermaid
erDiagram
    USERS ||--o{ USER_SESSIONS : has
    USERS ||--o{ SUBJECTS : owns
    SUBJECTS ||--o{ LECTURES : contains
    LECTURES ||--o{ TRANSCRIPTS : produces
    LECTURES ||--o{ NOTES : summarizes
    TRANSCRIPTS ||--o{ NOTES : source
    TRANSCRIPTS ||--o{ DOCUMENT_CHUNKS : indexed_as
    USERS ||--o{ CHAT_SESSIONS : owns
    CHAT_SESSIONS ||--o{ CHAT_MESSAGES : contains
    USERS ||--o{ QUIZZES : owns
    QUIZZES ||--o{ QUESTIONS : contains
    QUIZZES ||--o{ QUIZ_ATTEMPTS : attempted
    USERS ||--o{ QUIZ_ATTEMPTS : submits
    QUIZ_ATTEMPTS ||--o{ QUIZ_ANSWERS : records
    QUESTIONS ||--o{ QUIZ_ANSWERS : answered
    USERS ||--o{ FLASHCARDS : owns
    FLASHCARDS ||--o{ FLASHCARD_REVIEWS : reviewed
    USERS ||--o{ TOPIC_PERFORMANCE : tracks
    USERS ||--o{ REVISION_PLANS : plans
    USERS ||--o{ AI_USAGE_EVENTS : incurs
    SUBJECTS o|--o{ REVISION_PLANS : scopes
    REVISION_PLANS ||--o{ REVISION_TASKS : contains
```

## 4. Ownership enforcement and deletion

1. Authenticate and resolve the actor before querying private data.
2. Scope SQL by actor and resource ID in the same query where practical:
   `SELECT ... WHERE id = :resource_id AND owner_id = :actor_id`, or join
   through the owning subject/plan/quiz and constrain its user ID.
3. Check every nested relationship: a valid lecture ID is insufficient unless
   the lecture's subject belongs to the actor. A quiz attempt must use a quiz
   the actor can access; an answer must reference a question in that attempt's
   quiz.
4. Return `404` for both unknown and non-owned private IDs. Do not expose
   another user's titles, existence, processing state, or citation.
5. Consider composite FKs with owner IDs for high-risk cross-owner links. The
   application query check is mandatory regardless.
6. On lecture deletion, delete the private audio through the storage interface
   and cascade transcript, notes, chunks/embeddings, quizzes/attempts,
   flashcards/reviews, and chat messages citing that lecture. If object deletion
   fails, preserve the lecture and derived rows and return a retryable failure.
   The operation must be idempotent if the object is already absent. Deleting a
   subject applies this workflow to each child lecture.
7. On subject deletion, first idempotently delete each child lecture's audio
   through the storage interface. Commit the subject/child DB cascade only
   after every object deletion succeeds; if any fails, preserve the subject
   rows and allow a safe retry (already-absent objects count as deleted).
   Remove chats scoped to the subject. A database cascade alone is not
   successful lecture deletion.
8. On user deletion, revoke sessions first and apply the approved retention
   policy. MVP default proposal is cascade deletion of private study records
   and asynchronous deletion of stored objects, but backups/provider copies
   require separate retention rules and human approval.
9. Usage events are private account data and cascade with their user. Retain
   only minimized accounting fields for the approved period.
10. Use `ON DELETE SET NULL` only for optional historical references where the
   record still makes sense without its source. Use `RESTRICT` for any future
   legal/audit retention rule.

Avoid soft deletion in MVP unless restore/audit behavior is a requirement.
Before adding it, define whether deleted resources disappear immediately from
search, analytics, and RAG.

## 5. Optional future improvements

These are not required for the hackathon MVP:

- `processing_jobs` for durable job history, retry schedules, worker leases,
  and multiple independent operations per lecture.
- Alternative retrieval/search backends after the AI/RAG phase selects and
  measures an initial provider; each requires privacy and deployment review.
- `audit_events` for compliance/security investigations, with explicit content
  minimization and retention.
- `classrooms`, memberships, roles, and shared materials; these require a
  different ownership/authorization model.
- `outbox_events` if job enqueueing must be atomic with DB writes across a
  separate broker.

## 6. Portability and migration notes

- Use SQLAlchemy UUID and JSON abstractions. MySQL is authoritative for
  production schema and migration tests; SQLite is only for the explicitly
  portable lightweight test subset.
- MySQL UUID fields map to `CHAR(32)` with ASCII/binary collation; all FK pairs
  must match exactly. MySQL `DATETIME(6)` values are UTC by application
  convention, not timezone-aware database values.
- Create every table with InnoDB and `utf8mb4`. Keep indexed strings bounded;
  verify composite index byte lengths against the selected MySQL version and
  row format. MySQL `JSON` values are not ordinary index columns; use explicit
  generated/expression-column designs only when a query requires them.
- MySQL permits multiple `NULL` values in a unique index. Use non-null
  canonical scope keys where uniqueness must also cover global/null scopes.
- MySQL DDL may auto-commit. Test each Alembic revision against the supported
  MySQL version, including failed-upgrade recovery; SQLite success alone does
  not establish migration compatibility.
- Keep UTC instants in `DATETIME(6)`; store user-local scheduling as `DATE`
  plus the user's validated IANA timezone at calculation time.
- Migration tests must create an empty DB, upgrade to head, exercise key
  constraints, and (where supported) downgrade in a disposable environment.
- Never edit an applied migration; add a new revision and test it against a
  representative existing database.
