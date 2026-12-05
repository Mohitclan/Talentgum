# Fine-tuning Transkun on TalentGum clips (GPU run)

## Status

**First run (3-5 Dec 2026): failed, do not use its weights.** 20,000 steps on a T4 (~13 h). Validation onset F1
on class clips rose from 0.668 to 0.882, but on 40 synthetic songs with known notes (`ras benchmark`) onset F1
fell from 0.970 to 0.479 and extra-note recall from 0.82 to 0.01: the model had learned to write down far
fewer notes. Cause: its labels held only the right-hand score notes, so every other note (left hand, teacher,
the student's extra notes) was taught as silence, and missing notes were added where nobody played.

**Second run (v2, 5 Dec 2026): passed. Not switched on in production yet.** 6,000 steps on the T4 (~5 h);
best step 4000. Every validation passed the forgetting check.

| | Released | First run | v2 |
|---|---|---|---|
| Class-clip validation onset F1 | 0.936 | 0.882* | **0.971** |
| Synthetic songs (benchmark, seed 0): onset F1 | 0.970 | 0.479 | **0.997** |
| onset recall | 0.964 | 0.326 | **0.996** |
| mistake detection F1 | 0.811 | 0.101 | **0.921** |
| extra-note recall / precision | 0.82 / 0.57 | 0.01 / 0.01 | **0.82 / 0.90** |
| missing-note precision | 0.67 | 0.06 | **0.95** |
| clips flagged for review | 2.5% | 97.5% | **0%** |

\* first run against its own (score-only) labels, not comparable.

On the 10 teacher-rated class clips (average of 4 teachers, 1-5 scale, beginner rubric v2), the average gap
from the teachers is 0.38 for v2 and 0.40 for the released model (one teacher vs the others: 0.46). Whole-number
ratings match on 9 of 10 clips; on the tenth v2 marks two notes the released model called missed as uncertain,
matching the teachers. So on these real Zoom clips v2 is at least as good, not clearly better: they are easy
clips the released model already heard well, and the synthetic songs in training share the benchmark's piano
sound, which flatters the synthetic numbers. Rubric v2 was tuned on the same 10 clips (in-sample).
Scripts: `scripts/compare/` (data folder `$TALENTGUM_COMPARE_DIR`, outside the repo).

v2 changes:
- labels are every note the released model heard (both hands, extra notes), with its own timing; the score
  only decides which clips are trusted, and adds no notes;
- ~100 synthetic songs with exact labels (planted wrong, missing and extra notes) are mixed into training;
- 30 more synthetic songs are a forgetting check: a step only counts as best if its synthetic onset F1 is
  within 0.01 of the released model's. If none passes, the released weights are kept;
- 6,000 steps at peak learning rate 1e-5 (the first run stopped improving by ~7,000); every validation's
  weights are saved as `weights_step<N>.pt`.

**Caveat.** No person checked these labels. The class-clip labels come from the released model itself, so
expect a small gain on Zoom-quality audio at best. Real gains need clips a teacher annotated note by note.

## Build the training set (laptop, several hours on CPU)

```bash
.venv/bin/python scripts/finetune_from_sheets.py \
  --sheets ~/Downloads/batch-1_annotations.xlsx ~/Downloads/batch-2_out/batch-2_annotations.xlsx \
           ~/Downloads/batch-3_annotations.xlsx \
  --classes ~/Downloads/batch-1_upload/classes ~/Downloads/batch-2_upload/classes \
            ~/Downloads/batch-3_upload/classes \
  --songs ~/Downloads/batch-1_upload/songs --out data/finetune_talentgum_v2
```

It writes `data/finetune_talentgum_v2/` and prints the `tar` command for packing it. Validation students
are the same 7 as the first run.

**Faster, on the GPU machine:** the first run's clips are already cut there (`data/finetune_talentgum/`), so
they can be relabelled in place, with no sheets, class recordings or copying (copy the 6 song files first):

```bash
.venv/bin/python scripts/finetune_from_sheets.py --from-clips data/finetune_talentgum \
  --songs ~/songs --out data/finetune_talentgum_v2
OUT=runs/talentgum_v2 scripts/run_finetune_gpu.sh
```

## Why the data is not in this repo

The repository is public. The training set holds children's recordings, notes derived from them and
student names, so it is git-ignored and copied to the GPU machine directly:

```bash
# on the laptop (the tar is next to the repo folder, about 800 MB)
scp "<folder holding the repo>/finetune_talentgum_v2.tar" <user>@<gpu-host>:~/
```

## Run

```bash
git pull   # this branch
scripts/run_finetune_gpu.sh ~/finetune_talentgum_v2.tar
```

It sets up `.venv` (`pip install -e ".[transkun,finetune]"`), checks the GPU, unpacks the data into
`data/finetune_talentgum_v2/`, and starts training detached, logging to `runs/talentgum_v2/train.log`.

- Step 0 validates the released model on the 7 validation students and on the synthetic songs: the
  numbers to beat and to keep.
- Every 1000 steps it validates both. A step is kept as best only if class-clip onset F1 (`f1`) is the
  highest so far **and** the `synthetic check` line says `ok`.
- 6,000 steps, peak learning rate 1e-5. On a T4 about 2.6 s per step plus ~8 min per validation: ~5 h.
- Out of GPU memory: `BATCH=2 scripts/run_finetune_gpu.sh`. Loss NaN: `MAX_LR=5e-6`.
- Interrupted: `RESUME=1 scripts/run_finetune_gpu.sh` (resumes from the last validation; the log is
  overwritten, `history.json` keeps every validation).
- The first run's settings, for reference: `DATA=data/finetune_talentgum OUT=runs/talentgum N_ITER=20000
  MAX_LR=2e-5`.

Do not use `python -m transkun.train`: in transkun 2.2.2 its single-GPU path crashes
(`dropout_last=True` passed to torch's DataLoader). `scripts/train_transkun.py` is the same loop for
one process.

## Outputs (`runs/talentgum_v2/`)

| File | What |
|---|---|
| `transkun_talentgum.pt` | best eligible weights, in the released format (the released model's if no step passed) |
| `weights_step<N>.pt` | the weights at every validation |
| `history.json` | every validation result (step 0 = released model) and the training loss |
| `last.pt` | full training state, for `--resume` |
| `train.log` | the log |

Before using the weights (`RAS_TRANSKUN_WEIGHT=/path/to/transkun_talentgum.pt`), run the final test on
the laptop. The benchmark songs (seed 0) are not the ones used in training (seeds 101 and 202):

```bash
.venv/bin/ras synth --n 40 --out ../compare/synth        # once
.venv/bin/ras benchmark --data ../compare/synth --models transkun --out ../compare/bench_old
RAS_TRANSKUN_WEIGHT=<path>/transkun_talentgum.pt .venv/bin/ras benchmark --data ../compare/synth \
  --models transkun --out ../compare/bench_v2
```

Switch only if onset F1 and extra-note recall are at least the released model's (0.970 and 0.82).

## Prompt for Claude Code on the GPU instance

> In this repo (Talentgum), fine-tune Transkun by following docs/FINETUNE_GPU.md. The training set is
> at ~/finetune_talentgum_v2.tar. Run `scripts/run_finetune_gpu.sh ~/finetune_talentgum_v2.tar`, fix any setup
> problem it reports (CUDA build of torch, Python 3.12, GPU memory: retry with BATCH=2), and confirm
> training has started and step-0 validation printed. Then watch `runs/talentgum_v2/train.log` until
> training finishes (check every ~20 minutes; don't restart a run that is progressing). When it is done,
> report: GPU used, total time, the step-0 (released model) validation onset F1/precision/recall vs the
> best eligible step, the step it came from, each step's synthetic check, and the path of `transkun_talentgum.pt`. Do not change
> production settings or RAS_TRANSKUN_WEIGHT, and do not commit or push the data, the runs folder or
> any weights: the repository is public and the data contains children's recordings.
