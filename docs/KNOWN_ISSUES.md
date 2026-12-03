# RAS Known Issues and Technical Debt

> Confirmed issues, potential risks and documented product limitations.
>
> Source: repository Talentgum, commit cccd068 (branch local/main-with-replayed-fix). Inspected 2026-11-09. Generated from the same source as `DEVELOPER_GUIDE.html` and
> `DEVELOPER_GUIDE_ASCII.txt`; section numbers (for example "section 9.6") refer to that guide.

## 17. Known Limitations and Technical Debt

Legend: **Confirmed** = verified by reading the code and, where noted, by running it on 2026-11-09.
**Potential** = a risk inferred from the code, not reproduced. No `TODO`, `FIXME`, `XXX` or `HACK` markers
exist in `ras/`, `frontend/src/`, `scripts/`, `tests/` or `infra/`.

### 17.1 Confirmed issues

| ID | Area | Issue | Evidence | Impact | Suggested fix |
|---|---|---|---|---|---|
| KI-1 | Worker / references | The `bpm` given when creating a song or reference is used to compute the stored metadata but **not** when assessing: the worker calls `load_reference(path)` without `bpm` | `services.add_reference` passes `bpm`; `worker._process` does not; `references` has no "override" column | A score without tempo (the docs mention Believer) shows the override in `/v1/songs` but is assessed at 100 bpm; tempo-related criteria are off | Store the override separately (e.g. `bpm_override`) and pass it to `load_reference` in the worker only when set (passing the stored `bpm` always would flatten MusicXML tempo changes) |
| KI-2 | API errors | Request-validation errors and unknown paths are not RFC 9457 problem details | Ran `TestClient`: `POST /v1/assessments {}` -> `422 application/json {"detail":[...]}`; `GET /v1/nope` -> `404 {"detail":"Not Found"}` | Clients must handle two error shapes | Register handlers for `RequestValidationError` and `starlette.exceptions.HTTPException` |
| KI-3 | Database | No migrations; `create_all` never alters tables; `SCHEMA_VERSION` is unused | `ras/service/db.py` | Any column change breaks deployed databases | Add Alembic before the first live schema change (also in `docs/PHASES.md`) |
| KI-4 | Security | No user accounts or roles; the React Student/Teacher switch is client-side only; any key holder can erase students, read the audit log and all recordings | `api.py`, `frontend/src/state.tsx` | Unsuitable for direct student access with a shared key | Server-side identities and roles (section 18.6) |
| KI-5 | Uploads | The full upload is read into memory before the 50 MB check | `api.upload`: `await file.read()` then `save_file` checks size | Memory pressure / easy DoS on the API task | Stream with a size cap, or enforce at the ALB / a middleware |
| KI-6 | CLI in the image | `DEFAULT_RUBRIC` is resolved relative to the installed package (`parents[2]/data/rubrics/dev_placeholder.json`) | `ras/tools/cli.py` | In the Docker image (non-editable install) `ras assess` without `--rubric` and `ras finetune prepare` will not find the file (**not run in the image**: by reading) | Ship rubrics as package data or require `--rubric` |
| KI-7 | Docs | `models/README.md` says `ras models download --all`; no `--all` option exists (no names = all) | `ras/tools/cli.py` `models_download` | Command fails as written | Fix the README |
| KI-8 | Dependencies | Imported but not declared: `scikit-learn` (via librosa), `rich` (via typer), `moduleconf` (via transkun) | imports in `analyze.py`, `calibrate.py`, `cli.py`, `transkun_adapter.py` | A dependency change upstream could break installs | Declare them in `pyproject.toml` |
| KI-9 | Webhooks | Delivery is synchronous inside the worker loop (3 tries x 10 s timeout + pauses), with no persistent retry or record of failures | `worker._notify` | A down receiver delays each job by up to ~31 s; notifications can be lost | Queue webhook deliveries; store attempts |
| KI-10 | Results | The pipeline's `result.assessment_id` (`asm_<12 hex>`) differs from the service's assessment id (`asm_<16 hex>`) | `pipeline.assess`, `services.create_assessment`; seen in demo output | Confusing when reading stored JSON | Pass the service id into `assess()` |
| KI-11 | Rubric bands | Band ranges share edges (55 and 80 belong to two bands); the first matching band in JSON order wins | `score_analysis` | Implicit behaviour at boundaries | Document or use half-open ranges |
| KI-12 | Frontend types | `Review.review_id` is typed `string`; the API returns an integer | `frontend/src/api.ts` vs `api.py` | Harmless today | Fix the type |
| KI-13 | Frontend quality | No frontend tests; no ESLint dependency although the code contains an `eslint-disable` comment | `frontend/package.json` | Regressions caught only by `tsc` | Add Vitest/Playwright and ESLint |
| KI-14 | Demo script | `scripts/seed_demo.py` is described as needing no model, but uses downloaded weights in `./models` if present (rubric asks for hFT) | Run on 2026-11-09: ~56-124 s per take, `models_and_expression` 123 s | Slow demos | Set an empty `RAS_MODELS_DIR` inside the script |
| KI-15 | Information exposure | `/v1/health`, `/v1/criteria`, `/docs`, `/openapi.json` need no key; health reveals auth mode, storage, queue and transcriber | `api.py` | Minor | Trim health output outside local |
| KI-16 | Abuse protection | No rate limiting anywhere | whole service | Brute force of keys is impractical (256-bit), but uploads/assessments can be flooded | ALB/WAF rate rules or middleware |
| KI-17 | Proxy trust | uvicorn trusts forwarded headers from any address | `cli.serve` | Only matters if the container is exposed without the ALB | Restrict `forwarded_allow_ips` |
| KI-18 | Erasure completeness | `delete_student` leaves `teacher_profiles.assessment_ids` pointing at erased assessments | `services.delete_student` | Dangling ids (profiles are built from teacher recordings, so personal data impact is low) | Clean up or document |
| KI-19 | Duplication | Two UIs; the React app has no song/rubric admin and links to `/ui/` | `App.tsx` | Two places to maintain | Port admin screens or retire `/ui/` |

### 17.2 Potential risks (not reproduced)

| ID | Risk | Reasoning |
|---|---|---|
| PR-1 | Erasing a student while a worker processes one of their jobs | The worker holds the row in its session; after `DELETE /v1/students/{id}` removes it, the worker's commit may fail (stale row) inside the exception handler too, which could end `run_forever` for that worker. Needs a test |
| PR-2 | `match_groups` is an O(R x Q) Python loop | Fine for the 5-minute cap; slow if the cap is raised |
| PR-3 | SQLite with API + worker thread | `timeout=30` and per-request sessions; adequate locally, not for concurrency |
| PR-4 | Pinned old ML stack | torch 2.2.2, numpy < 2, Python <= 3.12; upgrades need re-benchmarking |
| PR-5 | Key revocation by prefix | `ras key-revoke <prefix>` revokes every active key with that 12-char prefix (collisions are very unlikely) |
| PR-6 | Unknown `status` filter values | `GET /v1/assessments?status=foo` silently returns `[]` |
| PR-7 | Deprecation warnings | Starlette warns that its `httpx`-based TestClient is deprecated; `lark` imports deprecated `sre_parse` (tests only) |

### 17.3 Documented product limitations (from `README.md`, `docs/HANDOFF.md`, `docs/CHANGES_2026-10.md`)

- No accuracy measured on real student audio with teacher checks; repository numbers are synthetic.
- Rubric weights and the confidence heuristic are first guesses until calibrated (`ras calibrate`).
- Max 5 minutes per assessment, one performance, 15-minute job timeout, 50 MB uploads.
- Dynamics, articulation and pedal need marks in the score or a teacher benchmark; dynamics also needs a
  velocity-sensitive keyboard or the weak audio model (F1 0.53).
- Note duration is unreliable on class audio (Transkun reports ~0.04 s notes); note order scores ~100 almost
  always by design of the alignment.
- The 0.7 reference-fit threshold was set on the same 20 cases it was checked on.
- The class splitter has only seen synthetic classes; no clip review screen; no "score only assigned bars" mode.
- The missing-note audio check is off by default (did not separate cases on synthetic audio).
- hFT doubles CPU time when enabled.

### 17.4 Missing tests

Frontend (none); RFC 9457 shape for validation errors; concurrent erasure vs processing (PR-1); the Docker
image's CLI defaults (KI-6); Terraform against a real account; load and failure tests (listed as open in
`docs/CHANGES_2026-10.md`).
