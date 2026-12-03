# RAS Database Reference

> Schema, relations, job status machine, queries and data lifecycle.
>
> Source: repository Talentgum, commit cccd068 (branch local/main-with-replayed-fix). Inspected 2026-11-09. Generated from the same source as `DEVELOPER_GUIDE.html` and
> `DEVELOPER_GUIDE_ASCII.txt`; section numbers (for example "section 9.6") refer to that guide.

## 7. Database Documentation

### 7.1 Technology and schema management

- **ORM**: SQLAlchemy 2.0 declarative models in `ras/service/db.py`.
- **Engines**: SQLite locally (`sqlite:///<RAS_DATA_DIR>/ras.db`), PostgreSQL 16 on AWS
  (`postgresql+psycopg://...`, `sslmode=require` by default when built from `RAS_DB_HOST`).
- **Migrations**: **none** (no Alembic). `make_session_factory()` runs `Base.metadata.create_all()` on every
  start, which creates missing tables but **never alters existing ones**. On PostgreSQL this runs under
  `pg_advisory_xact_lock(7242001)`. A database whose `assessments` table lacks `tenant_id` (pre-tenant schema)
  is refused with `SchemaError`. `SCHEMA_VERSION = 2` is declared but not read anywhere.
- **Seed**: the `local` tenant ("Local development") is inserted if missing.
- Timestamps are naive UTC (`now()` strips tzinfo).

### 7.2 Entity-relationship diagram

```text
 +-------------+ 1     n +--------------+
 | tenants     |---------| api_keys     |   FK api_keys.tenant_id -> tenants.id
 | id (PK)     |         | id (PK)      |
 | name        |         | key_hash UQ  |
 +------+------+         | prefix,label |
        |                | revoked_at   |
        | tenant_id      +--------------+
        | (logical, no FK on the tables below)
        v
 +--------------+ 1    n +---------------+ n    1 +-------------+
 | songs        |........| references    |--------| files       |   FK references.file_id -> files.id
 | pk (PK)      | song_id| id (PK)       | file_id| id (PK)     |
 | tenant_id    |        | tenant_id     |        | tenant_id   |
 | song_id      |        | song_id       |        | sha256      |
 | title        |        | version       |        | kind        |  audio | reference
 | UQ(tenant,   |        | sha256,n_notes|        | key, size   |
 |    song_id)  |        | n_measures,bpm|        | deleted_at  |
 +------+-------+        | warnings JSON |        +------+------+
        :                | UQ(tenant,    |               | 1
        :                |  song,version)|               |
        :                +---------------+               | recording_file_id (FK)
        : song_id + reference_version (logical)          | n
        :......................................+---------+-----------+ 1      n +-------------+
                                               | assessments          |----------| reviews     |
 +---------------+  rubric_id + rubric_version | id (PK) "asm_..."    |  FK      | id (PK)     |
 | rubrics       |.............................| tenant_id, song_id   |          | tenant_id   |
 | id (PK)       |   (logical)                 | reference_version    |          | assessment_ |
 | tenant_id     |                             | rubric_id/_version   |          |   id (FK)   |
 | rubric_id     |                             | student_id, ext_ref  |          | reviewer    |
 | version       |                             | status, attempts     |          | corrections |
 | body JSON     |                             | result JSON          |          | teacher_    |
 | UQ(tenant,    |                             | total_score, conf.   |          |   scores    |
 |  rubric,ver)  |                             | idempotency_key      |          | overall_    |
 +---------------+                             | UQ(tenant, idem_key) |          |   score     |
                                               +----------+-----------+          +-------------+
 +--------------------+  assessment_ids JSON (logical)    :
 | teacher_profiles   |...................................:
 | id, tenant_id,     |   song_id + reference_version (logical)
 | song_id, ref_ver,  |
 | profile JSON       |                    +-------------+
 +--------------------+                    | audit_log   |  tenant_id, actor, action, resource, detail, at
                                           +-------------+
 legend:  ----- real foreign key      ..... logical link enforced by services.py, not by the database
```

### 7.3 Tables

#### tenants

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | String(64) | PK | slug, e.g. `local`, `talentgum` |
| `name` | String(255) | | display name |
| `created_at` | DateTime | default now | |

#### api_keys

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | Integer | PK, autoincrement | |
| `tenant_id` | String | FK `tenants.id`, index | |
| `key_hash` | String(64) | unique | SHA-256 hex of the full key |
| `prefix` | String(12) | | first 12 chars (`ras_` + 8), used for revocation and as audit `actor` |
| `label` | String(128) | default "" | |
| `created_at` | DateTime | default now | |
| `revoked_at` | DateTime | nullable | non-null = revoked |

#### files

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | String(40) | PK | `file_<16 hex>` |
| `tenant_id` | String(64) | index | |
| `sha256` | String(64) | index | content hash |
| `filename` | String(255) | | original base name |
| `kind` | String(16) | | `audio` or `reference` |
| `size` | Integer | | bytes |
| `key` | String(255) | | object key `tenants/<t>/<kind>/<sha[:2]>/<sha><ext>` |
| `created_at` | DateTime | default now | |
| `deleted_at` | DateTime | nullable | bytes removed by retention or erasure; reads return 410 |

Several `files` rows can share one `key` (same bytes uploaded twice by one tenant); bytes are deleted only
when no live row points at the key.

#### songs

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `pk` | Integer | PK, autoincrement | |
| `tenant_id` | String(64) | index; UQ(`tenant_id`,`song_id`) | |
| `song_id` | String(64) | | public id (slug) |
| `title` | String(255) | | |
| `created_at` | DateTime | default now | |

#### references (immutable versions)

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | Integer | PK | |
| `tenant_id` | String(64) | index; UQ(`tenant_id`,`song_id`,`version`) | |
| `song_id` | String(64) | | |
| `version` | Integer | | 1, 2, 3... per song |
| `file_id` | String | FK `files.id` | the MXL/MIDI |
| `sha256` | String(64) | | hash of the reference file |
| `n_notes`, `n_measures` | Integer | | parsed at upload |
| `bpm` | Float | | tempo used at upload (override, score tempo, or 100 default) |
| `warnings` | JSON list | | e.g. `no_tempo_in_score_using_100_bpm` |
| `created_at` | DateTime | | |

#### rubrics (immutable versions)

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | Integer | PK | |
| `tenant_id` | String(64) | index; UQ(`tenant_id`,`rubric_id`,`version`) | |
| `rubric_id` | String(64) | index | from the rubric JSON |
| `version` | Integer | | assigned by the server (max + 1); the JSON's own `version` is overwritten |
| `body` | JSON | | the validated rubric, `by_alias` (map key `from`) |
| `created_at` | DateTime | | |

#### teacher_profiles

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | Integer | PK | newest per (tenant, song, version) is used |
| `tenant_id`, `song_id` | String(64) | index | |
| `reference_version` | Integer | | |
| `assessment_ids` | JSON list | | the teacher recordings pooled |
| `profile` | JSON | | `ras.core.profile.build_profile()` output (incl. `reference_sha256`, `tempo_bpm`, `recordings`) |
| `created_at` | DateTime | | |

#### assessments (also the job queue)

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | String(40) | PK | `asm_<16 hex>` |
| `tenant_id` | String(64) | index; UQ(`tenant_id`,`idempotency_key`) | |
| `song_id` | String(64) | index | |
| `reference_version` | Integer | | resolved at submission (latest if not given) |
| `rubric_id`, `rubric_version` | String(64), Integer | | resolved at submission (latest if not given) |
| `recording_file_id` | String | FK `files.id` | |
| `student_id` | String(64) | nullable, index | free-form id from the caller |
| `external_ref` | String(128) | nullable | caller's reference, echoed in webhooks |
| `start_s` | Float | nullable | start timestamp in the recording |
| `callback_url` | String(512) | nullable | webhook target |
| `status` | String(20) | index, default `queued` | see 7.4 |
| `attempts` | Integer | default 0 | incremented on each claim |
| `error_code`, `error_detail` | String(64), Text | nullable | |
| `result` | JSON | nullable | full `AssessmentResult` |
| `total_score`, `confidence` | Float | nullable | copied out of `result` for listing/sorting |
| `needs_review` | Boolean | default false | |
| `idempotency_key` | String(128) | nullable | |
| `request_hash` | String(64) | nullable | SHA-256 of the canonical request body |
| `locked_at` | DateTime | nullable | claim time (visibility timeout) |
| `created_at` | DateTime | index | queue order |
| `finished_at` | DateTime | nullable | used by the retention purge |

#### reviews

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | Integer | PK | |
| `tenant_id` | String(64) | index | |
| `assessment_id` | String | FK `assessments.id`, index | |
| `reviewer` | String(64) | | free text (React app sends the teacher name) |
| `corrections` | JSON list | | `{"kind":"note","ref_index":N,"status":...}` or `{"kind":"extra","perf_index":N,"valid":bool}` |
| `teacher_scores` | JSON dict | | criterion id -> score |
| `overall_score` | Float | nullable | 0-100 |
| `comment` | Text | nullable | |
| `created_at` | DateTime | | |

#### audit_log

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | Integer | PK | |
| `tenant_id` | String(64) | index | |
| `actor` | String(64) | | API key prefix, `local`, `shared-key` or `system` |
| `action` | String(64) | | `recording.read`, `review.create`, `teacher_profile.create`, `student.delete`, `recording.purge` |
| `resource` | String(128) | | file id, assessment id, song id or student id |
| `detail` | JSON | | counts and parameters |
| `at` | DateTime | index | |

### 7.4 Assessment status machine

```text
                      POST /v1/assessments
                              |
                              v
                         +---------+   claim_next (CAS)   +------------+
             +---------->| queued  |--------------------->| processing |
             |           +---------+                      +-----+------+
             |  crash and attempts < 3                          |
             +--------------------------------------------------+ (fail_or_retry / stuck > 900 s)
                                                                |
          +------------------+---------------+------------------+----------------+
          |                  |               |                                   |
          v                  v               v                                   v
   +-----------+   +-----------------+  +----------+                       +--------+
   | completed |   | review_required |  | rejected |  (quality gate)       | failed |  decode_failed,
   +-----+-----+   +--------+--------+  +----------+                       +--------+  recording_deleted,
         |                  |                                                          worker_error x3,
         +--------+---------+                                                          worker_timeout
                  | POST /v1/assessments/{id}/review
                  v
             +----------+
             | reviewed |  (can be reviewed again; the latest review is used by evaluation and the UI)
             +----------+
```

### 7.5 Important queries

| Purpose | Code | Query shape |
|---|---|---|
| Claim a job | `queue.claim_next` | `SELECT id ... WHERE status='queued' ORDER BY created_at LIMIT 1` then `UPDATE ... SET status='processing', locked_at=now, attempts=attempts+1 WHERE id=? AND status='queued'` (retry up to 5 races) |
| Recover stuck jobs | `queue.requeue_stuck` | `status='processing' AND locked_at < now-900s` -> `queued` or `failed/worker_timeout` |
| Idempotency | `services.create_assessment` | lookup by `(tenant_id, idempotency_key)`; compare `request_hash` |
| Latest version | `latest_reference`, `get_rubric` | `ORDER BY version DESC LIMIT 1` |
| Review queue | `services.review_queue` | `status='review_required' ORDER BY created_at` |
| Retention | `services.purge_audio` | `finished_at < now - N days`, mark file deleted, delete bytes if unused |
| Evaluation | `evaluation.load_cases` | `status='reviewed'`, latest review per assessment |

### 7.6 Data lifecycle

```text
 upload -> files row + object (content-addressed)
        -> references row (song version) | assessment row (job)
 job    -> result JSON on the assessment (+ copies of total_score, confidence, needs_review)
 review -> reviews row; assessment.status = reviewed
 retention (ras purge-audio, daily on AWS) -> recording bytes deleted, files.deleted_at set,
                                              assessment/result/reviews KEPT
 erasure (DELETE /v1/students/{id})        -> assessments + reviews rows DELETED, recording bytes deleted,
                                              files rows kept with deleted_at, audit entry written
 S3 lifecycle backstop -> objects tagged kind=audio expire at retention + 30 days
```

Not covered by erasure (verified by reading `delete_student`): `teacher_profiles.assessment_ids` that point at
erased assessments, and `audit_log` entries (kept by design as the record of the erasure).
