# RAS Architecture Notes

> System architecture, backend internals, core workflows and integrations.
>
> Source: repository Talentgum, commit cccd068 (branch local/main-with-replayed-fix). Inspected 2026-11-09. Generated from the same source as `DEVELOPER_GUIDE.html` and
> `DEVELOPER_GUIDE_ASCII.txt`; section numbers (for example "section 9.6") refer to that guide.

## Key architectural decisions (guide 1.6)
| Decision | Reason (from code comments and docs) |
|---|---|
| One learned component in the main path (Transkun V2); everything else deterministic | Explainable note-by-note results |
| A criterion that cannot be measured is `not_assessed`, never guessed; remaining weights are renormalised | Honest scoring (`ras/core/rubric/engine.py`) |
| Rubric, reference and model versions recorded in every result | Reproducibility, re-scoring |
| `scoring_inputs` stored with every result | A new rubric can re-score old results without audio |
| The `assessments` table **is** the job queue; SQS is only a wake-up signal | A lost or duplicated message can neither lose nor double-run a job (`ras/service/queue.py`) |
| Storage, DB and queue behind small interfaces | Same code runs on laptop (files/SQLite/polling) and AWS (S3/PostgreSQL/SQS) |
| Content-addressed object keys under a per-tenant prefix | Immutable objects, deduplication within a tenant, isolation between tenants |
| Second models may only **withdraw** error claims | A wrong second opinion can never make a child's result worse (`ras/core/second_opinion.py`) |
| Melody isolation and reference-fit gate for one-line songs | Real-audio bugs: harmonics counted as extras; wrong song scored confidently (`docs/CHANGES_2026-10.md`) |
| Teacher-first: students see a score only after review (frontend) | Avoid showing children unverified results |

## 4. System Architecture

### 4.1 High-level architecture

```text
 +--------------------+     +---------------------+     +--------------------------+
 | TalentGum backend  |     | Browser: React app  |     | Browser: legacy UI /ui/  |
 | (integration, API  |     | /app/ (teacher and  |     | (songs, rubrics, review  |
 |  key + webhooks)   |     |  student views)     |     |  queue, history)         |
 +---------+----------+     +----------+----------+     +-------------+------------+
           |  HTTPS, X-API-Key         |  same-origin fetch /v1        |
           +---------------------------+-------------------------------+
                                       |
                                       v
              +------------------------------------------------+
              |  API process:  ras serve  (FastAPI + uvicorn)  |
              |  ras/service/api.py -> services.py             |
              |  auth -> validation -> tenant-scoped logic     |
              +------+-----------------+------------------+----+
                     |                 |                  |
          rows       |      objects    |      wake-up     |
                     v                 v                  v
        +----------------+   +------------------+   +------------------+
        | Database       |   | Object store     |   | Signal           |
        | SQLite (local) |   | LocalStore files |   | PollingSignal    |
        | PostgreSQL     |   | S3Store (S3)     |   | SqsSignal (SQS)  |
        +-------+--------+   +---------+--------+   +---------+--------+
                ^                      ^                      |
                | claim / result       | get_path / release   | wait()
                |                      |                      v
              +-+----------------------+----------------------+----+
              |  Worker process: ras worker (or a thread in serve) |
              |  ras/service/worker.py -> ras/pipeline.py assess() |
              |  Transkun (+ hFT / Kong / dynamics if needed)      |
              +--------------------------+-------------------------+
                                         |
                                         v  signed webhook (optional)
                               +---------------------+
                               | callback_url        |
                               | (client receiver)   |
                               +---------------------+
```

The **API never runs the model**. It stores files and rows and signals workers. The **worker never serves
HTTP**. Both are the same Docker image with a different command.

### 4.2 Two deployment shapes, one code path

| Concern | Local (Phases 1-2) | AWS (Phase 3, Terraform) | Switch |
|---|---|---|---|
| Database | SQLite at `<RAS_DATA_DIR>/ras.db` | RDS PostgreSQL 16 | `RAS_DB_URL`, or `RAS_DB_HOST` + `RAS_DB_PASSWORD` |
| Objects | files under `<RAS_DATA_DIR>/objects` | S3 bucket (local read cache `<RAS_DATA_DIR>/s3_cache`) | `RAS_STORAGE=s3`, `RAS_S3_BUCKET` |
| Queue signal | workers poll the table every 1 s | SQS long poll (20 s) | `RAS_QUEUE=sqs`, `RAS_SQS_QUEUE_URL` |
| Device | CPU | Fargate CPU, or EC2 GPU (`worker_mode = "gpu"`) | `RAS_DEVICE` = `cpu`, `cuda` or `auto` |
| Worker | thread inside `ras serve` (default) | separate ECS service `worker` | `--with-worker / --no-with-worker` |

### 4.3 AWS production architecture (defined, not yet applied)

```text
                        Internet / client systems (allowed_cidrs)
                                       |
                           HTTPS 443 (HTTP 80 only without a certificate)
                                       v
 +----------------------------------------------------------------------------------+
 | public subnets:   Application Load Balancer  (TLS 1.3 policy, idle timeout 120 s) |
 +-----------------------------------------+----------------------------------------+
                                           | :8000  health check GET /v1/health
 +-----------------------------------------v----------------------------------------+
 | private subnets                                                                  |
 |  +-----------------------+    SQS "there may be work"    +----------------------+ |
 |  | ECS service "api"     | ----------------------------> | ECS service "worker" | |
 |  | Fargate x2 (default)  |                               | Fargate CPU (1..4)   | |
 |  | ras serve             |                               | or EC2 g4dn GPU ASG  | |
 |  +----+-------------+----+                               +----+------------+----+ |
 |       |             |                                         |            |      |
 |       v             v                                         v            v      |
 |  +---------+   +-----------+                             +---------+  +--------+  |
 |  | RDS PG16|   | S3 bucket |<----------------------------| RDS     |  | S3     |  |
 |  | TLS only|   | SSE, TLS  |                             | (same)  |  | (same) |  |
 |  +---------+   +-----------+                             +---------+  +--------+  |
 |                                                                                  |
 |  ECS task "admin": daily EventBridge rule 21:30 UTC -> ras purge-audio           |
 +----------------------------------------------------------------------------------+
   CloudWatch Logs (/ras/<env>/api|worker|admin, JSON) + EMF metrics (namespace RAS)
   6 alarms -> SNS email   |   AWS Budgets (80%, 100% actual; 100% forecast)
   Secrets Manager: RDS master password (managed by RDS), webhook signing secret
   ECR: image repository (scan on push, immutable tags)
```

### 4.4 Component relationships (Python imports)

```text
 Assessment engine (no HTTP, no database)

 ras.tools.cli  (assess, profile build, finetune)      ras.service.worker.Worker
        |                                                        |
        +--------------------------+-----------------------------+
                                   v
                         ras.pipeline.assess()
                                   |
   +--> core.audio.decode       ffmpeg decode, quality gate, crop, level
   +--> core.transcribe.*       Transcriber protocol (Transkun, hFT, Kong, Basic Pitch, ground truth)
   +--> core.score.reference    partitura / pretty_midi -> Reference
   +--> core.melody             isolate_melody, reference_fit
   +--> core.align.matcher      estimate_transposition, group DP matcher
   +--> core.errors.analyze     Analysis (statuses, timing map, pauses, restarts, chords)
   +--> core.verify             optional spectral check of "missing" notes
   +--> core.second_opinion     <-- ras.models.hub (hft, kong, dynamics; loaded once)
   +--> core.expression         order, chords, rhythm, articulation, dynamics, pedal
   +--> core.profile.compare    teacher benchmark
   +--> core.rubric.engine      score_analysis
   +--> core.confidence
   `--> core.feedback

 Service (HTTP, database, storage, queue)

 ras.tools.cli (serve, worker, ingest, tenant-create, purge-audio, evaluate, ...)
        |
        +--> ras.service.api.create_app()
        |       +--> service.services --> core.rubric (rubric test), core.score (add_reference),
        |       |                         core.profile (teacher profiles)
        |       +--> service.db         (make_session_factory)
        |       +--> service.storage    (make_store)
        |       `--> service.queue      (make_signal)
        `--> ras.service.worker.Worker
                +--> service.queue      (claim_next, fail_or_retry)
                +--> service.storage, service.db
                `--> ras.pipeline.assess()
```

### 4.5 Request lifecycle (synchronous API call)

```text
 HTTP request
     |
     v
 uvicorn (proxy_headers=True, forwarded_allow_ips="*")
     |
     v
 FastAPI routing (/v1/...)
     |
     +--> pydantic body/query validation ------------------> 422 {"detail":[...]}  (FastAPI default shape)
     |
     v
 Depends(db_session)  -> one SQLAlchemy Session per request
 Depends(caller)      -> X-API-Key -> Caller(tenant, actor) or 401 problem+json
     |
     v
 route function -> services.<fn>(db, store, caller.tenant, ...)
     |                    |
     |                    +--> ServiceError(code, detail, status) ----> problem+json (RFC 9457)
     |
     v
 dict -> JSON response (201 / 200 / 202)
 unexpected Exception ---------------------------------------------> 500 problem+json "internal_error"
```

### 4.6 Data flow of one assessment (asynchronous)

```text
 client                API                  DB (assessments)        signal        worker
   |  POST /v1/files     |                         |                   |             |
   |-------------------->| save bytes (store.put)  |                   |             |
   |<-- 201 file_id -----| insert files row ------>|                   |             |
   |  POST /v1/assessments (Idempotency-Key)       |                   |             |
   |-------------------->| validate ref/rubric/file|                   |             |
   |                     | insert status=queued -->|                   |             |
   |                     | publish(asm_id) ---------------------------->|             |
   |<-- 202 asm_id ------|                         |                   |-- wake ---->|
   |                     |                         |<-- claim_next (CAS queued->processing)
   |                     |                         |                   |  assess()   |
   |                     |                         |<-- result, status ------------- |
   |                     |                         |    completed | review_required  |
   |                     |                         |    | rejected | failed | queued(retry)
   |  GET /v1/assessments/{id} (poll)              |                   |             |
   |-------------------->| read row -------------->|                   |             |
   |<-- view ------------|                         |   webhook POST callback_url (signed)
```

### 4.7 Why it is shaped this way

- **Database as the queue of record.** Claims are compare-and-set updates
  (`UPDATE ... WHERE id=? AND status='queued'`), which behave the same on SQLite and PostgreSQL. SQS only
  shortens idle waits and gives the autoscaler a backlog metric (`ras/service/queue.py`).
- **Slow step isolated.** Transcription dominates cost (about 1x real time on CPU); it runs only in workers,
  is cached on disk by audio hash + model version (`ras/core/transcribe/cache.py`), and models load once per
  process (`ModelHub`, `Worker.transcriber`).
- **Re-scoring without audio.** `scoring_inputs` lets `POST /v1/rubrics/test` and `ras calibrate` work on
  stored results.
- **Privacy by construction.** Every row has `tenant_id`; object keys start with `tenants/<tenant>/`;
  S3 has no versioning so erasure deletes bytes.

## 6. Backend Documentation

### 6.1 Processes and their entry points

| Process | Command | Code | What it does |
|---|---|---|---|
| API | `ras serve [--host] [--port] [--data-dir] [--transcriber] [--with-worker/--no-with-worker]` | `cli.serve` -> `api.create_app` | FastAPI app on uvicorn; by default also starts a worker **thread** |
| Worker | `ras worker [--data-dir] [--transcriber]` | `cli.worker` -> `Worker.run_forever(install_signal_handlers=True)` | Claims and runs jobs; stops cleanly on SIGTERM/SIGINT |
| Admin | any other `ras` command (`tenant-create`, `purge-audio`, ...) | `ras/tools/cli.py` | One-off operations against the same DB/storage |

`--data-dir` defaults to `data/service` and reads `RAS_DATA_DIR`; `--transcriber` reads `RAS_TRANSCRIBER`;
`--with-worker` reads `RAS_WITH_WORKER`.

### 6.2 Application initialisation (`create_app`)

```text
create_app(settings)
  1. settings.check()                  refuse non-local env with dev webhook secret, SQLite or local storage
  2. data_dir.mkdir()
  3. Session = make_session_factory(database_url)
       - sqlite: create parent dir, check_same_thread=False, timeout=30
       - postgres: pool_pre_ping=True; pg_advisory_xact_lock(7242001)
         (API and workers can start together safely)
       - refuse an old pre-tenant schema (SchemaError)
       - Base.metadata.create_all(); insert tenant "local" if missing
  4. store  = make_store(settings)
       LocalStore(data_dir/objects)  or  S3Store(bucket, cache=data_dir/s3_cache)
  5. signal = make_signal(settings)
       PollingSignal  or  SqsSignal(queue_url or name, create=RAS_CREATE_RESOURCES)
  6. FastAPI(title="Recording Assessment System", version="0.4.0")
  7. dependencies: db_session (one Session per request), caller (API key -> tenant)
  8. exception handlers: ServiceError, HTTPException, Exception (500 without internals)
  9. routes: /v1/*, /ui/, /, and StaticFiles mount /app if built
```

`ras serve` then configures logging (`RAS_LOG_FORMAT=json` gives one JSON object per line) and runs
uvicorn with `proxy_headers=True, forwarded_allow_ips="*"`.

### 6.3 Layering

```text
 api.py        HTTP only: pydantic bodies, Depends(caller), status codes, view shaping
   |
 services.py   business rules, validation, tenant filtering, audit; raises ServiceError(code, detail, status)
   |
 db.py / storage.py / queue.py      persistence and transport behind small interfaces
   |
 ras.core / ras.pipeline            the assessment engine (no HTTP, no DB)
```

There are no "controllers" separate from route functions: each route in `api.py` is a thin adapter over one
`services.*` function. The CLI calls the same `services` functions (for example `tenant-create`,
`purge-audio`, `ingest`).

### 6.4 Services (`ras/service/services.py`)

| Area | Functions | Notable rules |
|---|---|---|
| Audit | `audit()` | Commits immediately |
| Tenants / keys | `create_tenant`, `create_api_key`, `revoke_api_key`, `any_api_keys`, `resolve_api_key` | Tenant id must match `^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$`; keys are `ras_` + 43 url-safe chars; only SHA-256 stored; prefix = first 12 chars |
| Files | `save_file`, `get_file`, `_delete_bytes_if_unused` | Extension allow-lists; empty -> 422; > max MB -> 413; key `tenants/<t>/<kind>/<sha[:2]>/<sha><ext>`; deleted -> 410 |
| Songs / references | `get_song`, `list_songs`, `references_of`, `add_reference`, `create_song`, `latest_reference` | Song id slug; reference parsed on upload; 0 notes -> 422; versions 1,2,3... per song; `create_song` rolls back the song if the reference fails |
| Teacher profiles | `create_teacher_profile`, `latest_teacher_profile` | All assessments same song, same reference version, finished |
| Rubrics | `validate_rubric`, `create_rubric`, `get_rubric`, `list_rubrics`, `try_rubric` | Version assigned by server (max+1); `try_rubric` saves nothing |
| Assessments | `create_assessment`, `get_assessment`, `list_assessments`, `assessment_view` | Idempotency by `(tenant, Idempotency-Key)` + request hash; callback must be http(s) |
| Reviews | `record_review`, `list_reviews`, `review_queue` | Only finished assessments; corrections validated against the result's notes; status -> `reviewed` |
| Privacy | `delete_student`, `purge_audio`, `audit_entries` | Erasure deletes assessments, reviews, recording bytes; purge keeps results |

### 6.5 Worker (`ras/service/worker.py`)

```text
run_forever(poll_s=1.0)
  loop until stopping:
    run_once()
      with Session:
        a = claim_next(db, visibility_timeout_s=900, max_attempts=3)    # also requeues stuck jobs
        if none -> signal.wait(1 s for db queue | 20 s long poll for sqs)
        signal.consume_one()                                           # keep SQS depth ~ backlog
        try _process(db, a)
        except Exception -> fail_or_retry(... "worker_error" ...); if requeued, publish again
        emit_metric(status, seconds, audio duration)                   # CloudWatch EMF JSON line
        if status in completed|review_required|rejected|failed -> _notify(a)   # webhook

_process(db, a)
  ref_row  = references[tenant, song, version]; ref_file, rec_file = files rows
  rec deleted? -> status=failed, error_code=recording_deleted (no retry)
  rubric   = Rubric.model_validate(rubrics[tenant, id, version].body)
  reference= load_reference(store.get_path(ref_file.key))
  profile  = latest_teacher_profile(tenant, song, version)
  result   = assess(reference, store.get_path(rec_file.key), rubric, transcriber,
                    start_s, PipelineConfig(), profile, hub)
  finally store.release(rec_file.key)                                  # no lingering S3 copy
  save result JSON; rejected/failed are final; otherwise
    total_score, confidence, needs_review -> status review_required | completed
```

The transcriber is created lazily once per worker (`default_transcriber_factory`), wrapped in
`CachedTranscriber(<data_dir>/transcription_cache)`. Optional models come from one `ModelHub` per process.

### 6.6 Assessment pipeline (`ras/pipeline.py`, `assess()`)

```text
 step  function                     what happens
 ----  ---------------------------  ------------------------------------------------------------------
  1    decode_audio(path, 44100)    ffmpeg -> mono float32
                                    DecodeError -> status failed, error_code decode_failed
  2    assess_quality()             duration 1..300 s, rms >= -65 dBFS, clipping <= 5 %,
                                    silence <= 97 %; not ok -> status rejected,
                                    error_code recording_quality_low (reason in error_detail)
  3    crop_from_start()            keep 1 s before start_s
       normalise_level()            boost quiet audio up to +30 dB, never attenuate
  4    transcriber.transcribe()     if the crop cut into playing -> transcribe the full recording
                                    (warning start_timestamp_too_late_reassessed_on_full_recording)
  5    start timestamp check        first onset > 2 s away from start_s -> start_timestamp_suspect
  6    load_reference()             unless a Reference object was passed in
  7    isolate_melody()             if rubric.options.isolate_melody, else estimate_transposition();
                                    the shift is applied only if options.allow_transposition
  8    match_notes()                group-level Needleman-Wunsch over onset groups
  9    analyze()                    demote implausible matches, global assignment, timing map,
                                    wrong pitch/octave, missing, extra, optional notes,
                                    restarts, pauses, chords
 10    mark_uncertain_missing()     only if PipelineConfig.verify_missing or
                                    options.verify_missing_audio
 11    _run_models()                second opinions (hft/kong), pedal source, dynamics model,
                                    measure_expression(), teacher profile comparison
 12    score_analysis()             per-criterion scores, total, band
 13    estimate_confidence()        + reference-fit gate (withholds total and band below
                                    min_reference_fit); accompaniment heard -> review;
                                    a second model agreeing on < 70 % of notes -> lower confidence
 14    make_feedback()              or the neutral "not this song" message
 15    AssessmentResult             versions, quality, start_timestamp, transposition, summary,
                                    scoring, scoring_inputs, confidence, warnings, notes,
                                    feedback, timings_s
```

`ANALYSIS_VERSION = "analysis-3"`. `versions` also holds `ras`, `commit` (git short hash, if available),
`rubric` (`id@version`), `transcriber`, `reference_sha256` (16 hex chars), `models` (second models used),
and, from the worker, `reference_version`.

### 6.7 Validation

| Layer | What is validated |
|---|---|
| Pydantic API models (`api.py`) | `SongIn`, `ReferenceIn`, `TeacherProfileIn`, `AssessmentIn` (`start_s >= 0`), `ReviewIn` (`overall_score` 0-100), `RubricTestIn` (`limit` 1-2000) |
| Query params | `kind` must be `audio` or `reference`; list `limit` <= 200 (audit <= 1000) |
| Services | slugs, extensions, sizes, existence of referenced rows, idempotency conflicts, review correction shape |
| Rubric model | weights sum to 1.0 (1e-6), unique criterion ids, every metric (and fallback) exists in `METRICS`, `weight > 0` |

### 6.8 Error handling

All expected failures are `ServiceError(code, detail, status)` and are returned as RFC 9457 problem details:

```json
{"type": "https://ras.local/errors/song_not_found", "title": "song not found",
 "status": 404, "code": "song_not_found", "detail": "no song x"}
```

Content type `application/problem+json`. `HTTPException` (auth) becomes code `unauthorized` (401) or
`http_error`. Any other exception becomes `500 internal_error` with no internals. **Exceptions to this
shape** (verified with FastAPI's test client): request validation errors (422) and unknown routes (404)
use FastAPI's default `{"detail": ...}` JSON, because no handler is registered for
`RequestValidationError` or Starlette's base `HTTPException`.

Inside a job: deterministic outcomes (`rejected`, `failed` from the pipeline) are final; crashes are retried
up to 3 attempts then `failed` (dead-lettered); a job stuck in `processing` for more than 900 s is requeued
(or failed with `worker_timeout` after the last attempt).

### 6.9 Logging and metrics

| What | Where | Format |
|---|---|---|
| App logs (`ras.worker`, `ras.queue`, `ras.models`, uvicorn) | stdout | text (default) or JSON (`RAS_LOG_FORMAT=json`: `level, logger, message, time, exc`) |
| Job metrics | stdout, one line per job | CloudWatch Embedded Metric Format, namespace `RAS`, metrics `Jobs`, `JobSeconds`, `RealTimeFactor`, dimension `Status` |
| Audit | `audit_log` table | `recording.read`, `review.create`, `teacher_profile.create`, `student.delete`, `recording.purge` |
| On AWS | CloudWatch log groups `/ras/<env>/api`, `/worker`, `/admin` | retention `log_retention_days` (30) |

## 10. Business Logic and Core Workflows

Each workflow follows the same template: trigger, receiver, functions, validations, processing, database,
external calls, response, failures.

### 10.1 Workflow A: submit a recording for assessment

| Step | Detail |
|---|---|
| Trigger | Client uploads a recording and asks for an assessment (React "New assessment", legacy UI, integration, or `ras ingest`) |
| Receiver | `POST /v1/files?kind=audio`, then `POST /v1/assessments` (`ras/service/api.py`) |
| Functions | `services.save_file` -> `services.create_assessment` -> `signal.publish` |
| Validations | extension, size, non-empty; song has a reference (version), file is this tenant's audio and not deleted, rubric exists; callback scheme; idempotency key/body match |
| Processing | SHA-256 of bytes; content-addressed key; request hash for idempotency |
| Database | insert `files`; insert `assessments` (`status=queued`, resolved `reference_version`, `rubric_version`) |
| External | object store `put` (S3 or disk) if the key does not exist; SQS `SendMessage` (failure only logged) |
| Response | 201 file; 202 `{assessment_id, status: queued, created: true}` (or 200 for a repeat) |
| Failure | ServiceError -> problem+json; nothing is queued if validation fails |

```text
client --upload--> /v1/files --save_file--> store.put + files row --> file_id
client --submit--> /v1/assessments --create_assessment--> assessments(queued) --publish--> SQS / nothing
```

### 10.2 Workflow B: worker runs the assessment

| Step | Detail |
|---|---|
| Trigger | SQS message (wake-up) or the 1 s poll; also stuck-job recovery |
| Receiver | `Worker.run_once()` (`ras/service/worker.py`) |
| Functions | `queue.claim_next` -> `Worker._process` -> `pipeline.assess` -> `Worker._notify` |
| Validations | recording not deleted; rubric re-validated from stored JSON; quality gate inside the pipeline |
| Processing | full pipeline (section 6.6), including optional models chosen by `models_needed(rubric)` |
| Database | CAS claim; write `result`, `total_score`, `confidence`, `needs_review`, `status`, `finished_at`, error fields |
| External | S3 `GetObject` (cached), webhook POST, EMF metric line |
| Response | none (asynchronous); clients poll `GET /v1/assessments/{id}` or receive the webhook |
| Failure | pipeline `rejected/failed` -> final; exception -> retry (3 attempts) -> `failed`; crash mid-job -> requeued after 900 s |

```text
            +--------------------+
            | claim_next()       |  requeue_stuck() first
            +---------+----------+
                      | job
                      v
     +----------------------------------+      DecodeError       +---------------------+
     | decode + quality gate            |----------------------->| failed/decode_failed|
     +----------------+-----------------+  not ok                +---------------------+
                      |----------------------------------------->  rejected/recording_quality_low
                      v
     +----------------------------------+
     | crop, level, transcribe (cached) |  start too late -> transcribe full recording
     +----------------+-----------------+
                      v
     +----------------------------------+
     | melody isolation / transposition |
     | group DP alignment -> analyze()  |
     +----------------+-----------------+
                      v
     +----------------------------------+
     | second opinions, pedal, dynamics |  only models the rubric needs; missing model -> warning
     | expression, teacher profile      |
     +----------------+-----------------+
                      v
     +----------------------------------+      fit < min_reference_fit
     | rubric score, confidence, fit    |---> total/band withheld, needs_review, neutral feedback
     +----------------+-----------------+
                      v
          needs_review ? review_required : completed  --> webhook
```

### 10.3 Workflow C: teacher review and sharing

| Step | Detail |
|---|---|
| Trigger | Teacher opens the review queue (`/ui/`) or the report drawer (`/app/#/teacher/<id>`) |
| Receiver | `POST /v1/assessments/{id}/review` |
| Functions | `services.record_review` -> `services.audit` |
| Validations | status in `completed/review_required/reviewed`; each correction's kind, status and index |
| Processing | none beyond validation (the stored result is **not** modified; corrections live in the review) |
| Database | insert `reviews`; set `assessments.status=reviewed`, `needs_review=false`; insert `audit_log` |
| External | none |
| Response | 201 `{review_id, assessment_id, status: "reviewed"}` |
| Failure | 409 `not_reviewable`, 422 `invalid_correction` |

In the React app, "Share with student" sends `overall_score` = the teacher's number or the system total, and the
comment. That review is what makes the result visible to the student.

### 10.4 Rubric scoring (the core business rule)

A rubric (`ras/core/rubric/engine.py`) is:

```json
{
  "rubric_id": "talentgum-criteria", "version": 1, "description": "...",
  "criteria": [
    {"id": "correct_notes", "label": "Correct notes", "weight": 0.10, "metric": "note_accuracy_pct",
     "params": {}, "map": {"type": "linear", "from": [40, 98], "to": [0, 100]},
     "fallbacks": []}
  ],
  "score_bands": {"keep_practising": [0, 55], "good": [55, 80], "excellent": [80, 100]},
  "options": {"allow_transposition": true, "review_confidence_threshold": 0.6, "pause_threshold_s": 1.5,
              "timing_tolerance_ms": 120, "second_opinion": ["hft"], "second_opinion_policy": "uncertain",
              "pedal_source": "primary", "verify_missing_audio": false, "isolate_melody": true,
              "min_reference_fit": 0.7}
}
```

Scoring algorithm (`score_analysis`):

```text
for each criterion c:
    for m in [c.metric, *c.fallbacks]:          # first measurable choice wins
        raw = METRICS[m.metric](analysis, m.params)
        if raw is not None: break
    if raw is None:  c -> {status: not_assessed, reason: not_assessed_reason(...)}
    else:            score = m.map.apply(raw)   # linear | piecewise | step, clipped to [to]
                     weighted += c.weight * score ; assessed += c.weight
total = weighted / assessed   (renormalised over assessed criteria; None if nothing assessed)
band  = first band in score_bands with lo <= total <= hi
```

Map types: `linear` (`from [a,b]` -> `to [lo,hi]`; `a > b` means lower is better), `piecewise`
(`points` interpolated), `step` (value of the last point whose x <= value).

Metrics available (`METRICS`): `note_accuracy_pct`, `notes_present_pct`, `extra_note_rate_pct`,
`wrong_note_rate_pct`, `missing_note_rate_pct`, `wrong_octave_rate_pct`, `chord_accuracy_pct`,
`onset_within_ms_pct` (param `ms`), `median_abs_onset_dev_ms`, `tempo_consistency_cv_pct`, `pause_count`,
`duration_within_pct` (param `tolerance`), `dynamic_variation_vel_std`, `restart_count`, `pedal_use_pct`,
`note_order_pct`, `chord_missing_tone_pct`, `chord_wrong_tone_pct`, `chord_extra_tone_rate_pct`,
`chord_voicing_ok_pct`, `tempo_deviation_pct` (param `target_bpm`), `rhythm_ioi_within_pct`,
`hesitation_count`, `fluency_index` (params `pause`, `restart`, `hesitation`), `articulation_match_pct`
(params `kinds`, `source`), `dynamics_match_pct` (param `source`), `dynamic_consistency_std`, `dynamic_range`,
`pedal_match_pct`, `duration_vs_teacher_pct`, `articulation_vs_teacher_pct`, `dynamics_vs_teacher_corr`,
`tempo_vs_teacher_pct`.

The 22 TalentGum criteria and their metrics are listed in `docs/CRITERIA.md` and `ras criteria`.

### 10.5 Confidence and review routing (`ras/core/confidence.py` + `pipeline.py`)

```text
conf = quality_score (1.0, minus clipping/low-SNR/silence penalties)
x (1 - 0.7*min(1, extra_ratio/0.5))   if extra_ratio > 0.15        reason many_unexplained_notes
x (0.5 + coverage)                     if coverage < 0.5            reason low_score_coverage
x (1 - min(0.6, 2*uncertain_share))    if uncertain_share > 0.05    reason notes_uncertain
x 0.8                                  if < 8 correct notes         reason few_matched_notes
x 0.8                                  if start timestamp suspect   reason start_timestamp_suspect
needs_review = conf < threshold (0.6) OR transposed but not allowed OR (missing+wrong)/n_ref > 0.40
pipeline adds:  reference fit < min_reference_fit -> conf x 0.5, needs_review, score withheld
                accompaniment heard under melody  -> needs_review
                a second model agrees on < 70 % of notes -> conf x 0.85, review if below threshold
```

### 10.6 Workflow D: songs and reference versions

Trigger: `POST /v1/songs` (or `/references`, or `ras ingest`). `create_song` validates the slug and
uniqueness, inserts the song, then `add_reference` parses the file (`load_reference`, with `bpm` override),
refuses zero notes, and inserts version `max+1`. If the reference fails, the song row is deleted again.
Assessments pin the reference version at submission, so new versions never change old results.

### 10.7 Workflow E: rubric versions and rubric test

`POST /v1/rubrics` validates with pydantic and stores version `max+1`. `POST /v1/rubrics/test` rebuilds an
`Analysis` from each stored result's `scoring_inputs` (`Analysis.from_scoring_inputs`) and runs
`score_analysis` with the candidate; nothing is written. Results stored before `scoring_inputs` existed are
skipped.

### 10.8 Workflow F: teacher benchmark profile

1. Teachers' recordings are assessed like any other recording.
2. `POST /v1/songs/{id}/teacher-profile` (or `ras profile build`) pools their `scoring_inputs`
   (`ras/core/profile.py`: per-note duration ratios, z-scored loudness, tempo).
3. The worker loads the newest profile for the song version and passes it to `assess()`; the
   `*_vs_teacher_*` metrics become measurable. A profile for another reference hash is ignored with a warning.

### 10.9 Workflow G: privacy - erasure and retention

```text
DELETE /v1/students/{sid}                         ras purge-audio --older-than-days N  (daily on AWS)
  for each assessment of sid in tenant:             for each assessment finished before cutoff:
    delete its reviews                                files.deleted_at = now
    delete the assessment                             delete bytes if no live row shares the key
    files.deleted_at = now; delete bytes if unused    audit recording.purge (actor system)
  audit student.delete                              results and reviews are KEPT
```

### 10.10 Workflow H: bulk ingest (`ras ingest manifest.json`)

`ras/service/ingest.py`: optional rubric file -> `create_rubric`; each song -> `save_file` + `create_song`
or `add_reference`; each recording -> `save_file` + `create_assessment`; then the CLI publishes a signal per
queued job. Errors are collected per item and printed; one bad item does not stop the others.

```json
{"rubric": "rubric.json",
 "songs": [{"song_id": "twinkle", "title": "Twinkle", "reference": "refs/twinkle.mxl", "bpm": 100}],
 "recordings": [{"song_id": "twinkle", "audio": "audio/s01.m4a", "student_id": "s01",
                 "start_s": 2.4, "external_ref": "sub-17"}]}
```

(`"rubric_id"` can replace `"rubric"` to use an already stored rubric. Paths are relative to the manifest.)

### 10.11 Workflow I: evaluation and calibration

- `ras evaluate`: for each `reviewed` assessment, the latest review's corrections turn system statuses into
  teacher statuses (untouched notes count as agreed). Outputs error-detection precision/recall/F1 with
  bootstrap CIs (per type too), score agreement (MAE, Pearson, Spearman), per-criterion MAE, and the lowest
  confidence threshold whose passed results keep the false-alarm rate <= target (default 0.10).
- `ras calibrate grades.csv --rubric R --out R2`: isotonic fit of teacher grade on metric value per
  criterion (stored as `piecewise` points) and, with an `overall` column, non-negative least-squares weights.

### 10.12 Workflow J: class recordings (`ras segment`)

```text
class.m4a --transcribe_long (10 min chunks, overlapping, cached transcript)--> notes
  --drop_isolated--> --playing_regions--> per region: best local alignment of melody steps
  against every song (Smith-Waterman on intervals) --> attempts (full/partial), margin vs rival song
  --> clips (2 s padding, max 5 min, FLAC) + <out>/<student_id>/<class>.json
  status auto | needs_review ; student folder names hashed (RAS_ID_SALT) unless --keep-names
```

Details and output format: `docs/CLASS_RECORDINGS.md`. Evaluation: `ras segment-eval annotation labels`.

### 10.13 Workflow K: fine-tuning preparation (GPU required to train)

`ras finetune prepare items.json --out data/finetune` aligns teacher or reviewed recordings to the score,
writes MAESTRO-style audio/MIDI pairs and Transkun dataset pickles, a start checkpoint holding the released
V2 weights, and prints the training command. `ras finetune export ckpt --out w.pt` produces weights for
`RAS_TRANSKUN_WEIGHT`. See `docs/DEPLOY.md` section 4 for when this is worth doing.

## 11. Third-Party Integrations

### 11.1 Inventory

| Service | Purpose | Architecture | Auth | Env vars | Failure handling | Retry |
|---|---|---|---|---|---|---|
| **AWS S3** (SeaweedFS locally) | Recordings and references | `S3Store` (`put_object` with tag `kind=audio` or `kind=other`, `get_object` to a local cache, `head_object`, `delete_object`) | ECS task role / standard AWS env | `RAS_STORAGE=s3`, `RAS_S3_BUCKET`, `RAS_S3_PREFIX`, `AWS_ENDPOINT_URL_S3` (stand-in), `RAS_CREATE_RESOURCES` | boto3 errors propagate: API -> 500; worker -> retry | via job retry (3 attempts) |
| **AWS SQS** (ElasticMQ locally) | Wake-up signal and autoscaling backlog | `SqsSignal`: `send_message`, `receive_message` (long poll <= 20 s), `delete_message` | task role | `RAS_QUEUE=sqs`, `RAS_SQS_QUEUE_URL` or `RAS_SQS_QUEUE_NAME`, `AWS_ENDPOINT_URL_SQS` | publish/receive errors are logged; workers fall back to polling the table | not needed: the DB is the queue of record |
| **PostgreSQL / RDS** | Database | SQLAlchemy + psycopg 3 | password from Secrets Manager | `RAS_DB_URL` or `RAS_DB_HOST/USER/PASSWORD/NAME/PORT/SSLMODE` | `pool_pre_ping=True` survives failovers | none beyond the job retry |
| **Webhook receiver** (client system) | Notify job completion | worker `httpx.post`, HMAC-signed | shared secret | `RAS_WEBHOOK_SECRET`, `RAS_ALLOW_PRIVATE_WEBHOOKS` | logged on failure | 3 attempts, 10 s timeout |
| **FFmpeg** | Decoding | subprocess per recording, and in `ras segment` for clips | n/a | PATH | `DecodeError` -> `failed/decode_failed` | none (deterministic) |
| **GitHub releases / Zenodo / raw.githubusercontent.com** | Optional model weights | `ras models download` (urllib, 60 s timeout) | none | `RAS_MODELS_DIR` | SHA-256 mismatch -> error, file removed | rerun the command |
| **Transkun package weights** | Main model | shipped inside the `transkun` pip package (`pretrained/2.0.pt`) | n/a | `RAS_TRANSKUN_WEIGHT`, `RAS_DEVICE` | `TranscriberUnavailable` if not installed or CUDA missing | none |
| **CloudWatch** | Logs, EMF metrics, alarms, dashboard | stdout -> awslogs driver | ECS execution role | `RAS_LOG_FORMAT=json` | n/a | n/a |
| **Google Fonts** | Frontend fonts | `<link>` in `frontend/index.html` | none | none | browser falls back to system fonts | n/a |

No payment, email, SMS, analytics, or identity-provider integrations exist in the code.

### 11.2 S3 object layout

```text
s3://<bucket>/[<prefix>/]tenants/<tenant>/audio/<sha[0:2]>/<sha256>.<ext>       tag kind=audio
s3://<bucket>/[<prefix>/]tenants/<tenant>/reference/<sha[0:2]>/<sha256>.<ext>   tag kind=other

lifecycle (Terraform):  tag kind=audio expires after audio_retention_days + 30
                        incomplete multipart uploads are aborted after 7 days
```

### 11.3 Optional assessment models (`ras/models/__init__.py`)

| Name | Source | Licence | Size | Ready file | Rubric switch | Used for |
|---|---|---|---|---|---|---|
| `hft` | sony/hFT-Transformer release `ismir2023/checkpoint.zip` | MIT | 21 MB | `hft_maestro_v3.pt` | `options.second_opinion: ["hft"]` | withdrawing doubtful missing/wrong/extra claims |
| `kong` | Zenodo record 4034264 | MIT | 164 MB | `note_pedal_crnn.pth` | `options.pedal_source`: `"kong"` or `"agree"` or `second_opinion` | sustain pedal, third vote |
| `dynamics` | zhanh-he/piano-dynamic-estimation @ 3beac7a2 | MIT (encoder provenance note in `docs/compliance/DECISIONS.md`) | 6 MB | `dynamics_multitask.pt` | criterion criterion `params.source`: `"model"` or `"auto"` | loudness on non-velocity keyboards |

`ModelHub.get(name)` loads a model once per process; if it is not downloaded or fails to load, the hub
remembers the error, the pipeline adds `model_unavailable: <name> (...)`, and dependent criteria become
`not_assessed`. The Docker build bakes in `hft dynamics` by default (`DOWNLOAD_MODELS` build arg).

### 11.4 Webhook integration checklist for the client

1. Read the secret once from Secrets Manager (`webhook_secret_arn` output).
2. Expose an HTTPS endpoint on a public address.
3. Verify `RAS-Signature` (section 8.10) and reject stale timestamps.
4. Treat delivery as at-most-3-tries: poll `GET /v1/assessments/{id}` as a fallback.
5. Use `external_ref` to correlate with your own records.
