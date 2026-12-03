# Fine-tuning Transkun on TalentGum clips (GPU run)

Status, 3 Dec 2026: training set built on the laptop; training not run yet.

## What is being trained

Transkun V2 (`pretrained/2.0.pt`) continued on 346 clips (151 min) from the class recordings, chosen by
`scripts/finetune_from_sheets.py` from the batch-1/2/3 annotation sheets:
- the clips `ras segment` was surest of: status `auto`, full song, match score ≥ 0.85;
- each clip aligned to its song's score (right hand); a note's label is the score pitch at the onset the
  model heard (missing notes at the timing map's estimate, wrongly played notes at the heard pitch);
- clips with < 80% of their score notes heard correctly dropped (18 of 364).

Split by student: 292 training clips from 36 students, 54 validation clips (21 min) from 7 other students.

**Caveat.** No person checked these labels; they come from the released model plus the score. A higher
validation score means closer agreement with these labels, not proof the model hears better. Before
switching production to the new weights, compare old and new against teacher ratings or by listening.

## Why the data is not in this repo

The repository is public. The training set holds children's recordings, notes derived from them and
student names, so it is git-ignored and copied to the GPU machine directly:

```bash
# on the laptop (the tar is next to the repo folder, about 800 MB)
scp "<folder holding the repo>/finetune_talentgum.tar" <user>@<gpu-host>:~/
```

## Run

```bash
git pull   # this branch
scripts/run_finetune_gpu.sh ~/finetune_talentgum.tar
```

It sets up `.venv` (`pip install -e ".[transkun,finetune]"`), checks the GPU, unpacks the data into
`data/finetune_talentgum/`, and starts training detached, logging to `runs/talentgum/train.log`.

- Step 0 validates the released model on the 7 validation students: the number to beat.
- Every 1000 steps it validates and keeps the best weights by onset F1 (`f1`). `f1_offset` is printed too,
  but the labels' note ends are estimated from the score, so don't choose by it.
- 20,000 steps, peak learning rate 2e-5 (small: this adjusts a trained model). Estimated 3-6 h on one
  GPU, not measured.
- Out of GPU memory: `BATCH=2 scripts/run_finetune_gpu.sh`. Loss NaN: `MAX_LR=1e-5`.
- Interrupted: `RESUME=1 scripts/run_finetune_gpu.sh`.

Do not use `python -m transkun.train`: in transkun 2.2.2 its single-GPU path crashes
(`dropout_last=True` passed to torch's DataLoader). `scripts/train_transkun.py` is the same loop for
one process.

## Outputs (`runs/talentgum/`)

| File | What |
|---|---|
| `transkun_talentgum.pt` | best weights by validation onset F1, in the released format |
| `history.json` | every validation result (step 0 = released model) and the training loss |
| `last.pt` | full training state, for `--resume` |
| `train.log` | the log |

Use the weights with `RAS_TRANSKUN_WEIGHT=/path/to/transkun_talentgum.pt`, only after the comparison
above.

## Prompt for Claude Code on the GPU instance

> In this repo (Talentgum), fine-tune Transkun by following docs/FINETUNE_GPU.md. The training set is
> at ~/finetune_talentgum.tar. Run `scripts/run_finetune_gpu.sh ~/finetune_talentgum.tar`, fix any setup
> problem it reports (CUDA build of torch, Python 3.12, GPU memory: retry with BATCH=2), and confirm
> training has started and step-0 validation printed. Then watch `runs/talentgum/train.log` until
> training finishes (check every ~20 minutes; don't restart a run that is progressing). When it is done,
> report: GPU used, total time, the step-0 (released model) validation onset F1/precision/recall vs the
> best fine-tuned step, the step it came from, and the path of `transkun_talentgum.pt`. Do not change
> production settings or RAS_TRANSKUN_WEIGHT, and do not commit or push the data, the runs folder or
> any weights: the repository is public and the data contains children's recordings.
