# RAS Universal Assessment Parameter & Model Mapping

Repository `Talentgum`, commit cccd068 (branch local/main-with-replayed-fix), inspected 2026-11-09.
Rubric: `data/rubrics/talentgum_criteria_v1.json`. Companion files: `RAS_UNIVERSAL_PARAMETER_MAPPING.xlsx` (searchable master,
all columns) and `RAS_UNIVERSAL_PARAMETER_MAPPING.html` (interactive, diagrams). This file is the short form.

## Key facts

- **AI models only listen.** Transkun V2 (always), hFT-Transformer (second opinion) and the Piano Dynamics Estimation model (only when velocities are flat) turn audio into note, pedal and loudness events. Kong and Basic Pitch do not run with the TalentGum rubric.
- **Everything scored is deterministic.** All 22 rubric criteria, the total, band, confidence and feedback are computed by rules in `ras/core/` from those events and the score. 0 % of the rubric weight is a direct AI prediction.
- **Status:** 46 parameters traced: 28 fully implemented, 11 partially, 7 not implemented.
- **Validation:** every accuracy number in the repository is from synthetic audio; nothing is validated on real TalentGum recordings.
- **Weights and thresholds** in the rubric are first guesses until `ras calibrate` runs on teacher grades.

## Pipeline

| # | Stage | Method | Evidence |
|---|---|---|---|
| 1 | Decode + quality gate | Deterministic | `ras/core/audio/decode.py::decode_audio, assess_quality` |
| 2 | Crop + level | Deterministic | `ras/pipeline.py::assess`; `ras/core/audio/decode.py::crop_from_start, normalise_level` |
| 3 | Transcription | AI prediction | `ras/core/transcribe/transkun_adapter.py::TranskunTranscriber.transcribe` |
| 4 | Score parsing | Deterministic | `ras/core/score/reference.py::load_reference, load_musicxml, load_midi` |
| 5 | Melody isolation / transposition | Deterministic | `ras/core/melody.py::isolate_melody`; `ras/core/align/matcher.py::estimate_transposition` |
| 6 | Alignment + note statuses | Deterministic | `ras/core/align/matcher.py::match_groups`; `ras/core/errors/analyze.py::analyze, _timing, _assign, _find_restarts` |
| 7 | Second opinion | Hybrid | `ras/pipeline.py::_run_models`; `ras/core/second_opinion.py::apply` |
| 8 | Loudness model (conditional) | AI prediction | `ras/core/dynamics_model.py::DynamicsEstimator.levels_at` |
| 9 | Expression measures | Deterministic | `ras/core/expression.py::measure` |
| 10 | Teacher comparison (conditional) | Deterministic | `ras/core/profile.py::compare` |
| 11 | Rubric scoring | Deterministic | `ras/core/rubric/engine.py::score_analysis, METRICS, MapSpec.apply` |
| 12 | Confidence + routing | Heuristic | `ras/core/confidence.py::estimate_confidence`; `ras/core/melody.py::reference_fit` |
| 13 | Feedback | Deterministic | `ras/core/feedback.py::make_feedback` |
| 14 | Teacher review | Human | `ras/service/services.py::record_review`; frontend teacher pages |

## Parameters

Status: **F** fully, **P** partially, **N** not implemented. Weight = TalentGum rubric weight before redistribution.

### Input & transcription

| ID | Parameter | Criterion | Wt | St | Method | Calculation | Score map | Evidence |
|---|---|---|---|---|---|---|---|---|
| P01 | Recording quality | - | - | F | Deterministic | clip = share of abs(x) >= 0.999; silence = share of 50 ms frames < -50 dB; score = 1 - min(0.4, 20*clip) - 0.2 (SNR < 12 dB) - 0.2 (silence > 0.8) | Not scored. Rejects the recording (status rejected/recording_quality_low) or feeds confidence. | `ras/core/audio/decode.py::assess_quality, QualityLimits`; `ras/pipeline.py::assess (step 1)` |
| P02 | Pitch (note detection) | - | - | F | AI prediction | Note events (pitch, onset_s, offset_s, velocity) from TransKun.transcribe; events with pitch <= 0 are controls. | Not scored directly; input to every note criterion. | `ras/core/transcribe/transkun_adapter.py::TranskunTranscriber.transcribe`; `ras/core/transcribe/base.py::clean_notes` |
| P03 | Note onset and offset (timing events) | - | - | F | AI prediction | onset_s, offset_s in seconds, shifted by the crop offset (ras/pipeline.py::assess). | Not scored directly; input to timing, duration, articulation and pedal criteria. | `ras/core/transcribe/transkun_adapter.py::TranskunTranscriber.transcribe` |
| P04 | Velocity (key force / loudness per note) | - | - | P | AI prediction | velocity_std, velocity_range over matched notes; flat if std < 2. | No velocity criterion in the TalentGum rubric. Used as the loudness source for dynamics, dynamic consistency and accents. Metric dynamic_variation_vel_std exists but is unused. | `ras/core/errors/analyze.py::analyze (velocity_std, velocity_flat, AnalysisConfig.flat_velocity_std)`; `ras/core/expression.py::_loudness` |
| P05 | Transposition | - | - | F | Deterministic | shift, evidence; perf pitch -= applied shift | Not scored. Warning performance_transposed_+N; review if transposed and not allowed. | `ras/core/align/matcher.py::estimate_transposition`; `ras/core/melody.py::_best_shift`; `ras/pipeline.py::assess (step 4)` |
| P06 | Score alignment | - | - | F | Deterministic | Cost: same pitch dt/window; wrong pitch (<= 7 semitones) or octave (12/24) 1.2 + dt/window + 0.02*min(interval,12); unmatched 1.2. Window = max(0.30 s, 0.6 beat). | Not scored; produces the per-note statuses every note criterion counts. | `ras/core/align/matcher.py::match_groups, match_notes (method group-dp`; parangonar alternative); `ras/core/errors/analyze.py::analyze, _timing, _assign` |
| P07 | Melody isolation (harmonics / accompaniment) | - | - | P | Deterministic | harmonics_removed, accompaniment_groups | Not scored. Accompaniment heard -> needs_review. | `ras/core/melody.py::isolate_melody, is_single_line, _is_harmonic`; rubric option isolate_melody (TalentGum: true) |

Limitations:

- **P01** SNR proxy is crude (dynamic range, not true noise). Thresholds not calibrated on phone recordings.
- **P02** Trained on acoustic grand piano; keyboard speaker harmonics are reported as extra notes (handled only for one-line songs, P07). Re-struck repeated notes can be dropped (false missing; phase1_synthetic.md).
- **P03** Offset = when the sound is judged to end; on cheap keyboards with short decay this cuts notes short (affects P22, P26).
- **P04** Absolute velocity depends on microphone distance and on the automatic gain (normalise_level boosts quiet audio up to +30 dB). Synthetic onset+velocity F1 only 0.400.
- **P05** Single global shift only.
- **P06** Monotone: skipped or reordered bars appear as missing + extra (restarts are handled separately, P30).
- **P07** Songs with chords get no harmonic protection, so keyboard harmonics may count as extra notes.

### Notes

| ID | Parameter | Criterion | Wt | St | Method | Calculation | Score map | Evidence |
|---|---|---|---|---|---|---|---|---|
| P08 | Correct notes (note accuracy) | `correct_notes` | 10% | F | Deterministic | note_accuracy_pct = 100 * n_correct / n_scored, n_scored = n_ref - n_uncertain | linear 40 -> 0, 98 -> 100 | `ras/core/rubric/engine.py::METRICS['note_accuracy_pct']`; `ras/core/errors/analyze.py::analyze` |
| P09 | Incorrect notes | `incorrect_notes` | 6% | F | Deterministic | 100 * (n_wrong_pitch + n_wrong_octave) / n_scored | linear 25 -> 0, 0 -> 100 | `ras/core/rubric/engine.py::METRICS['wrong_note_rate_pct']` |
| P10 | Missed notes | `missed_notes` | 6% | F | Deterministic | 100 * n_missing / n_scored | linear 30 -> 0, 0 -> 100 | `ras/core/rubric/engine.py::METRICS['missing_note_rate_pct']`; `ras/core/second_opinion.py::apply` |
| P11 | Extra notes | `extra_notes` | 5% | F | Deterministic | 100 * n_extra / n_scored (denominator is score notes, not performed notes) | linear 30 -> 0, 0 -> 100 | `ras/core/rubric/engine.py::METRICS['extra_note_rate_pct']`; `ras/core/errors/analyze.py::_find_restarts` |
| P12 | Wrong octave | `wrong_octave` | 3% | F | Deterministic | 100 * n_wrong_octave / n_scored | linear 10 -> 0, 0 -> 100 | `ras/core/rubric/engine.py::METRICS['wrong_octave_rate_pct']` |
| P13 | Note order | `note_order` | 5% | F | Deterministic | 100 * (1 - (inversions + swaps) / adjacent pairs) | linear 80 -> 0, 100 -> 100 | `ras/core/expression.py::_order`; `ras/core/rubric/engine.py::_order_pct` |

Limitations:

- **P08** Accuracy on real student audio not yet measured.
- **P09** Wrong-octave notes are also penalised in P12 (counted twice). Jumps > 7 semitones become missing + extra.
- **P10** False 'missing' (dropped re-struck notes) was the main synthetic error; hFT reduces it. Policy uncertain vs credit awaits teacher reviews.
- **P11** Keyboard harmonics in chord songs inflate it (P07 only covers one-line songs).
- **P12** Also counted in P09. Synthetic recall 0.75.
- **P13** Only adjacent swaps; larger reorderings appear as missing + extra.

### Chords

| ID | Parameter | Criterion | Wt | St | Method | Calculation | Score map | Evidence |
|---|---|---|---|---|---|---|---|---|
| P14 | Chord correctness | `chord_correctness` | 4% | F | Deterministic | 100 * chords_correct / chords_total | linear 30 -> 0, 100 -> 100 | `ras/core/errors/analyze.py::analyze (chords_total, chords_correct)`; `ras/core/rubric/engine.py::METRICS['chord_accuracy_pct']` |
| P15 | Missing chord notes | `missing_chord_notes` | 2% | F | Deterministic | 100 * sum(missing tones) / sum(chord tones) | linear 40 -> 0, 0 -> 100 | `ras/core/expression.py::_chords`; `ras/core/rubric/engine.py::_chord_pct` |
| P15b | Extra chord notes | `extra_chord_notes` | 2% | F | Deterministic | 100 * sum(extra per chord) / number of chords (a rate per chord, can exceed 100) | linear 50 -> 0, 0 -> 100 | `ras/core/expression.py::_chords`; `ras/core/rubric/engine.py::_per_chord` |
| P15c | Chord voicing | `chord_voicing` | 2% | F | Deterministic | 100 * chords without voicing error / chords | linear 50 -> 0, 100 -> 100 | `ras/core/expression.py::_chords`; `ras/core/rubric/engine.py::_per_chord` |

Limitations:

- **P14** Extra tones do not make a chord incorrect in this metric (they do in expression.py's per-chord 'correct' flag, which is unused by the rubric).
- **P15b** Keyboard harmonics land here for chord songs.
- **P15c** Spacing of inner voices is not judged.

### Robustness & routing

| ID | Parameter | Criterion | Wt | St | Method | Calculation | Score map | Evidence |
|---|---|---|---|---|---|---|---|---|
| P16 | Second opinion (uncertain notes) | - (changes P08-P12) | - | F | Hybrid | claims_retracted, missing_credited, extras_unconfirmed, note_agreement_pct | Not scored. Uncertain notes leave the denominator; agreement < 70 % -> confidence x 0.85. | `ras/core/second_opinion.py::apply`; `ras/pipeline.py::_run_models` |
| P17 | Spectral check of missing notes | - | - | P | Deterministic | Missing -> uncertain when evidence >= threshold | Not scored. | `ras/core/verify.py::OnsetEvidence, mark_uncertain_missing`; `ras/pipeline.py::assess` |
| P34 | Confidence and needs-review | - | - | F | Heuristic | needs_review = conf < 0.6 or (missing+wrong)/n_ref > 0.40 or transposed-not-allowed or accompaniment heard or wrong song | Not scored; routes to review_required. | `ras/core/confidence.py::estimate_confidence`; `ras/pipeline.py::assess (step 5)` |
| P35 | Reference fit (wrong song) | - | - | F | Deterministic | found / (last - first + 1); 0 if < 4 found | Not scored; withholds total and band. | `ras/core/melody.py::reference_fit`; `ras/pipeline.py::assess` |

Limitations:

- **P16** Never adds errors. Both models trained on concert piano; agreement on student keyboards unmeasured.
- **P17** Low pitches not judged. Off by default.
- **P34** Marked HEURISTIC, not calibrated, in the code. Synthetic review flag missed false-missing cases (phase1_synthetic.md).
- **P35** A partial attempt from the middle is judged only on the stretch played.

### Timing

| ID | Parameter | Criterion | Wt | St | Method | Calculation | Score map | Evidence |
|---|---|---|---|---|---|---|---|---|
| P18 | Onset timing | `onset_timing` | 6% | F | Deterministic | 100 * mean(abs(onset_dev_ms) <= 120) | linear 30 -> 0, 95 -> 100 | `ras/core/errors/analyze.py::_timing, _local_fit, analyze (onset_dev_ms)`; `ras/core/rubric/engine.py::METRICS['onset_within_ms_pct']` |
| P19 | Timing deviation | `timing_deviation` | 3% | F | Deterministic | median(abs(onset_dev_ms)) | linear 200 -> 0, 30 -> 100 | `ras/core/rubric/engine.py::METRICS['median_abs_onset_dev_ms']` |
| P20 | Rhythm accuracy | `rhythm_accuracy` | 6% | F | Deterministic | 100 * ioi_within / ioi_checked | linear 40 -> 0, 95 -> 100 | `ras/core/expression.py::_rhythm_and_fluency, _rolling_median`; `ras/core/rubric/engine.py::METRICS['rhythm_ioi_within_pct']` |
| P21 | Tempo | `tempo` | 4% | P | Deterministic | abs(mean_bpm / target - 1) x 100 | piecewise 0-10 % -> 100, 25 % -> 60, 50 % -> 0 | `ras/core/errors/analyze.py::_timing (mean_bpm)`; `ras/core/rubric/engine.py::_tempo_dev`; `ras/core/score/reference.py::load_musicxml (DEFAULT_BPM 100)` |
| P22 | Tempo consistency | `tempo_consistency` | 4% | F | Deterministic | tempo_cv x 100 | linear 25 -> 0, 3 -> 100 | `ras/core/errors/analyze.py::_timing (tempo_cv)`; `ras/core/rubric/engine.py::METRICS['tempo_consistency_cv_pct']` |
| P23 | Unintended pauses | `unintended_pauses` | 4% | F | Deterministic | count of pauses | step 0 -> 100, 1 -> 70, 2 -> 40, 4 -> 0 | `ras/core/errors/analyze.py::_segments, _timing, analyze`; `ras/core/rubric/engine.py::METRICS['pause_count']` |
| P24 | Note duration | `note_duration` | 3% | P | Deterministic | vs teacher: 100 x within / checked; fallback: 100 x mean(abs(log r) <= log 1.5) | teacher: linear 40 -> 0, 95 -> 100; fallback: linear 30 -> 0, 90 -> 100 | `ras/core/profile.py::compare (duration_within_pct)`; `ras/core/rubric/engine.py::METRICS['duration_vs_teacher_pct', 'duration_within_pct']`; `ras/core/errors/analyze.py::analyze (dur_ratio)` |

Limitations:

- **P18** Deviation is relative to the student's local tempo, so a consistent drift is not penalised here.
- **P19** Overlaps with P18 (same input).
- **P20** Tolerance +-25 % is a first guess.
- **P21** KI-1: a song's bpm override is ignored by the worker (ras/service/worker.py::_process calls load_reference without bpm), so scores with no tempo use 100 bpm. With tempo changes, the target is only the first tempo (ref.bpm). TalentGum rubric sets no target_bpm.
- **P22** Intentional rubato and written tempo changes are penalised like instability.
- **P23** Written fermatas/long rests beyond the typical tempo can count as pauses.
- **P24** Keyboards with short decay cut notes short; the fallback cannot separate that from the student. Needs teacher recordings on the same keyboard type.

### Performance

| ID | Parameter | Criterion | Wt | St | Method | Calculation | Score map | Evidence |
|---|---|---|---|---|---|---|---|---|
| P25 | Dynamics (following dynamic markings) | `dynamics` | 5% | P | Hybrid | 100 x ok / comparisons; fallback dynamics_corr | linear 0 -> 0, 100 -> 100; fallback linear corr 0 -> 0, 0.8 -> 100 | `ras/core/expression.py::_dynamics, _loudness`; `ras/core/rubric/engine.py::_dyn_match, _loud`; `ras/core/profile.py::compare (dynamics_corr)`; `ras/core/score/reference.py::_performance_marks` |
| P26 | Dynamic consistency | `dynamic_consistency` | 4% | P | Hybrid | mean(std per section) | velocity: linear 25 -> 0, 6 -> 100; model: linear 0.8 -> 0, 0.15 -> 100 | `ras/core/expression.py::_dynamics (consistency_std)`; `ras/core/rubric/engine.py::METRICS['dynamic_consistency_std']` |
| P27 | Articulation | `articulation` | 5% | P | Hybrid | 100 x ok / checked over kinds | linear 30 -> 0, 95 -> 100; fallback linear 40 -> 0, 95 -> 100 | `ras/core/expression.py::_articulation`; `ras/core/rubric/engine.py::_artic`; `ras/core/profile.py::compare (articulation_within_pct)` |
| P28 | Sustain pedal | `sustain_pedal` | 4% | P | Hybrid | 100 x agreement | linear 50 -> 0, 95 -> 100 | `ras/core/expression.py::_pedal`; `ras/pipeline.py::_run_models, _add_pedal, _intersect`; ras/core/transcribe/transkun_adapter.py (CC64 events) |
| P29 | Loudness from audio (dynamics model) | - (source for P25-P27) | - | P | AI prediction | model level per performed note | Not scored directly. | `ras/core/dynamics_model.py::DynamicsEstimator.frame_levels, levels_at`; `ras/core/rubric/engine.py::models_needed` |
| P30 | Restarts | - (input to fluency) | - | F | Deterministic | restarts list; notes relabelled replayed | Used in fluency (-20 each). Metric restart_count exists but is unused. | `ras/core/errors/analyze.py::_find_restarts, _local_align_matches` |
| P31 | Hesitations | - (input to fluency) | - | F | Heuristic | hesitations list | Used in fluency (-5 each). Metric hesitation_count exists but is unused. | `ras/core/expression.py::_rhythm_and_fluency` |
| P32 | Fluency | `fluency` | 7% | F | Heuristic | max(0, 100 - 15 x pauses - 20 x restarts - 5 x hesitations) | linear 0 -> 0, 100 -> 100 | `ras/core/rubric/engine.py::_fluency` |

Limitations:

- **P25** Model is used for direction only (validation F1 0.53, trained on concert piano). Absolute levels are not judged.
- **P26** Melody-over-accompaniment balance is read as inconsistency. Model unvalidated on keyboards.
- **P27** Depends on offset accuracy (short keyboard decay). Marcato and other marks not mapped.
- **P28** Binary down/up only (half-pedal, pedal timing relative to harmony changes not judged). Kong reported 14 pedal events on a no-pedal synthetic recording. Many student keyboards have no pedal.
- **P29** Validation F1 0.53 on Chopin mazurkas; never validated on keyboards. Beat/downbeat/change-point heads are computed but discarded.
- **P30** Short restarts (< 4 notes) are extra notes.
- **P31** Thresholds uncalibrated.
- **P32** Penalty weights are first guesses (docs/CRITERIA.md).

### Output

| ID | Parameter | Criterion | Wt | St | Method | Calculation | Score map | Evidence |
|---|---|---|---|---|---|---|---|---|
| P33 | Total score and band | (all) | - | F | Deterministic | Weights sum to 1.0 (validated); renormalised over assessed | Bands keep_practising 0-55, good 55-80, excellent 80-100 | `ras/core/rubric/engine.py::score_analysis, MapSpec.apply, Rubric._check` |
| P36 | Student feedback | - | - | F | Deterministic | - | - | `ras/core/feedback.py::make_feedback, _expression_issues`; `ras/pipeline.py::NOT_THIS_SONG_FEEDBACK` |

Limitations:

- **P33** Weights and thresholds are placeholders until ras calibrate is run on teacher grades.
- **P36** Wording is a placeholder to be agreed with teachers. No tips for tempo, pedal or chords specifically.

### Expression (not implemented)

| ID | Parameter | Criterion | Wt | St | Method | Calculation | Score map | Evidence |
|---|---|---|---|---|---|---|---|---|
| P37 | Musical expression / phrasing / musicality | - | - | N | None | - | - | Absent. docs/CRITERIA.md: no open, commercially usable musicality scorer for beginners. |
| P38 | Expressive timing / rubato | - | - | N | None | - | - | Absent. Metric tempo_vs_teacher_pct exists in ras/core/rubric/engine.py::METRICS but compares mean tempo only and is not in the rubric. |
| P39 | Voice / hand balance | - | - | N | None | - | - | Absent. Score voices are parsed (reference.py REF_DTYPE voice) but used only for slur gaps. |
| P40 | Tone quality / touch / timbre | - | - | N | None | - | - | Absent. |
| P41 | Soft (una corda) and sostenuto pedals | - | - | N | None | - | - | Absent. transkun_adapter.py keeps only control 64 (sustain). |
| P42 | Ornaments (trills, turns, grace notes) | - | - | P | Deterministic | - | - | `ras/core/score/reference.py::_finish (optional notes)`; `ras/core/errors/analyze.py::analyze (optional_hit)` |
| P43 | Assigned bars only (partial attempts) | - | - | N | None | - | - | Absent. Listed as next step 2 in docs/HANDOFF.md. |
| P44 | Fingering, posture, hand position | - | - | N | None | - | - | Absent. |

Limitations:

- **P37** Only indirectly reflected by dynamics, articulation and teacher-profile comparisons.
- **P38** Rubato is scored as instability.
- **P39** Imbalance lowers dynamic consistency (P26) instead.
- **P40** Largely meaningless on digital keyboards (fixed samples).
- **P42** Ornaments are never assessed, only tolerated.
- **P43** Partial attempts get missing notes for unplayed bars.
- **P44** Not observable from audio.

## Model mapping

| Model | Runs with TalentGum rubric? | Predicts | Consumed by | Cannot evaluate | Adapter |
|---|---|---|---|---|---|
| Transkun V2 | Yes, every assessment (RAS_TRANSCRIBER default transkun) | Note events: pitch, onset, offset, velocity; sustain pedal (CC64) events | P02-P04 directly; every note, chord, timing criterion via alignment; P25-P27 (velocity); P28 (pedal, pedal_source primary) | Dynamics markings, articulation, musicality; soft/sostenuto pedals (dropped by the adapter); separating keyboard speaker harmonics from notes | `ras/core/transcribe/transkun_adapter.py::TranskunTranscriber` |
| hFT-Transformer | Yes when weights are downloaded | Note events: pitch, onset, offset, velocity class (no pedal) | P16 -> withdraws missing/wrong/extra claims in P08-P12; agreement % -> confidence P34 | Pedal; it never adds errors or scores anything itself | `ras/core/transcribe/hft_adapter.py::HftTranscriber, decode_notes` |
| Kong et al. (ByteDance high-resolution) | No with the TalentGum rubric (pedal_source primary; not in second_opinion) | Note events with velocity; sustain pedal on/off events | P28 when pedal_source = kong or agree; P16 if listed in second_opinion | Dynamics markings, articulation; soft/sostenuto pedal | `ras/core/transcribe/kong_adapter.py::KongTranscriber` |
| Piano Dynamics Estimation (PDE) | Conditionally (models_needed: source auto/model and velocity_flat) | Per-20 ms dynamics class: blank, pp, p, mf, f, ff (also beat, downbeat, change-point heads, unused) | P29 -> P25 dynamics, P26 dynamic consistency, P27 accents | Notes, timing, pedal; absolute dynamic level reliably (F1 0.53) | `ras/core/dynamics_model.py::DynamicsEstimator` |
| Basic Pitch (Spotify) | No by default; only if RAS_TRANSCRIBER=basic-pitch or ras benchmark | Note events (pitch, onset, offset, amplitude-derived velocity); no pedal | Benchmark only (docs/benchmarks/phase1_synthetic.md) | Pedal (supports_pedal false). Velocity is declared unsupported (supports_velocity false), but the adapter still passes amplitude-derived velocities and no analysis code reads supports_velocity (only ras/core/transcribe/cache.py stores it), so they would be used as a loudness source if Basic Pitch were the transcriber | `ras/core/transcribe/basicpitch_adapter.py::BasicPitchTranscriber` |

## Technical specifications

`V` = verified here (repository code or by loading the checkpoint). `U` = upstream claim, not verified.

| Model | Parameters | Input features | Training data | Checkpoint | Licence |
|---|---|---|---|---|---|
| Transkun V2 | 13,613,711 (V) | Mono audio resampled to 44.1 kHz; 229 mel bins, 30-8000 Hz, window 4096, hop 1024; 16 s segments, 8 s hop | MAESTRO (upstream paper, Yan & Duan, ISMIR 2024) (U) | 2.0.pt bundled in pip package transkun 2.0.1; 56.4 MB; key state_dict; RAS version string transkun-2.0.pt-<sha256[:8]>; override with RAS_TRANSKUN_WEIGHT (fine-tuned) | MIT |
| hFT-Transformer | 5,516,574 (V) | 16 kHz; log-mel 256 bins, n_fft 2048, hop 256 (16 ms); 128-frame windows with 32-frame margins | MAESTRO v3; 20 epochs, batch 8, lr 1e-4, seed 1234 (V) | checkpoint.zip (GitHub release ismir2023, sha256 bb3c8875...) -> checkpoint/MAESTRO-V3/model_016_003.pkl -> converted to hft_maestro_v3.pt (22.1 MB, state dict + params) via allow-list unpickler | MIT |
| Kong et al. (Note_pedal) | 42,946,305 total (34,080,055 trainable; 8,866,250 frozen STFT/log-mel extractor weights) (V) | 16 kHz; log-mel 229 bins, window 2048, hop 160 (100 fps), fmin 30 Hz; 10 s segments, half overlap | MAESTRO (note F1 0.9677, pedal F1 0.9186 in the checkpoint name) (V) | CRNN_note_F1=0.9677_pedal_F1=0.9186.pth from Zenodo record 4034264 (sha256 c3fa9730...), saved as note_pedal_crnn.pth, 172 MB, loaded weights_only | MIT (code); weights on Zenodo |
| Piano Dynamics Estimation | 445,053 (V) | 22.05 kHz; FFT 1024; 50 frames/s; 60 s segments (RAS pads the last one) | Chopin mazurkas, fold 0, epoch 96, validation F1 0.53 (V) | epoch_96_valf1_0.53453.pth at commit 3beac7a2 (sha256 2094a568...), 5.7 MB raw -> dynamics_multitask.pt 1.9 MB | MIT (encoder adapted from GuzhengTech99, no upstream licence file; see docs/compliance/DECISIONS.md) |
| Basic Pitch | Not counted (U) | 22.05 kHz audio file (adapter writes a temporary WAV) | Not stated in repo (U) | Bundled in pip package basic-pitch 0.4.0 (saved_models/icassp_2022) | Apache-2.0 |

Architectures:

- **Transkun V2** (V): Transformer over frequency and time with interval (semi-CRF) scoring; module transkun.ModelTransformer.TransKun. 6 layers, 8 heads, base size 64, Fourier size 64, attention on F and T, inner-product scorer, velocity predictor (hidden 512), refined onset/offset predictor (hidden 512).
- **hFT-Transformer** (V): Hierarchical frequency-time Transformer (Model_SPEC2MIDI): CNN front end (4 channels, kernel 5) + encoder (3 layers, 4 heads) + decoder (3 layers, 4 heads), hidden 256, feed-forward 512; two output stages, RAS uses the 2nd (time-attention) stage.
- **Kong et al. (Note_pedal)** (V): CRNN: Regress_onset_offset_frame_velocity_CRNN (4 acoustic CRNN branches: frame, onset, offset, velocity + GRUs) and Regress_pedal_CRNN; regression of onset/offset times.
- **Piano Dynamics Estimation** (V): MultiTaskCNN: psychoacoustic (sone, Bark-band) feature extractor, BatchNorm, multi-scale CNN encoder with attention (SYMultiScaleAttnFlex, temporal scales [5,5], latent 8), MMoE with 8 experts, 4 task heads (dynamics 6 classes, beat, downbeat, change point).
- **Basic Pitch** (U): Lightweight CNN (NMP) for note and multipitch estimation

## Unsupported or configured-but-not-measurable

| Parameter / metric | Category | Why | Effect |
|---|---|---|---|
| dynamics (criterion) | In rubric, often not measurable | Needs dynamics marks in a MusicXML score or a teacher profile; MIDI references never carry marks | not_assessed: no_dynamics_marks_in_score; weight 0.05 redistributed |
| articulation (criterion) | In rubric, often not measurable | Needs articulation marks in MusicXML or a teacher profile | not_assessed: no_articulation_marks_in_score |
| sustain_pedal (criterion) | In rubric, often not measurable | Needs pedal marks in MusicXML; transcriber must report pedal | not_assessed: no_pedal_marks_in_score / transcriber_does_not_detect_pedal |
| chord_correctness, missing_chord_notes, extra_chord_notes, chord_voicing | In rubric, not measurable for one-line songs | No score onset group has >= 2 notes | not_assessed: no_chords_in_score; 10 % of weight redistributed |
| note_duration teacher metric (duration_vs_teacher_pct) | In rubric, needs teacher data | No teacher profile for the song version -> falls back to duration_within_pct | Fallback metric used |
| dynamics fallback (dynamics_vs_teacher_corr) | In rubric, needs teacher data | Requires a profile and >= 6 notes with loudness in both | not_assessed when also unmarked |
| articulation fallback (articulation_vs_teacher_pct) | In rubric, needs teacher data | Requires a profile with clearly detached/connected notes | not_assessed when also unmarked |
| dynamic_consistency with model source | In rubric, depends on optional model | Velocity flat and dynamics weights not downloaded | not_assessed: no_loudness_source |
| tempo target from song bpm | Configured but ignored | Song bpm stored by the API is not passed by the worker (KI-1) | Target = score tempo or 100 bpm default |
| tempo target_bpm param | Supported, not configured | TalentGum rubric gives no target_bpm | Score tempo used |
| notes_present_pct, chord_wrong_tone_pct, dynamic_range, dynamic_variation_vel_std, hesitation_count, restart_count, pedal_use_pct, tempo_vs_teacher_pct | Metric implemented, not in rubric | Defined in METRICS but no TalentGum criterion uses them | Computed only if a rubric version adds them |
| verify_missing_audio | Implemented, disabled | TalentGum rubric option false | Spectral check of missing notes not run |
| Kong pedal / third vote | Implemented, disabled | pedal_source primary; second_opinion ['hft'] | Kong never runs with the TalentGum rubric |
| Musical expression, rubato, voice balance, tone, other pedals, ornaments, fingering | Not implemented | No code | Not part of any score |

## Gap analysis

| Gap | Category | Params | Teacher | Risk | Recommendation |
|---|---|---|---|---|---|
| No real-audio validation of any parameter | Partially evaluated | All | Yes | High | Collect 30-50 teacher-graded TalentGum recordings per song; run ras evaluate (error precision/recall, score agreement) and ras calibrate (isotonic maps, NNLS weights). Existing tooling: ras/eval, ras/tools/cli.py. |
| Rubric weights, thresholds and fluency penalties are guesses | Heuristic | P08-P32, P33 | Yes | High | ras calibrate on teacher grades (already implemented); store as rubric v2 and check with POST /v1/rubrics/test before activating. |
| Confidence is uncalibrated | Heuristic | P34 | Yes | High | Fit confidence on reviewed assessments (ras evaluate finds the threshold keeping false alarms <= 10 %); consider logistic regression on the existing reasons and model agreement. |
| False 'missing' on re-struck repeated notes | Partially evaluated | P08, P10 | Yes | Medium | Decide second_opinion_policy (uncertain vs credit) from teacher reviews; optionally enable verify_missing_audio; fine-tune Transkun on reviewed recordings (ras finetune prepare, GPU). |
| Keyboard harmonics counted as extra notes in chord songs | Partially evaluated | P11, P15b | No | Medium | Extend harmonic filtering to chord songs using score pitches per group (any_member mode of match_groups already exists); or fine-tune Transkun on keyboard recordings. |
| Velocity unreliable or flat on student keyboards | Partially evaluated | P04, P25-P27 | Yes | Medium | Per-keyboard calibration from teacher recordings (teacher profile z-scores already normalise per recording); validate PDE on TalentGum keyboards before relying on it. |
| Dynamics/articulation/pedal depend on score marks | Configured but not measurable | P25, P27, P28 | Yes | Medium | Ask the client for marked MusicXML, or record 2-3 teacher takes per song so the *_vs_teacher fallbacks apply (POST /v1/songs/{id}/teacher-profile). |
| Rubato scored as instability | Not implemented | P22, P38 | Yes | Low | Compare the student's local tempo curve with the teachers' curve (extend ras/core/profile.py to store per-group timing; add a tempo-curve correlation metric). |
| Tempo target | Configured but not measurable | P21 | No | Medium | Store the user bpm override separately and pass it in the worker; compare against the tempo map rather than ref.bpm for scores with tempo changes. |
| No beat/downbeat model; metre inferred only from score alignment | Partially evaluated | P18-P22 | No | Low | PDE's beat/downbeat heads are already computed and discarded; evaluate them as an independent beat track (no new dependency). |
| Voice / hand balance | Not implemented | P39 | Yes | Low | Deterministic: compare loudness of score voice 1 (melody) vs other voices using existing per-note loudness and the parsed voice field. |
| Musicality / phrasing | Not implemented | P37 | Yes | Low | No open, commercially usable model exists (docs/CRITERIA.md). Keep with teachers; later train a regressor on TalentGum teacher grades using the existing expression features. |
| Pedal: binary only; Kong unvalidated on keyboards | Partially evaluated | P28 | Yes | Low | Validate pedal_source agree (Transkun AND Kong) on teacher recordings; add pedal-change timing vs harmony changes later. |
| Partial attempts (assigned bars) | Not implemented | P43 | No | Medium | Implement HANDOFF next step 2: slice_bars in reference.py, bar range on assessments (needs Alembic first). |
| Every result is teacher-gated | Dependent on teacher review | P33-P36 | Yes | - | Keep until calibration shows the automatic score agrees with teachers; then auto-release results above the calibrated confidence threshold. |

## Legend

- **AI prediction**: A neural network outputs the value directly from audio (note events, pedal events, loudness class).
- **Deterministic**: Fixed rule or classical algorithm on the AI outputs and the score; same input always gives the same output.
- **Heuristic**: Deterministic, but its thresholds or penalty weights are uncalibrated first guesses (stated as such in the code or docs).
- **Hybrid**: Deterministic decision that consults a second AI model (e.g. hFT second opinion).
- **Fully implemented**: Code exists end to end and the value is produced for every normal recording.
- **Partially implemented**: Code exists, but the value is only produced under conditions (score marks, keyboard hardware, teacher data, song type), or part of the parameter is not covered.
- **Not implemented**: Searched for in the code and absent. A rubric entry or metric name alone never counts as implemented.
- **Validation**: Every accuracy figure in this repository comes from synthetic audio. Nothing has been validated on real TalentGum recordings yet.
