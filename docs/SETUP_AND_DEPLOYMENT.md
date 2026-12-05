# RAS Setup and Deployment

> Environment variables, local setup, tests and debugging, Docker and AWS deployment.
>
> Source: repository Talentgum, commit cccd068 (branch local/main-with-replayed-fix). Inspected 2026-11-09. Generated from the same source as `DEVELOPER_GUIDE.html` and
> `DEVELOPER_GUIDE_ASCII.txt`; section numbers (for example "section 9.6") refer to that guide.

## 12. Environment Configuration

Every variable below was found by searching the source (`ras/`, `scripts/`, `frontend/`), `Dockerfile`,
`docker-compose.yml` and `infra/terraform/`. Nothing reads a `.env` file automatically: set variables in the
shell, in compose, or in the ECS task definition.

### 12.1 Reference table

| Variable | Purpose | Required | Default | Example / format | Read in |
|---|---|---|---|---|---|
| `RAS_ENV` | `local`, `staging`, `production`; non-local enables safety checks | no | `local` | `staging` | `service/config.py` |
| `RAS_DATA_DIR` | DB file, local objects, S3 cache, transcription cache | no | `data/service` (`/data` in the image) | `/data` | `config.py`, CLI `--data-dir` |
| `RAS_DB_URL` | Full SQLAlchemy URL (wins over `RAS_DB_HOST`) | no | SQLite in `RAS_DATA_DIR` | `postgresql+psycopg://ras:<password>@host:5432/ras` | `config.py` |
| `RAS_DB_HOST` | Build a PostgreSQL URL from parts | no | - | `ras-staging.xxxx.ap-south-1.rds.amazonaws.com` | `config.py` |
| `RAS_DB_USER` | with `RAS_DB_HOST` | no | `ras` | `ras` | `config.py` |
| `RAS_DB_PASSWORD` | with `RAS_DB_HOST` (URL-quoted) | yes with host | "" | `<from Secrets Manager>` | `config.py` |
| `RAS_DB_NAME` | with `RAS_DB_HOST` | no | `ras` | `ras` | `config.py` |
| `RAS_DB_PORT` | with `RAS_DB_HOST` | no | `5432` | `5432` | `config.py` |
| `RAS_DB_SSLMODE` | with `RAS_DB_HOST` | no | `require` | `verify-full` | `config.py` |
| `RAS_TRANSCRIBER` | Main transcriber | no | `transkun` | `transkun`, `hft`, `kong`, `basic-pitch`, `ground-truth` | `config.py`, CLI |
| `RAS_API_KEY` | Optional single shared key for tenant `local` | no | unset | `<random string>` | `config.py` |
| `RAS_WEBHOOK_SECRET` | HMAC secret for webhooks | **yes outside local** | `dev-secret` (refused outside local) | `<48 random chars>` | `config.py` |
| `RAS_ALLOW_PRIVATE_WEBHOOKS` | Allow http and private/loopback webhook targets | no | true when `RAS_ENV=local`, else false | `0` / `1` | `config.py` |
| `RAS_STORAGE` | `local` or `s3` | **`s3` outside local** | `local` | `s3` | `config.py` |
| `RAS_S3_BUCKET` | Bucket name | with `s3` | - | `ras-staging-objects-...` | `config.py` |
| `RAS_S3_PREFIX` | Key prefix inside the bucket | no | "" | `ras/` | `config.py` |
| `RAS_QUEUE` | `db` (poll) or `sqs` | no | `db` | `sqs` | `config.py` |
| `RAS_SQS_QUEUE_URL` | Queue URL | with `sqs` (or name) | - | `https://sqs.ap-south-1.amazonaws.com/<acct>/ras-staging-jobs` | `config.py` |
| `RAS_SQS_QUEUE_NAME` | Used when no URL is given | no | `ras-jobs` | `ras-jobs` | `config.py` |
| `RAS_CREATE_RESOURCES` | Create bucket/queue on start (local stand-ins only) | no | false | `1` | `config.py` |
| `RAS_LOG_FORMAT` | `text` or `json` | no | `text` | `json` | `config.py`, `cli._setup_logging` |
| `RAS_WITH_WORKER` | `ras serve` starts a worker thread | no | true | `false` | CLI `serve` |
| `RAS_DEVICE` | Torch device for models | no | `auto` | `cpu`, `cuda`, `cuda:0`, `auto` | transkun/hft/kong adapters, dynamics |
| `RAS_TRANSKUN_WEIGHT` | Fine-tuned Transkun weights | no | packaged `2.0.pt` | `/models/transkun_talentgum.pt` | `transkun_adapter.py` |
| `RAS_MODELS_DIR` | Optional model weights directory | no | `models` (relative to cwd); `/opt/models` in the image | `/opt/models` | `ras/models/__init__.py` |
| `RAS_ID_SALT` | Salt for hashed student ids in `ras segment` | no | "" | `<random string>` | `segment/classfile.py` |
| `RAS_API` | Vite dev proxy target | no | `http://127.0.0.1:8000` | `http://127.0.0.1:8088` | `frontend/vite.config.ts` |
| `AWS_DEFAULT_REGION` | boto3 region | with S3/SQS | - | `ap-south-1` | boto3 |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | Credentials for **local stand-ins only** (use roles on AWS) | local cloud stack | - | `<local placeholder>` | boto3 |
| `AWS_ENDPOINT_URL_S3` / `AWS_ENDPOINT_URL_SQS` | Point boto3 at SeaweedFS / ElasticMQ | local cloud stack | - | `http://s3:8333`, `http://elasticmq:9324` | boto3 |
| `PYTHON` | Interpreter for `scripts/setup.sh` | no | `python3.12` | `/opt/homebrew/bin/python3.12` | `setup.sh` |

Fixed in code (not configurable by environment): `max_attempts=3`, `visibility_timeout_s=900`,
`max_upload_mb=50`, `transcription_cache=True` (`ras/service/config.py`); `QualityLimits` and
`PipelineConfig` defaults (`ras/pipeline.py`, `ras/core/audio/decode.py`).

### 12.2 `.env.example` (reference; the application does not load it automatically)

```bash
# ---- runtime mode
RAS_ENV=local                      # local | staging | production
RAS_DATA_DIR=data/service
RAS_LOG_FORMAT=text                # json on AWS

# ---- database (pick one form; default is SQLite in RAS_DATA_DIR)
# RAS_DB_URL=postgresql+psycopg://ras:<password>@localhost:5432/ras
# RAS_DB_HOST=<rds-endpoint>
# RAS_DB_USER=ras
# RAS_DB_PASSWORD=<injected from Secrets Manager>
# RAS_DB_NAME=ras
# RAS_DB_PORT=5432
# RAS_DB_SSLMODE=require

# ---- storage and queue
RAS_STORAGE=local                  # s3 outside local
# RAS_S3_BUCKET=<bucket>
# RAS_S3_PREFIX=
RAS_QUEUE=db                       # sqs on AWS
# RAS_SQS_QUEUE_URL=<queue-url>
# RAS_SQS_QUEUE_NAME=ras-jobs
# RAS_CREATE_RESOURCES=0           # 1 only for SeaweedFS/ElasticMQ stand-ins

# ---- security
RAS_WEBHOOK_SECRET=<generate a long random value; never commit it>
# RAS_ALLOW_PRIVATE_WEBHOOKS=0
# RAS_API_KEY=<optional single shared key>

# ---- models
RAS_TRANSCRIBER=transkun
RAS_DEVICE=auto                    # cpu | cuda | auto
RAS_MODELS_DIR=models
# RAS_TRANSKUN_WEIGHT=<path to fine-tuned weights>
# RAS_ID_SALT=<random value for ras segment>

# ---- local AWS stand-ins only (docker compose); never real credentials
# AWS_DEFAULT_REGION=us-east-1
# AWS_ACCESS_KEY_ID=<local placeholder>
# AWS_SECRET_ACCESS_KEY=<local placeholder>
# AWS_ENDPOINT_URL_S3=http://127.0.0.1:8333
# AWS_ENDPOINT_URL_SQS=http://127.0.0.1:9324
```

### 12.3 What each deployment sets

| Variable | `ras serve` on a laptop | `docker compose` | ECS (Terraform `local.app_env` + secrets) |
|---|---|---|---|
| `RAS_ENV` | (local) | `local` | `staging` / `production` |
| `RAS_DB_*` | (SQLite) | `RAS_DB_URL` -> postgres container | `RAS_DB_HOST/NAME/USER/SSLMODE` + secret `RAS_DB_PASSWORD` |
| `RAS_STORAGE` | (local) | `s3` (SeaweedFS) | `s3` |
| `RAS_QUEUE` | (db) | `sqs` (ElasticMQ) | `sqs` + `RAS_SQS_QUEUE_URL` |
| `RAS_WEBHOOK_SECRET` | (dev-secret) | compose value (local only) | Secrets Manager |
| `RAS_LOG_FORMAT` | (text) | `json` | `json` |
| `RAS_DEVICE` | (auto) | `cpu` | worker `cpu` or `cuda`; API unset |
| `RAS_TRANSCRIBER` | (transkun) | (transkun) | `var.transcriber` |

## 13. Local Development Setup

All commands below were checked against `scripts/setup.sh`, `pyproject.toml`, `ras/tools/cli.py`,
`frontend/package.json`, `docker-compose.yml` and `Dockerfile`. Run them from the repository root
(`Talentgum/`) unless stated otherwise.

### 13.1 Prerequisites

| Software | Version | Why |
|---|---|---|
| Python | 3.12 (3.11 allowed by `pyproject.toml`; 3.13+ not supported) | PyTorch 2.2 / Transkun |
| FFmpeg | any recent, on `PATH` | decoding recordings, cutting clips |
| Node.js + npm | Node 22 is what the Dockerfile uses | building the React frontend |
| Docker + compose | optional | AWS-shaped local stack, integration tests |
| Terraform | optional, CI uses 1.9.8 | infrastructure checks |
| Disk | a few GB | PyTorch wheels, optional models (hFT 21 MB, dynamics 6 MB, Kong 164 MB) |

macOS: `brew install python@3.12 ffmpeg node`.

### 13.2 Repository setup and dependencies

```bash
git clone https://github.com/Mohitclan/Talentgum.git
```

```bash
cd Talentgum
```

```bash
scripts/setup.sh
```

`setup.sh` creates `.venv` (working around a Homebrew Python whose venv cannot install pip), pins
`llvmlite<0.45`/`numba<0.62` on Intel Macs, installs `-e ".[dev,transkun,service]"`, tries to add Basic Pitch
with its ONNX runtime (optional), fixes a hidden editable-install `.pth` if needed, and runs the fast tests.

Manual alternative:

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev,transkun,service]"
```

Add `aws` for S3/SQS/PostgreSQL and `models` for the Kong pedal model when needed:

```bash
.venv/bin/pip install -e ".[dev,transkun,service,aws,models]"
```

Optional model weights (ask before downloading client-facing builds; see `docs/HANDOFF.md` working agreements):

```bash
.venv/bin/ras models download hft dynamics
```

### 13.3 Environment configuration

Nothing is required for local work: defaults give SQLite, local files, a polling queue, open auth and the
`dev-secret` webhook key. See section 12 for overrides.

### 13.4 Database setup and migrations

No setup step: the schema is created on first start (`make_session_factory`). There are no migrations. To
reset local data, stop the server and delete the data directory (for example `data/service/`).

### 13.5 Run the backend (API + worker thread)

```bash
.venv/bin/ras serve --data-dir data/service
```

- API: `http://127.0.0.1:8000/v1/...`, OpenAPI: `http://127.0.0.1:8000/docs`
- Legacy UI: `http://127.0.0.1:8000/ui/`
- React app (after building it): `http://127.0.0.1:8000/app/`

The first job loads Transkun (slow); later jobs reuse it.

Seed the songs and a rubric before assessing. Either use the legacy UI ("Add a song", "Add a rubric"), the
API, or a manifest with `ras ingest`. Minimal API sequence:

```bash
curl -s -X POST "http://127.0.0.1:8000/v1/files?kind=reference" -F "file=@reference/songs/ode_to_joy.mxl"
```

```bash
curl -s -X POST http://127.0.0.1:8000/v1/songs -H "Content-Type: application/json" -d '{"song_id":"ode_to_joy","title":"Ode to Joy","reference_file_id":"<file_id from above>"}'
```

```bash
curl -s -X POST http://127.0.0.1:8000/v1/rubrics -H "Content-Type: application/json" --data @data/rubrics/talentgum_criteria_v1.json
```

### 13.6 Run a separate worker (optional)

```bash
.venv/bin/ras serve --data-dir data/service --no-with-worker
```

```bash
.venv/bin/ras worker --data-dir data/service
```

### 13.7 Run the frontend

```bash
cd frontend && npm install && npm run dev
```

Vite serves `http://127.0.0.1:5173/app/` and proxies `/v1` to `RAS_API` (default `http://127.0.0.1:8000`).
Production build (writes `ras/service/app/`, then `ras serve` serves it at `/app/`):

```bash
cd frontend && npm run build
```

### 13.8 Demo data without any AI model

```bash
.venv/bin/python scripts/seed_demo.py
```

```bash
.venv/bin/ras serve --data-dir data/demo --no-with-worker
```

`seed_demo.py` deletes and recreates `data/demo` (unless `--keep`), renders 8 synthetic takes, and runs
them through the real API, worker, pipeline and rubric with the ground-truth transcriber. Measured on
2026-11-09 on this machine: about 1-2 minutes **per take**, because hFT weights were present in `./models`
and the TalentGum rubric asks for the hFT second opinion. With an empty `RAS_MODELS_DIR` it skips hFT and is
much faster (the result then carries `model_unavailable: hft (not_downloaded)`).

### 13.9 One-off CLI usage

```bash
.venv/bin/ras synth --out data/synth --n 30
```

```bash
.venv/bin/ras assess data/synth/refs/twinkle.musicxml data/synth/audio/rec_000.m4a --start-s 2.0 --out data/runs/result.json
```

```bash
.venv/bin/ras benchmark --data data/synth --models ground-truth,transkun
```

Use `--rubric data/rubrics/talentgum_criteria_v1.json` for the client's 22 criteria (the default is
`dev_placeholder.json`).

### 13.10 AWS-shaped stack locally (Docker)

```bash
docker compose up -d --build
```

API + UI on `http://127.0.0.1:8088/ui/` (and `/app/`), one worker, PostgreSQL, SeaweedFS, ElasticMQ.

```bash
.venv/bin/python scripts/smoke_stack.py --url http://127.0.0.1:8088 --recording rec_001
```

(needs `data/synth` from `ras synth`). Stop and delete local data:

```bash
docker compose down -v
```

### 13.11 Verifying a working setup

| Check | Expected |
|---|---|
| `curl -s http://127.0.0.1:8000/v1/health` | `{"status":"ok","transcriber":"transkun","auth":"open","storage":"local","queue":"db"}` |
| `.venv/bin/ras criteria` | table of 22 criteria |
| `.venv/bin/ras models list` | three models with `available` yes/no |
| `.venv/bin/pytest` | fast suite passes (131 selected on 2026-11-09) |
| `/ui/` | "Assess a recording", "Review queue", "Songs" sections render |

## 14. Testing and Debugging

### 14.1 Frameworks and markers

- **pytest** (`tests/`), configured in `pyproject.toml`: `testpaths = ["tests"]`,
  `addopts = "-m 'not slow and not cloud' -q"`.
- Markers: `slow` (needs a neural model: Transkun or downloaded weights), `cloud` (needs the docker compose
  stack: PostgreSQL, SeaweedFS, ElasticMQ).
- **ruff** for lint (`ruff check ras tests scripts`).
- **terraform test** with mocked providers (`infra/terraform/tests/plan.tftest.hcl`).
- The frontend has **no automated tests** (only `tsc` type checking during `npm run build`).
- `tests/conftest.py` points `RAS_MODELS_DIR` at an empty temp directory for every non-slow test, so fast
  tests never use downloaded weights, and resets the global `ModelHub`.

Collected on 2026-11-09: 135 tests; the default run selects 131 and deselects the 4 `slow` tests.
`tests/test_cloud_stack.py` skips itself at module level unless `RAS_STORAGE=s3`. The fast suite passed
(exit code 0) on this Mac (Python 3.12.16 in `.venv`).

### 14.2 Test inventory

| File | Covers | Kind |
|---|---|---|
| `test_reference.py` | MusicXML/MIDI loading, repeats, ties, tempo | unit |
| `test_audio.py` | decode, quality gate, crop, level | unit |
| `test_align_errors.py` | matcher and error classes | unit |
| `test_pipeline.py` | `assess()` end to end with ground truth | integration (no model) |
| `test_rubric.py` | rubric validation, maps, renormalisation | unit |
| `test_criteria.py` | all 22 criteria, fallbacks, models_needed | unit |
| `test_verify.py` | spectral missing-note check | unit |
| `test_melody.py` | melody isolation, harmonics, reference fit | unit |
| `test_gaps.py` | Phase 1 close-out gaps (restarts, tempo changes, pedal, late start) | unit/integration |
| `test_eval.py` | metrics, splits, bootstrap | unit |
| `test_segment.py` | class splitter | unit/integration |
| `test_service.py` | API, worker, queue, idempotency, webhooks | integration (TestClient + SQLite) |
| `test_tenancy_privacy.py` | tenant isolation, keys, erasure, retention, audit | integration |
| `test_ingest_evaluate.py` | manifest ingest, evaluation | integration |
| `test_cloud_unit.py` | S3/SQS adapters with fakes, settings checks, SSRF guard | unit |
| `test_transkun.py` | real Transkun | slow |
| `test_models_slow.py` | hFT, Kong, dynamics with real weights | slow |
| `test_cloud_stack.py` | PostgreSQL + S3 + SQS: concurrent schema creation, tags, erasure, 3 workers racing for 6 jobs | cloud |

### 14.3 Running tests

```bash
.venv/bin/pytest
```

```bash
.venv/bin/pytest -m slow
```

```bash
.venv/bin/pytest tests/test_service.py -k idempotency -q
```

```bash
docker compose up -d --wait postgres s3 elasticmq && docker compose run --rm tests
```

```bash
.venv/bin/ruff check ras tests scripts
```

```bash
cd infra/terraform && terraform fmt -check -recursive && terraform init -backend=false -input=false && terraform validate && terraform test
```

CI (`.github/workflows/ci.yml`) runs three jobs on pushes to `main` and on pull requests: `test`
(Ubuntu 24.04, Python 3.12, FFmpeg, CPU torch 2.2.2, `pip install -e ".[dev,transkun,service]"`, ruff,
pytest), `terraform` (fmt, init, validate, test with Terraform 1.9.8) and `stack` (build images, start
stand-ins, run the `cloud` tests).

### 14.4 Debugging procedures

| Goal | How |
|---|---|
| See exactly what was decided for one recording | `ras assess ref audio --out result.json --midi-out perf.mid`; open the MIDI next to the score; read `notes`, `warnings`, `confidence.reasons` |
| Separate transcription errors from alignment errors | `--transcriber ground-truth` in benchmarks/tests, or compare `ras benchmark --models ground-truth,transkun` |
| Re-run scoring quickly | transcription is cached in `<RAS_DATA_DIR>/transcription_cache` (service) or use `ras benchmark --cache DIR` |
| Inspect a job | `GET /v1/assessments/{id}`: `attempts`, `error_code`, `error_detail` (the worker stores the last 1500 chars of the traceback for crashes) |
| Inspect the DB locally | `sqlite3 data/service/ras.db "select id,status,attempts,error_code from assessments order by created_at desc limit 10;"` |
| Watch the worker | run `ras worker` in its own terminal; logs on stdout; one EMF JSON line per job |
| Check a model loads | `ras models list`; result warnings `model_unavailable: <name> (<reason>)` |
| Debug the UI | `npm run dev` + browser devtools; API errors arrive as problem+json with `code` |

### 14.5 Common errors

| Symptom | Cause | Fix |
|---|---|---|
| `RuntimeError: unsafe settings for RAS_ENV=...` | non-local env with `dev-secret`, SQLite, or local storage | set `RAS_WEBHOOK_SECRET`, a PostgreSQL URL and `RAS_STORAGE=s3` |
| `SchemaError: ... older schema (before tenants)` | old local DB | move the data dir aside |
| `TranscriberUnavailable: install the extra` | `transkun` extra missing | `pip install -e ".[transkun]"` |
| `TranscriberUnavailable: RAS_DEVICE=cuda but no CUDA GPU` | CUDA requested without GPU | `RAS_DEVICE=cpu` or `auto` |
| Job `rejected`, `recording_quality_low` | quality gate (`too_short`, `too_long`, `too_quiet`, `clipping`, `mostly_silence`) | re-record; long classes go through `ras segment` first |
| Job `failed`, `decode_failed` | FFmpeg missing or unreadable file | install FFmpeg; check the file |
| Job `failed`, `worker_timeout` | worker died 3 times or took > 900 s | check worker logs/memory; long CPU jobs |
| `409 idempotency_key_reused` | same key with a different body | new key per distinct submission |
| `401 this server requires an X-API-Key` | a tenant key exists | send `X-API-Key`; in the React app use Connection settings |
| `422 invalid_rubric: criterion weights must sum to 1.0` | weights | fix weights (sum exactly 1.0) |
| Criteria `not_assessed` | missing marks, no teacher profile, no model, keyboard without velocity | read `reason`; see `docs/CRITERIA.md` |
| `total_score: null`, `withheld` | reference fit below `min_reference_fit` | likely a different song; teacher review |
| Very slow jobs | CPU Transkun (~1x real time) plus hFT second opinion (~same again) | GPU, fewer second opinions, or accept |
| `pip` fails on Intel Mac (llvmlite) | missing wheel | use `scripts/setup.sh` |

### 14.6 Log locations

| Run mode | Where |
|---|---|
| Laptop | terminal running `ras serve` / `ras worker` |
| docker compose | `docker compose logs -f api worker` |
| AWS | CloudWatch `/ras/<env>/api`, `/ras/<env>/worker`, `/ras/<env>/admin`; metrics namespace `RAS`; dashboard from `monitoring.tf` |

## 15. Deployment and Infrastructure

> **Verified status:** the infrastructure is defined in Terraform and checked offline (`terraform validate`,
> `terraform test` with mocked providers). **Nothing has been applied to AWS**: no account existed when it was
> written (`docs/DEPLOY.md`, `docs/HANDOFF.md`). Items below marked *(defined)* come from the Terraform code;
> items marked *(recommended)* are not in the repository.

### 15.1 Build process

```text
Dockerfile
  stage web      node:22-slim      npm ci; npm run build -> /web/dist
  stage build    python:3.12-slim  venv; torch + torchaudio 2.2.2 from TORCH_INDEX (cpu or cu121)
                                   pip install ".[transkun,service,aws,models]"
                                   copy ras/ and the built frontend (-> ras/service/app)
                                   ras models download $DOWNLOAD_MODELS  (default "hft dynamics")
  stage runtime  python:3.12-slim  ffmpeg + libsndfile1; user ras (UID 10001)
                                   RAS_DATA_DIR=/data, RAS_MODELS_DIR=/opt/models, EXPOSE 8000
                                   HEALTHCHECK GET /v1/health
                                   CMD ras serve --host 0.0.0.0 --port 8000 --no-with-worker
  stage test     runtime + pytest + tests/ + data/rubrics;  CMD pytest -m cloud
```

| Build | Command |
|---|---|
| CPU image | `docker build -t ras .` |
| GPU image (CUDA 12.1 wheels) | `docker build -t ras-gpu --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu121 .` |
| With Kong too | `--build-arg DOWNLOAD_MODELS="hft dynamics kong"` |
| No models | `--build-arg DOWNLOAD_MODELS=""` |
| For ECR | `docker build --platform linux/amd64 -t <ecr-repo>:<tag> .` |

### 15.2 Production architecture *(defined)*

See the diagram in section 4.3. Resources by file:

| File | Resources |
|---|---|
| `versions.tf` | providers (aws ~> 5.70, random ~> 3.6), S3 backend (configured at init), default tags `Project/Environment/ManagedBy`, `local.name = "ras-<env>"` |
| `network.tf` | security groups (alb, app, db), ALB (idle timeout 120 s), target group (health `/v1/health`), HTTPS listener (with certificate) or HTTP listener (without) |
| `storage.tf` | S3 bucket (public access block, SSE, TLS-only policy, no versioning, lifecycle), SQS `jobs` (retention 1 day, visibility 30 s), ECR (scan on push, immutable tags, lifecycle), webhook secret |
| `database.tf` | RDS PostgreSQL 16 (gp3, encrypted, `manage_master_user_password`, `rds.force_ssl=1`, slow-query log 1 s, Multi-AZ and deletion protection in production, backups 14 days prod / 3 staging) |
| `ecs.tf` | cluster (Container Insights), log groups, task definitions api / worker_cpu / worker_gpu / admin, services api and worker (circuit breaker with rollback), step autoscaling on SQS backlog, EventBridge daily purge |
| `gpu.tf` | GPU launch template (ECS GPU AMI from SSM, IMDSv2, hop limit 1, `ECS_AWSVPC_BLOCK_IMDS`), ASG from 0, capacity provider |
| `iam.tf` | execution role (+ read the two secrets), task role (one bucket, one queue, ECS Exec), events role |
| `monitoring.tf` | SNS email topic, 6 alarms, monthly budget, CloudWatch dashboard |
| `outputs.tf` | `api_url`, `ecr_repository`, `bucket`, `queue_url`, `db_endpoint`, `cluster`, `webhook_secret_arn`, `admin_run_task` |

Sizing defaults: API Fargate 512 CPU / 1024 MiB x 2; CPU worker 2048 / 4096 MiB, 30 GiB ephemeral storage,
min 1 / max 4; GPU worker 3584 CPU / 14336 MiB, 1 GPU on `g4dn.xlarge`; RDS `db.t4g.small`, 20 GB (autoscaling
to 100 GB).

Autoscaling: scale out +1 when SQS visible messages >= 3 for 2 minutes (+2 when 10 or more above the
threshold), scale in -1 when the queue is empty for 15 minutes; cooldowns 120 s / 300 s; min 1 worker so
stuck-job recovery always runs.

### 15.3 Deployment procedure *(from `docs/DEPLOY.md`)*

Prerequisites once per account: region (`ap-south-1` default; confirm data residency), a VPC with two
public and two private subnets with NAT or VPC endpoints, an ACM certificate (production refuses to plan
without one), an S3 bucket for Terraform state, and the `Environment` cost-allocation tag activated.

```bash
TAG=$(date +%Y-%m-%d)-$(git rev-parse --short HEAD)
```

```bash
aws ecr get-login-password --region ap-south-1 | docker login --username AWS --password-stdin <account>.dkr.ecr.ap-south-1.amazonaws.com
```

```bash
docker build --platform linux/amd64 -t <ecr-repo>:$TAG . && docker push <ecr-repo>:$TAG
```

```bash
cd infra/terraform && cp staging.tfvars.example staging.tfvars
```

```bash
terraform init -backend-config="bucket=<state-bucket>" -backend-config="key=ras/staging.tfstate" -backend-config="region=ap-south-1"
```

```bash
terraform apply -var-file=staging.tfvars
```

First run only: the ECR repository is created by Terraform, so apply once with
`-target=aws_ecr_repository.ras`, push the image, then apply everything.

After the first apply:

1. Create the client tenant with the `admin_run_task` output (`ras tenant-create talentgum`); copy the key from
   log group `/ras/<env>/admin` and delete that log stream.
2. Read the webhook secret once (`aws secretsmanager get-secret-value --secret-id <webhook_secret_arn>`).
3. Confirm the SNS subscription email.
4. Run `scripts/smoke_stack.py --url <api_url> --api-key <key>`.

### 15.4 Operations reference

| Topic | Implementation | Status |
|---|---|---|
| Reverse proxy / TLS | ALB terminates TLS (TLS 1.3 policy); uvicorn behind it with proxy headers | defined |
| Process management | ECS services; worker `stopTimeout 120` s, SIGTERM finishes the current job; compose `restart: unless-stopped`, `stop_grace_period: 120s` | defined |
| Database deployment | RDS; schema created by the app on start under an advisory lock | defined; **no migrations** |
| Configuration | env vars + secrets in task definitions (`local.app_env`, `local.app_secrets`) | defined |
| Monitoring | 6 alarms: API 5xx > 5 / 5 min, unhealthy host, oldest SQS message > 15 min, any `failed` job in 15 min, RDS CPU > 80 %, RDS free storage < 2 GB; dashboard; budget alerts | defined |
| Backups | RDS automated backups (14 days prod, 3 staging); S3 has no versioning by design | defined |
| Rollback | ECS deployment circuit breaker with automatic rollback; immutable image tags allow redeploying a previous tag (`terraform apply -var image_tag=<old>`) | defined / recommended |
| Retention | daily `ras purge-audio --older-than-days <audio_retention_days>` (default 90) at 21:30 UTC; S3 lifecycle backstop +30 days | defined |
| Cost | monthly budget (default 300 USD) | defined |
| GPU | only after a measured benchmark (`docs/DEPLOY.md` section 3) | not run |
| Schema migrations | add Alembic before the first schema change on a live DB | recommended (PHASES.md) |
| Load/security testing | listed as open items | not done |

### 15.5 GPU decision procedure *(from `docs/DEPLOY.md`)*

Build the CUDA image, run `ras benchmark --models transkun` with `RAS_DEVICE=cuda` on a `g4dn.xlarge`, then
compare cost per audio hour = instance price per hour x (transcription seconds per audio minute / 60) with
the Fargate CPU worker at its measured speed. Switch `worker_mode = "gpu"` and set `gpu_image_tag` only if
it wins.
