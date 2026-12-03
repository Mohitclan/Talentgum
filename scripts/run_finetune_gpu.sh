#!/usr/bin/env bash
# Fine-tune Transkun on the TalentGum clips on a CUDA machine. See docs/FINETUNE_GPU.md.
#
#   scripts/run_finetune_gpu.sh [path/to/finetune_talentgum.tar]
#
# Sets up .venv if needed, unpacks the training set into data/finetune_talentgum, checks the GPU, then starts
# training detached (it survives the shell or Claude session ending). Settings via env:
#   N_ITER=20000 MAX_LR=2e-5 BATCH=4 VAL_EVERY=1000 OUT=runs/talentgum RESUME=1
set -euo pipefail
cd "$(dirname "$0")/.."

DATA=data/finetune_talentgum
TAR="${1:-}"
OUT="${OUT:-runs/talentgum}"
N_ITER="${N_ITER:-20000}"
MAX_LR="${MAX_LR:-2e-5}"
BATCH="${BATCH:-4}"
VAL_EVERY="${VAL_EVERY:-1000}"

command -v nvidia-smi >/dev/null || { echo "nvidia-smi not found: this needs a CUDA GPU machine"; exit 1; }
nvidia-smi --query-gpu=name,memory.total,memory.used --format=csv

if [ ! -x .venv/bin/python ]; then
  PY="${PYTHON:-python3.12}"
  command -v "$PY" >/dev/null || PY=python3
  "$PY" -m venv .venv
fi
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -e ".[transkun,finetune]"
.venv/bin/python - <<'EOF'
import numpy, torch, transkun, audiomentations, torch_optimizer
assert torch.cuda.is_available(), "PyTorch cannot see the GPU; install a CUDA build of torch for this driver"
print("torch", torch.__version__, "cuda", torch.version.cuda, torch.cuda.get_device_name(0), "| numpy", numpy.__version__)
EOF

if [ ! -f "$DATA/train.pickle" ]; then
  [ -n "$TAR" ] && [ -f "$TAR" ] || { echo "No $DATA/train.pickle; pass the finetune_talentgum.tar copied from the laptop"; exit 1; }
  mkdir -p data
  tar -xf "$TAR" -C data
fi
n_audio=$(ls "$DATA/audio" | wc -l); n_midi=$(ls "$DATA/midi" | wc -l)
echo "training set: $n_audio audio, $n_midi midi"
[ "$n_audio" -eq 346 ] && [ "$n_midi" -eq 346 ] || echo "WARNING: expected 346 of each (built 1 Dec 2026)"

mkdir -p "$OUT"
extra=()
[ "${RESUME:-0}" = "1" ] && extra+=(--resume)
nohup setsid .venv/bin/python -W ignore scripts/train_transkun.py "$DATA" --out "$OUT" --n-iter "$N_ITER" \
  --max-lr "$MAX_LR" --batch-size "$BATCH" --val-every "$VAL_EVERY" --augment "${extra[@]}" \
  > "$OUT/train.log" 2>&1 < /dev/null &
echo $! > "$OUT/train.pid"
echo "training started, pid $(cat "$OUT/train.pid"); log: $OUT/train.log"
echo "follow with: tail -f $OUT/train.log | grep -E 'validation|step |best|done|Error'"
