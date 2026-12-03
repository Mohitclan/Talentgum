# RAS API Reference

> Every `/v1` endpoint, payload, error and the outbound webhook.
>
> Source: repository Talentgum, commit cccd068 (branch local/main-with-replayed-fix). Inspected 2026-11-09. Generated from the same source as `DEVELOPER_GUIDE.html` and
> `DEVELOPER_GUIDE_ASCII.txt`; section numbers (for example "section 9.6") refer to that guide.

## 8. Complete API Reference

All routes are defined in `ras/service/api.py`; their logic is in `ras/service/services.py`. The route list
below was verified by enumerating `app.routes` of `create_app()` on 2026-11-09. Interactive OpenAPI docs are
served at `/docs` (Swagger UI), `/redoc` and `/openapi.json` (FastAPI defaults, unauthenticated).

### 8.1 Conventions

| Topic | Rule |
|---|---|
| Base path | `/v1` |
| Auth header | `X-API-Key: ras_...` (see 8.2) |
| Tenancy | Every authenticated call acts on the caller's tenant only; ids from another tenant return 404 |
| Content types | JSON bodies; `multipart/form-data` for `POST /v1/files` |
| Errors | `application/problem+json`: `{type, title, status, code, detail}` (RFC 9457). Exceptions: body/query validation -> FastAPI's `422 {"detail":[...]}`; unknown path -> `404 {"detail":"Not Found"}` |
| Idempotency | `Idempotency-Key` header on `POST /v1/assessments` |
| Ids | files `file_<16 hex>`, assessments `asm_<16 hex>`, reviews integer, songs/rubrics caller-chosen slugs |
| Times | ISO-8601 strings, naive UTC (no offset) |

### 8.2 Authentication modes (the `caller` dependency)

| Server state | Request | Result |
|---|---|---|
| No active keys in DB, `RAS_API_KEY` unset | no header | allowed as tenant `local`, actor `local` ("open" mode) |
| No active keys, `RAS_API_KEY` unset | any header value | 401 `unknown or revoked X-API-Key` (an unknown key is rejected even in open mode) |
| At least one active key in DB | no header | 401 `this server requires an X-API-Key` |
| Active key | valid key | tenant of that key, actor = key prefix |
| `RAS_API_KEY` set | header equals it | tenant `local`, actor `shared-key` |
| `RAS_API_KEY` set | missing or other key that does not resolve | 401 `missing or wrong X-API-Key` |

Endpoints **without** the `caller` dependency (no key needed even when keys exist): `GET /v1/health`,
`GET /v1/criteria`, `GET /`, `GET /ui/`, `/app/*`, `/docs`, `/redoc`, `/openapi.json`.

### 8.3 Endpoint summary

| Method | Path | Auth | Success | Purpose |
|---|---|---|---|---|
| GET | `/v1/health` | none | 200 | DB check + server mode |
| GET | `/v1/me` | key | 200 | who am I (tenant, actor) |
| GET | `/v1/criteria` | none | 200 | TalentGum's 22 criteria with groups |
| POST | `/v1/files?kind=audio` (or `reference`) | key | 201 | upload a recording or a score |
| GET | `/v1/files/{file_id}/content` | key | 200 | download bytes (audio reads are audited) |
| POST | `/v1/songs` | key | 201 | create song + reference v1 |
| GET | `/v1/songs` | key | 200 | list songs with reference versions |
| GET | `/v1/songs/{song_id}` | key | 200 | one song |
| POST | `/v1/songs/{song_id}/references` | key | 201 | add a reference version |
| POST | `/v1/songs/{song_id}/teacher-profile` | key | 201 | build teacher benchmark |
| GET | `/v1/songs/{song_id}/teacher-profile` | key | 200 | newest benchmark for a version |
| POST | `/v1/rubrics` | key | 201 | store a rubric (new version) |
| GET | `/v1/rubrics` | key | 200 | list rubric versions |
| POST | `/v1/rubrics/test` | key | 200 | re-score past results with a candidate rubric |
| GET | `/v1/rubrics/{rubric_id}?version=` | key | 200 | rubric body |
| POST | `/v1/assessments` | key | 202 / 200 | queue an assessment (idempotent) |
| GET | `/v1/assessments` | key | 200 | list, filter by status/student |
| GET | `/v1/assessments/{asm_id}` | key | 200 | one assessment (no notes) |
| GET | `/v1/assessments/{asm_id}/notes` | key | 200 | per-note results |
| POST | `/v1/assessments/{asm_id}/review` | key | 201 | teacher review/corrections |
| GET | `/v1/assessments/{asm_id}/reviews` | key | 200 | reviews of an assessment |
| GET | `/v1/review-queue` | key | 200 | `review_required`, oldest first |
| DELETE | `/v1/students/{student_id}` | key | 200 | erase a student's data |
| GET | `/v1/audit?limit=` | key | 200 | audit log, newest first |
| GET | `/`, `/ui/`, `/app/` | none | 307 / 200 | web UIs |

### 8.4 Health and identity

#### GET /v1/health

No auth. Runs `SELECT songs.pk LIMIT 1` to prove the database answers.

```json
{"status": "ok", "transcriber": "transkun", "auth": "open", "storage": "local", "queue": "db"}
```

`auth` is `"keys"` when `RAS_API_KEY` is set or any active key exists. Used by the Docker `HEALTHCHECK`,
the ECS health check and the ALB target group. Errors: 500 if the database is unreachable.

#### GET /v1/me

```json
{"tenant": "local", "actor": "local"}
```

#### GET /v1/criteria

No auth. Returns the static list from `ras/core/criteria.py` (22 items):

```json
[{"id": "correct_notes", "group": "note", "label": "Correct notes"},
 {"id": "chord_correctness", "group": "chord", "label": "Chord correctness"},
 {"id": "onset_timing", "group": "timing", "label": "Note onset timing"},
 {"id": "fluency", "group": "performance", "label": "Fluency"}]
```

(abridged; groups are `note`, `chord`, `timing`, `performance`)

### 8.5 Files

#### POST /v1/files

| Part | Value |
|---|---|
| Query | `kind` (required): `audio` or `reference` |
| Body | `multipart/form-data`, field `file` |
| Allowed extensions | audio: `.m4a .wav .mp3 .flac .aac .ogg .webm .opus`; reference: `.musicxml .xml .mxl .mid .midi` |
| Limit | `max_upload_mb` = 50 (the whole body is read into memory first, then checked) |

```bash
curl -s -X POST "http://127.0.0.1:8000/v1/files?kind=audio" \
  -H "X-API-Key: $RAS_KEY" -F "file=@take.m4a"
```

```json
{"file_id": "file_3c1f0e9a7b2d4c61", "sha256": "9f2c...e1", "size": 482113,
 "filename": "take.m4a", "kind": "audio"}
```

| Status | code | When |
|---|---|---|
| 201 | | stored |
| 413 | `file_too_large` | over 50 MB |
| 415 | `unsupported_file_type` | extension not allowed for `kind` |
| 422 | `empty_file` | zero bytes |
| 422 | (FastAPI default) | missing `kind` or `file`, or bad `kind` value |

#### GET /v1/files/{file_id}/content

Returns the bytes (`FileResponse`, original filename). For `audio` files an audit entry `recording.read` is
written and, on S3, the local cached copy is released after sending.

| Status | code | When |
|---|---|---|
| 404 | `file_not_found` | unknown id or another tenant's file |
| 410 | `file_deleted` | removed by retention or erasure |

### 8.6 Songs and reference versions

#### POST /v1/songs

```json
{"song_id": "twinkle", "title": "Twinkle Twinkle Little Star",
 "reference_file_id": "file_0a1b2c3d4e5f6a7b", "bpm": 100}
```

`bpm` is optional (overrides the score's tempo; see Known Issues KI-1 about the worker). The reference is
parsed immediately.

Response 201 (also the shape of `GET /v1/songs/{id}` and each item of `GET /v1/songs`):

```json
{"song_id": "twinkle", "title": "Twinkle Twinkle Little Star",
 "references": [{"version": 1, "sha256": "4be1d6a0c2f9e7b3", "notes": 42, "measures": 12,
                 "bpm": 100.0, "warnings": []}]}
```

| Status | code | When |
|---|---|---|
| 409 | `song_exists` | song id already used in this tenant |
| 422 | `invalid_song_id` | not a slug (`^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$`) |
| 404 | `file_not_found` | reference file missing, or not `kind=reference` |
| 410 | `file_deleted` | |
| 422 | `reference_unreadable` | partitura/pretty_midi failed (message included) |
| 422 | `reference_empty` | no notes |

#### GET /v1/songs, GET /v1/songs/{song_id}

List ordered by `song_id`. Single song: 404 `song_not_found`.

#### POST /v1/songs/{song_id}/references

Body `{"reference_file_id": "file_...", "bpm": null}`. Adds version `max+1` and returns the song view (201).
Errors as for song creation plus 404 `song_not_found`.

#### POST /v1/songs/{song_id}/teacher-profile

Body `{"assessment_ids": ["asm_...", "asm_..."]}` - finished assessments of 2-3 teacher recordings.
Response 201:

```json
{"id": 1, "song_id": "twinkle", "reference_version": 1, "recordings": 2,
 "assessment_ids": ["asm_aa11bb22cc33dd44", "asm_ee55ff66aa77bb88"], "tempo_bpm": 96.4,
 "created_at": "2026-11-09T10:12:03.123456"}
```

| Status | code | When |
|---|---|---|
| 422 | `no_recordings` | empty list |
| 422 | `wrong_song` | an assessment is of another song |
| 422 | `mixed_reference_versions` | assessed against different versions |
| 409 | `not_finished` | not completed/review_required/reviewed, or no result |
| 404 | `assessment_not_found`, `song_not_found` | |

Writes audit `teacher_profile.create`. From then on the worker uses the newest profile for that song version.

#### GET /v1/songs/{song_id}/teacher-profile?reference_version=

Defaults to the latest reference version. 404 `profile_not_found` if none.

### 8.7 Rubrics

#### POST /v1/rubrics

Body: a rubric document (see `data/rubrics/*.json` and section 10.4). The server validates it, assigns
`version = previous max + 1` (ignoring the body's `version`), and stores it.

```json
{"rubric_id": "talentgum-criteria", "version": 1}
```

Errors: 422 `invalid_rubric` (weights not summing to 1.0, duplicate ids, unknown metric, bad map...).

#### GET /v1/rubrics

```json
[{"rubric_id": "talentgum-criteria", "version": 1,
  "criteria": ["correct_notes", "incorrect_notes", "missed_notes", "..."]}]
```

#### GET /v1/rubrics/{rubric_id}?version=N

Returns the stored body (latest version if `version` is omitted). 404 `rubric_not_found`.

#### POST /v1/rubrics/test

Re-scores up to `limit` (1-2000, default 200) most recent finished assessments that have `scoring_inputs`,
optionally only for `song_id`. **Saves nothing.**

```json
{"rubric": {"rubric_id": "talentgum-criteria", "criteria": ["..."], "score_bands": {}, "options": {}},
 "song_id": "twinkle", "limit": 200}
```

```json
{"rubric_id": "talentgum-criteria", "assessments": 3, "mean_delta": -2.4, "max_abs_delta": 5.1,
 "band_changes": 1,
 "rows": [{"assessment_id": "asm_...", "student_id": "s01", "song_id": "twinkle",
           "current_score": 81.2, "candidate_score": 76.1, "delta": -5.1,
           "current_band": "excellent", "candidate_band": "good"}]}
```

### 8.8 Assessments

#### POST /v1/assessments

| Field | Type | Required | Notes |
|---|---|---|---|
| `song_id` | string | yes | |
| `recording_file_id` | string | yes | must be an `audio` file of this tenant |
| `rubric_id` | string | yes | |
| `rubric_version` | int | no | latest if omitted |
| `reference_version` | int | no | latest if omitted |
| `student_id` | string | no | free-form; needed for erasure by student |
| `external_ref` | string | no | echoed in webhooks |
| `start_s` | float >= 0 | no | where the playing starts in the recording |
| `callback_url` | string | no | must start with `http://` or `https://` |

Header `Idempotency-Key` (optional, up to 128 chars).

```bash
curl -s -X POST http://127.0.0.1:8000/v1/assessments \
  -H "Content-Type: application/json" -H "X-API-Key: $RAS_KEY" -H "Idempotency-Key: sub-17" \
  -d '{"song_id": "twinkle", "recording_file_id": "file_3c1f0e9a7b2d4c61",
       "rubric_id": "talentgum-criteria", "student_id": "s01", "start_s": 2.0}'
```

| Status | Body | When |
|---|---|---|
| 202 | `{"assessment_id": "asm_...", "status": "queued", "created": true}` | new job queued and signalled |
| 200 | `{"assessment_id": "asm_...", "status": "<current>", "created": false}` | same key **and** same body: the original job |
| 409 | `idempotency_key_reused` | same key, different body |
| 422 | `invalid_callback_url` | |
| 404 | `reference_not_found`, `file_not_found`, `rubric_not_found` | |
| 410 | `file_deleted` | |

#### GET /v1/assessments

Query: `status` (any status string), `student_id`, `limit` (default 50, max 200). Newest first.
Returns a list of assessment views (below).

#### GET /v1/assessments/{asm_id}

The assessment view (`services.assessment_view`). Fields always present:

```json
{"assessment_id": "asm_5d0c2b7e9f1a3c48", "status": "review_required", "song_id": "twinkle",
 "reference_version": 1, "rubric": {"id": "talentgum-criteria", "version": 1},
 "student_id": "s01", "external_ref": null, "attempts": 1, "error_code": null, "error_detail": null,
 "needs_review": true, "total_score": 78.4, "confidence": 0.52,
 "created_at": "2026-11-09T10:00:00.000000", "finished_at": "2026-11-09T10:00:41.000000",
 "recording_file_id": "file_3c1f0e9a7b2d4c61"}
```

When a result exists, these keys are added from the stored result: `summary`, `scoring`,
`confidence_detail`, `feedback`, `warnings`, `versions`, `quality`, `transposition`, `start_timestamp`,
`timings_s` (structure in 8.11). `notes` are **not** included here. 404 `assessment_not_found`.

Real example, abridged (produced on 2026-11-09 by `scripts/seed_demo.py`: synthetic Twinkle performance with one
wrong note and one simulated restart, ground-truth transcriber, `talentgum-criteria` rubric, hFT weights present
in `./models`; only 5 of 22 criteria and selected summary keys shown):

```json
{
 "assessment_id": "asm_dbc782cf2f8a49b6", "status": "reviewed", "song_id": "twinkle",
 "reference_version": 1, "rubric": {"id": "talentgum-criteria", "version": 1},
 "attempts": 1, "error_code": null, "needs_review": false, "total_score": 96.7, "confidence": 1.0,
 "summary": {"score_notes": 78, "performed_notes": 85, "correct": 77, "wrong_pitch": 1, "missing": 0,
             "extra": 0, "chords_total": 12, "chords_correct": 11, "mean_bpm": 98.05, "reference_bpm": 100.0,
             "restart_count": 1, "replayed": 7, "reference_fit_pct": 98.7,
             "second_opinion": [{"model": "hft", "claims_retracted": 0, "missing_credited": 0,
                                 "extras_unconfirmed": 0, "note_agreement_pct": 100.0}]},
 "scoring": {"criteria": {
     "correct_notes": {"weight": 0.1, "metric": "note_accuracy_pct", "value": 98.718, "score": 100.0,
                       "status": "assessed"},
     "note_duration": {"weight": 0.03, "metric": "duration_within_pct", "value": 100.0, "score": 100.0,
                       "status": "assessed"},
     "dynamics": {"weight": 0.05, "metric": "dynamics_match_pct", "value": null, "score": null,
                  "status": "not_assessed", "reason": "no_dynamics_marks_in_score"},
     "sustain_pedal": {"weight": 0.04, "metric": "pedal_match_pct", "value": null, "score": null,
                       "status": "not_assessed", "reason": "transcriber_does_not_detect_pedal"},
     "fluency": {"weight": 0.07, "metric": "fluency_index", "value": 80.0, "score": 80.0,
                 "status": "assessed"}},
   "total_score": 96.7, "assessed_weight": 0.86, "band": "excellent"},
 "confidence_detail": {"value": 1.0, "needs_review": false, "reasons": []},
 "feedback": ["Great job! You played 77 of 78 notes correctly.",
              "In bar 8, beat 1, G2 was played as a different note (A2). Try that spot again slowly.",
              "You started again around bar 1. That's fine; next time try to keep going even if
               a note slips."],
 "warnings": ["1_restart(s)_detected", "not_assessed: dynamics, articulation, sustain_pedal"],
 "versions": {"ras": "0.1.0", "analysis": "analysis-3", "commit": "cccd068", "rubric": "talentgum-criteria@1",
              "transcriber": "ground-truth", "reference_sha256": "b04f0aa08e0fb6b8",
              "models": {"hft": "hft-maestro-v3-016_003"}, "reference_version": 1},
 "quality": {"duration_s": 35.47, "rms_dbfs": -21.67, "clipping_ratio": 0.0, "silence_ratio": 0.106,
             "snr_est_db": 45.7, "ok": true, "reject_reason": null, "warnings": [], "quality_score": 1.0},
 "transposition": {"detected_semitones": 0, "evidence": 0.0, "applied": 0, "allowed": true},
 "start_timestamp": {"given_s": null, "first_onset_s": 0.98, "suspect": false},
 "timings_s": {"decode_and_quality": 0.247, "transcribe": 0.0, "align_and_analyse": 0.14,
               "models_and_expression": 123.476, "score_and_feedback": 0.028, "total": 123.901}
}
```

Note `models_and_expression`: 123 s for a 35 s clip, because the rubric asks for the hFT second opinion
on CPU.

#### GET /v1/assessments/{asm_id}/notes

```json
{"assessment_id": "asm_...", "notes": [
  {"status": "correct", "ref_index": 0, "perf_index": 0, "measure": 1, "beat_in_measure": 1.0,
   "ref_pitch": 60, "perf_pitch": 60, "perf_onset_s": 1.02, "onset_dev_ms": 12.5,
   "duration_ratio": 0.93, "expected_onset_s": null, "audio_evidence_db": null},
  {"status": "missing", "ref_index": 5, "perf_index": null, "measure": 2, "beat_in_measure": 2.0,
   "ref_pitch": 67, "perf_pitch": null, "perf_onset_s": null, "onset_dev_ms": null,
   "duration_ratio": null, "expected_onset_s": 4.31, "audio_evidence_db": null},
  {"status": "extra", "ref_index": null, "perf_index": 9, "measure": null, "beat_in_measure": null,
   "ref_pitch": null, "perf_pitch": 71, "perf_onset_s": 5.88, "onset_dev_ms": null,
   "duration_ratio": null, "expected_onset_s": null, "audio_evidence_db": null}]}
```

Note statuses: `correct`, `wrong_pitch`, `wrong_octave`, `missing`, `uncertain`, `extra`,
`unconfirmed_extra`, `replayed`. 409 `not_ready` if the assessment has no result yet.

#### POST /v1/assessments/{asm_id}/review

| Field | Type | Notes |
|---|---|---|
| `reviewer` | string (required) | |
| `corrections` | list | `{"kind":"note","ref_index":N,"status":S}` with S one of `correct`, `wrong_pitch`, `wrong_octave`, `missing`, `uncertain` (ref_index must exist in the notes) or `{"kind":"extra","perf_index":N,"valid":false}` (perf_index must be an `extra` note) |
| `teacher_scores` | dict str -> float | per-criterion grades |
| `overall_score` | float 0-100 or null | |
| `comment` | string or null | |

```json
{"review_id": 1, "assessment_id": "asm_5d0c2b7e9f1a3c48", "status": "reviewed"}
```

| Status | code | When |
|---|---|---|
| 409 | `not_reviewable` | assessment is queued/processing/rejected/failed |
| 422 | `invalid_correction` | unknown kind, bad status, index not in the result |

Side effects: assessment `status = reviewed`, `needs_review = false`, audit `review.create`.
A correction `{"kind":"extra","valid":true}` (or without `valid`) keeps the extra note as an error; only
`valid: false` removes it in evaluation (`ras/service/evaluation.py`).

#### GET /v1/assessments/{asm_id}/reviews

List in creation order: `review_id, reviewer, corrections, teacher_scores, overall_score, comment, created_at`.

#### GET /v1/review-queue?limit=

Assessment views with `status = review_required`, **oldest first**, `limit` default 50, max 200.

### 8.9 Privacy

#### DELETE /v1/students/{student_id}

```json
{"student_id": "s01", "assessments_deleted": 3, "reviews_deleted": 1, "recordings_deleted": 3}
```

404 `student_not_found` if the tenant has no assessment for that id. Writes audit `student.delete`.

#### GET /v1/audit?limit=

Default 100, max 1000, newest first:

```json
[{"at": "2026-11-09T10:05:00.000000", "actor": "ras_AbCdEfGh", "action": "recording.read",
  "resource": "file_3c1f0e9a7b2d4c61", "detail": {}}]
```

### 8.10 Webhooks (outbound)

Sent by the worker when a job ends as `completed`, `review_required`, `rejected` or `failed`, only if the
assessment has a `callback_url`. Not sent for retries or for `reviewed`.

```text
POST <callback_url>
Content-Type: application/json
RAS-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(secret, "<t>." + body)>

{"event": "assessment.completed", "assessment_id": "asm_...", "status": "completed", "external_ref": "sub-17"}
```

- Secret: `RAS_WEBHOOK_SECRET` (Secrets Manager on AWS). Receivers verify like `worker.verify_webhook()`
  (reject if `|now - t| > 300 s`, constant-time compare).
- Delivery: up to 3 attempts, 10 s timeout each, 0.2 s / 0.4 s / 0.6 s pauses; any status < 300 is success.
  Failures are logged, not stored or re-queued.
- Address rule (`callback_allowed`): outside local development the URL must be `https`, and every DNS
  answer must be a global unicast address (no private, loopback, link-local, multicast). Checked at send time.

Verifying in Python:

```python
import hmac, hashlib, time
def verify(secret: str, body: bytes, header: str, tolerance_s: int = 300) -> bool:
    parts = dict(p.split("=", 1) for p in header.split(","))
    ts = int(parts["t"])
    if abs(time.time() - ts) > tolerance_s:
        return False
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"t={ts},v1={mac}", header)
```

### 8.11 Result object (`AssessmentResult`, stored in `assessments.result`)

| Key | Content |
|---|---|
| `assessment_id` | pipeline-internal id (`asm_<12 hex>`); **differs** from the service id |
| `status` | `completed`, `rejected`, `failed` |
| `error_code`, `error_detail` | e.g. `decode_failed`, `recording_quality_low` + reason, `alignment_failed` |
| `versions` | `ras`, `analysis`, `commit`, `rubric`, `transcriber`, `reference_sha256`, `models`, `reference_version` |
| `quality` | `duration_s, peak, rms_dbfs, clipping_ratio, silence_ratio, snr_est_db, ok, reject_reason, warnings, quality_score` |
| `start_timestamp` | `given_s, first_onset_s, suspect` |
| `transposition` | `detected_semitones, evidence, applied, allowed` |
| `summary` | counts (`score_notes, performed_notes, correct, wrong_pitch, wrong_octave, missing, uncertain, extra, unconfirmed_extra, replayed`), chords, `mean_bpm, reference_bpm, tempo_cv_pct, pause_count, restart_count, pedal_*`, `onset_dev_median_abs_ms, velocity_std, velocity_flat`, `second_opinion`, `reference_fit_pct`, `melody` |
| `scoring` | `criteria{id: {weight, metric, value, score, status, reason?}}, total_score, assessed_weight, band` (+ `withheld` when the song check fails) |
| `scoring_inputs` | everything the rubric engine reads, for re-scoring |
| `confidence` | `value` (0-1), `needs_review`, `reasons[]` |
| `warnings` | machine-readable strings |
| `notes` | per-note results (8.8) |
| `feedback` | list of sentences |
| `timings_s` | seconds per stage + `total` |

Rejection reasons (`error_detail` when `error_code = recording_quality_low`): `too_short` (< 1 s),
`too_long` (> 300 s), `too_quiet` (< -65 dBFS), `clipping` (> 5 % samples), `mostly_silence` (> 97 % frames).
