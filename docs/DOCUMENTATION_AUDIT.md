# Documentation Audit

> Audit of the developer documentation set created on **2026-11-09** for the repository `Talentgum`
> (commit `cccd068`, branch `local/main-with-replayed-fix`, working tree clean at the time of inspection).
> No application code, configuration or existing documentation was modified.

## 1. Deliverables

| File | What it is | Size (approx.) |
|---|---|---|
| `DEVELOPER_GUIDE.html` | Full guide, sections 0-19, self-contained (inline CSS/JS, no network needed) | 300 KB |
| `DEVELOPER_GUIDE_ASCII.txt` | Same content for terminals, pure ASCII | 4,300 lines |
| `ARCHITECTURE_NOTES.md` | Key decisions + guide sections 4, 6, 10, 11 | 660 lines |
| `API_REFERENCE.md` | Guide section 8 | 470 lines |
| `DATABASE_REFERENCE.md` | Guide section 7 | 260 lines |
| `SETUP_AND_DEPLOYMENT.md` | Guide sections 12-15 | 520 lines |
| `KNOWN_ISSUES.md` | Guide section 17 | 70 lines |
| `DOCUMENTATION_AUDIT.md` | This file | |

The HTML guide, the ASCII guide and the five Markdown references were generated from **one Markdown source**
(written for this task, kept outside the repository), so the three formats carry identical facts. Section
numbers in the references match the guide.

## 2. What was inspected

| Area | Files read in full | Files read in part / outlined |
|---|---|---|
| Project docs | `README.md`, `docs/HANDOFF.md`, `docs/PHASES.md`, `docs/DEPLOY.md`, `docs/CHANGES_2026-10.md`, `docs/CRITERIA.md`, `docs/compliance/DECISIONS.md` | `docs/CLASS_RECORDINGS.md` (method, output, run, review), `models/README.md`, `models/*/MODEL.json` |
| Packaging / build | `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.gitignore`, `.github/workflows/ci.yml`, `scripts/setup.sh` | `scripts/seed_demo.py`, `scripts/smoke_stack.py` |
| Service | `ras/service/config.py`, `db.py`, `api.py`, `services.py`, `queue.py`, `worker.py`, `storage.py`, `ingest.py`, `evaluation.py` | `ras/service/ui/index.html` (API calls, screen sections) |
| Engine | `ras/pipeline.py`, `ras/types.py`, `core/audio/decode.py`, `core/score/reference.py`, `core/transcribe/base.py`, `cache.py`, `core/rubric/engine.py`, `core/confidence.py`, `core/criteria.py`, `core/align/matcher.py` | `core/errors/analyze.py` (data model, `analyze()`), `transkun_adapter.py`, `dynamics_model.py`, `melody.py`, `verify.py`, `second_opinion.py`, `profile.py`, `feedback.py`, `expression.py` (docstrings, function lists) |
| Models | `ras/models/__init__.py`, `ras/models/hub.py` | `ras/models/safe_load.py` (header); vendored model code not reviewed line by line |
| CLI | `ras/tools/cli.py` | `ras/tools/sbom.py` (outline) |
| Offline tools | | `ras/segment/*`, `ras/synth/*`, `ras/eval/*` (module and function docstrings) |
| Frontend | `package.json`, `vite.config.ts`, `tsconfig.json`, `index.html`, `src/main.tsx`, `api.ts`, `state.tsx`, `App.tsx` | `model.ts`, all pages (routing, API calls, polling, sharing), components (exports) |
| Infrastructure | `variables.tf`, `outputs.tf`, `versions.tf`, `ecs.tf`, `staging.tfvars.example`, `infra/local/postgres-init.sql` | `network.tf`, `storage.tf`, `database.tf`, `gpu.tf`, `iam.tf`, `monitoring.tf`, `tests/plan.tftest.hcl` (resources and key settings) |
| Tests | `tests/conftest.py` (fixtures), test names of every file, `test_validation_errors_are_problem_json` | test bodies in general |
| Data | `data/rubrics/talentgum_criteria_v1.json`, start of `dev_placeholder.json` | `data/private/` and `data/runs/` were listed only; their contents (student clips, manifests with student ids) were deliberately **not** copied into the docs |

Not inspected: `TalentGum_Project_Plan.xlsx` (planning spreadsheet outside the repository),
`reference/client/*.docx` (client questionnaire reply), `docs/compliance/sbom-image.cdx.json` and
`licences-image.md` beyond their role, `frontend/package-lock.json`, the built bundle in `ras/service/app/`,
and git history beyond `git log --oneline`.

## 3. Validation performed

### 3.1 Technical accuracy

| Check | Method | Result |
|---|---|---|
| Endpoints | Listed `app.routes` from `create_app()` with FastAPI's `TestClient` | 26 application routes, all documented; no undocumented route |
| Error shapes | Called the app with `TestClient`: unknown route, empty body, missing song, bad extension | Service errors are problem+json; validation 422 and unknown 404 are not (documented as KI-2) |
| Health / identity | `GET /v1/health`, `GET /v1/me` in open mode | Responses match the guide |
| Real result example | Ran `scripts/seed_demo.py` into a scratch directory (8 synthetic takes through API, worker, pipeline, rubric) | Assessment view in section 8.8 is copied (abridged) from real output; also revealed KI-14 |
| Database fields | Every column read from `ras/service/db.py` | All tables and columns documented |
| Environment variables | Searched `ras/`, `scripts/`, `frontend/`, `Dockerfile`, compose, Terraform for `RAS_*`/`AWS_*` and `os.environ` | 31 variables documented, each with the file that reads it |
| Commands | Checked against `ras/tools/cli.py` options, `package.json` scripts, compose and Dockerfile | Commands match; `models/README.md`'s `--all` flag does not exist (KI-7) |
| Tests | Ran `.venv/bin/pytest` (fast suite) | Exit code 0; 131 selected, 4 `slow` deselected, cloud module skipped (no stack) |
| File paths | Every path in the guide comes from the directory listing | Paths exist at commit `cccd068` |
| Diagrams | Drawn from the call graph in `pipeline.py`, `api.py`, `worker.py`, `queue.py` and the Terraform resources | Reflect the code; AWS diagram marked "defined, not applied" |
| Secrets | Reviewed outputs for keys, passwords, tokens, student names | None included; local compose credentials replaced by placeholders in `.env.example` |

### 3.2 HTML validation

| Check | Result |
|---|---|
| Internal links | Script over every `href="#..."`: 0 broken (150 sidebar links, breadcrumbs, TOC) |
| Search | "idempotency key" returns relevant sections; nonsense query shows "No matches" |
| Code blocks | 89 blocks, 89 copy buttons, syntax highlighting applied (bash, json, python); diagrams unhighlighted in monospace |
| Navigation | Sidebar collapsible groups, active-section highlight, sticky breadcrumb, right-hand "On this page" list, back-to-top |
| Themes | Light and dark verified visually; follows the OS setting until toggled; choice kept in `localStorage` |
| Responsive | 1400 px (three columns), 800 px, 375 px mobile (off-canvas menu, no horizontal page scroll) |
| Self-contained | No external scripts, stylesheets or fonts; opens from `file://` |
| Browser compatibility | Checked in the Chromium-based preview pane only. Uses standard ES5-style JS plus regex lookbehind (Safari 16.4+, all current Chrome/Edge/Firefox) and CSS `color-mix` for the translucent top bar (falls back to no translucency where unsupported). Not tested in Safari or Firefox |

### 3.3 ASCII validation

| Check | Result |
|---|---|
| Character set | Generator rejects any character outside printable ASCII; output passed |
| Width | Prose wrapped at 100 columns; tables fit 100 columns; diagrams and JSON examples at most 112 columns; 7 shell commands are longer (126-178 columns, kept on one line so they stay copyable) |
| Diagram alignment | Spot-checked the architecture, ER and status-machine diagrams in the generated text |
| Completeness | All 20 sections (0-19) present with tables rendered as ASCII grids |

## 4. What could not be verified

| Item | Why | Where marked |
|---|---|---|
| Anything on real AWS | No account; Terraform never applied | Section 15 "(defined)" |
| Docker image behaviour | Image not built during this audit (CLI default rubric path in the image: KI-6) | KI-6 "by reading" |
| docker compose integration tests | Stack not started | Section 14 |
| Slow tests (Transkun, hFT, Kong, dynamics) | Not run; models partly present locally | Section 14 |
| Frontend runtime behaviour | App not run in a browser; documented from source | Section 5 |
| Legacy UI `/ui/` details | Read for API usage and screen headings only | Section 5 |
| `ras segment`, `ras finetune`, `ras calibrate` runtime behaviour | Documented from code docstrings and `docs/CLASS_RECORDINGS.md`, not executed | Sections 10.11-10.13 |
| Accuracy claims | Repository numbers are synthetic; quoted as such | Sections 1.5, 17.3 |
| Behaviour when a student is erased mid-job | Inferred only | PR-1 |

## 5. Assumptions

1. The checked-out branch `local/main-with-replayed-fix` (merge of `fix/replayed-notes-count` into the local
   main) is the version to document.
2. "Teachers" and "students" are the TalentGum users described in the docs; the code has no notion of them
   beyond the frontend's UI switch.
3. Statements in `docs/DEPLOY.md` about measured runs (2026-10-27) and `docs/CHANGES_2026-10.md` (real clips)
   are quoted as the authors' measurements, not re-run.
4. The local `.venv` package versions are reported as observed, not as requirements.

## 6. Missing implementation details found

Not implemented (verified absent): user accounts, roles and permissions; login/registration; rate limiting;
database migrations; CORS configuration; webhook delivery retries beyond 3 inline attempts; frontend tests;
song/rubric management in the React app; clip review screen; "score only the assigned bars" mode;
Alembic; load tests. No `TODO`/`FIXME` markers exist in the code.

## 7. Keeping the documentation current

Re-check these after changes, in this order: `ras/service/api.py` (section 8), `ras/service/db.py`
(section 7), `ras/service/config.py` and `infra/terraform/ecs.tf` (section 12), `ras/pipeline.py`
(sections 6.6 and 10), `ras/core/rubric/engine.py` (section 10.4), `pyproject.toml` / `package.json`
(section 2), and `docs/HANDOFF.md` (status). The HTML and ASCII guides must be edited together.
