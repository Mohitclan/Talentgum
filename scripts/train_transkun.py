"""Fine-tune Transkun V2 on one GPU (or, slowly, the CPU) from the released weights.

Why not `python -m transkun.train`: in transkun 2.2.2 its single-process path passes `dropout_last=True`
to torch's DataLoader and crashes, and it calls `.cuda()` unconditionally. This is the same loop
(AdaBelief, OneCycleLR, adaptive gradient clipping at the 0.8 quantile, the model's own log-likelihood
loss, F1 validation) for one process, starting from `pretrained/2.0.pt`.

    python scripts/train_transkun.py data/finetune_talentgum_v2 --out runs/talentgum_v2 \
        --n-iter 6000 --max-lr 1e-5 --batch-size 4 --augment

Writes `<out>/last.pt` (full state, resumable), `<out>/transkun_talentgum.pt` (the best weights, in the
released format for RAS_TRANSKUN_WEIGHT), `<out>/weights_step<N>.pt` (the weights at every validation, so
another step can be chosen later) and `<out>/history.json`.

Choosing the best step. If the dataset has `val_synth.pickle` (synthetic songs with exact labels), a step
only counts when its onset F1 there is within --synth-tol of the released model's (step 0): the first
fine-tune looked better on class clips while it had learned to drop notes. If no step passes, the saved
weights stay the released model's.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import time
from pathlib import Path

import numpy as np
import torch


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset", type=Path,
                    help="Folder with train.pickle / val.pickle (scripts/finetune_from_sheets.py)")
    ap.add_argument("--out", type=Path, default=Path("runs/talentgum"))
    ap.add_argument("--n-iter", type=int, default=6000)
    ap.add_argument("--max-lr", type=float, default=1e-5)
    ap.add_argument("--synth-tol", type=float, default=0.01,
                    help="A step may lose at most this much synthetic onset F1 vs the released model")
    ap.add_argument("--weight-decay", type=float, default=1e-4)
    ap.add_argument("--batch-size", type=int, default=4)
    ap.add_argument("--val-every", type=int, default=1000)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--augment", action="store_true")
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    ap.add_argument("--resume", action="store_true", help="Continue from <out>/last.pt")
    args = ap.parse_args()

    import moduleconf
    import torch_optimizer as optim
    import transkun
    from transkun import Data
    from transkun.TrainUtil import MovingBuffer, getOptimizerGroup

    dev = torch.device(args.device)
    if dev.type == "cuda":
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
    pre = Path(transkun.__file__).parent / "pretrained"
    mgr = moduleconf.parseFromFile(str(pre / "2.0.conf"))
    conf = mgr["Model"].config
    model = mgr["Model"].module.TransKun(conf=conf).to(dev)
    model.load_state_dict(torch.load(pre / "2.0.pt", map_location=dev, weights_only=True)["state_dict"], strict=False)

    opt = optim.AdaBelief(getOptimizerGroup(model), args.max_lr, weight_decouple=True, eps=1e-8,
                          weight_decay=args.weight_decay, rectify=True)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, args.max_lr, max(args.n_iter, 1), pct_start=0.05,
                                                cycle_momentum=False, final_div_factor=2, div_factor=20)
    args.out.mkdir(parents=True, exist_ok=True)
    hist = {"val": [], "train_loss": []}
    step, best_f1, best = 0, -1.0, None
    if args.resume and (args.out / "last.pt").exists():
        c = torch.load(args.out / "last.pt", map_location=dev, weights_only=False)  # our own file
        model.load_state_dict(c["state_dict"])
        opt.load_state_dict(c["optimizer"])
        sched.load_state_dict(c["scheduler"])
        step, best_f1, best, hist = c["step"], c["best_f1"], c["best_state_dict"], c["history"]
        print(f"resumed at step {step}, best F1 {best_f1:.4f}")

    train_set = Data.DatasetMaestro(str(args.dataset), str(args.dataset / "train.pickle"))
    val_set = Data.DatasetMaestro(str(args.dataset), str(args.dataset / "val.pickle"))
    synth_pickle = args.dataset / "val_synth.pickle"
    synth_set = Data.DatasetMaestro(str(args.dataset), str(synth_pickle)) if synth_pickle.exists() else None
    print("forgetting check:", f"{len(synth_set.data)} synthetic songs" if synth_set else "none (no val_synth.pickle)",
          flush=True)
    aug = Data.AugmentatorAudiomentations(sampleRate=44100) if args.augment else None
    hop, chunk = conf.segmentHopSizeInSecond, conf.segmentSizeInSecond

    def validate(ds) -> dict:
        """Onset-only F1 ("f1", what the assessment relies on) and onset+offset F1 ("f1_offset").

        The labels' offsets are estimated from the score, so the offset score is reported but not
        used to pick the best weights.
        """
        from transkun.Evaluation import compareTranscription
        from transkun.Util import makeFrame

        it = Data.DatasetMaestroIterator(ds, hopSizeInSecond=hop, chunkSizeInSecond=chunk,
                                         notesStrictlyContained=False, seed=0)
        dl = torch.utils.data.DataLoader(it, batch_size=2 * args.batch_size, collate_fn=Data.collate_fn,
                                         num_workers=args.workers, shuffle=False)
        model.eval()
        tot = {"logp": 0.0, "sec": 0.0, "gt": 0, "est": 0, "on": 0.0, "onoff": 0.0}
        with torch.no_grad():
            for batch in dl:
                gts = [s["notes"] for s in batch]
                x = torch.stack([torch.from_numpy(s["audioSlice"]) for s in batch], 0).to(dev)
                tot["logp"] += model.log_prob(x, gts).sum(-1).mean().item() * len(batch)
                tot["sec"] += x.shape[1] / model.fs * len(batch)
                ests, _ = model.transcribeFrames(makeFrame(x.transpose(-1, -2), model.hopSize, model.windowSize))
                for est, gt in zip(ests, gts):
                    m = compareTranscription(est, gt)
                    tot["gt"] += m["nGT"]
                    tot["est"] += m["nEst"]
                    tot["on"] += m["note"][1] * m["nGT"]
                    tot["onoff"] += m["note+offset"][1] * m["nGT"]
        model.train()

        def f1(c: float) -> float:
            p, r = c / max(tot["est"], 1e-9), c / max(tot["gt"], 1e-9)
            return 2 * p * r / (p + r) if p + r else 0.0

        return {"meanNLL": -tot["logp"] / max(tot["sec"], 1e-9), "f1": f1(tot["on"]),
                "precision": tot["on"] / max(tot["est"], 1e-9), "recall": tot["on"] / max(tot["gt"], 1e-9),
                "f1_offset": f1(tot["onoff"]), "n_gt": int(tot["gt"]), "n_est": int(tot["est"])}

    def save() -> None:
        torch.save({"state_dict": model.state_dict(), "optimizer": opt.state_dict(), "scheduler": sched.state_dict(),
                    "step": step, "best_f1": best_f1, "best_state_dict": best, "history": hist}, args.out / "last.pt")
        if best is not None:
            torch.save({"state_dict": best}, args.out / "transkun_talentgum.pt")
        (args.out / "history.json").write_text(json.dumps(hist, indent=1))

    def after_val(r: dict) -> None:
        nonlocal best_f1, best
        r["step"] = step
        ok = True
        if synth_set is not None:
            rs = validate(synth_set)
            r["synth"] = rs
            if step == 0:
                hist["synth_base_f1"] = rs["f1"]
            floor = hist["synth_base_f1"] - args.synth_tol
            ok = rs["f1"] >= floor
            print(f"synthetic check: f1 {rs['f1']:.4f} (released {hist['synth_base_f1']:.4f}, floor {floor:.4f}, "
                  f"precision {rs['precision']:.3f} recall {rs['recall']:.3f}) {'ok' if ok else 'FAILED'}", flush=True)
        r["synth_ok"] = ok
        hist["val"].append(r)
        print("validation:", {k: v for k, v in r.items() if k != "synth"}, flush=True)
        if step:
            torch.save({"state_dict": model.state_dict()}, args.out / f"weights_step{step}.pt")
        if ok and r["f1"] > best_f1:
            best_f1, best = r["f1"], copy.deepcopy(model.state_dict())
            print("  best so far" + (" (the released model)" if step == 0 else ""), flush=True)
        elif not ok:
            print("  not eligible: forgot how to transcribe synthetic songs", flush=True)
        save()

    if step == 0:
        after_val(validate(val_set))  # the released model on our validation students: the baseline to beat

    clip_hist = MovingBuffer(initValue=40, maxLen=10000)
    model.train()
    epoch, losses, t0 = 0, [], time.time()
    while step < args.n_iter:
        it = Data.DatasetMaestroIterator(train_set, hop, chunk, seed=epoch * 100, augmentator=aug,
                                         notesStrictlyContained=False)
        dl = torch.utils.data.DataLoader(it, batch_size=args.batch_size, collate_fn=Data.collate_fn_batching,
                                         num_workers=args.workers, shuffle=True, drop_last=True)
        for batch in dl:
            opt.zero_grad()
            audio = batch["audioSlices"].to(dev)
            logp = model.log_prob(audio, batch["notes"])
            loss = -logp.sum(-1).mean()
            (loss / 50).backward()
            clip = clip_hist.getQuantile(0.8)
            norm = torch.nn.utils.clip_grad_norm_(model.parameters(), clip)
            clip_hist.step(norm.item())
            opt.step()
            sched.step()
            step += 1
            per_s = loss.item() / (audio.shape[1] / model.conf.fs)
            if math.isnan(per_s):
                raise SystemExit("loss is NaN; lower --max-lr")
            losses.append(per_s)
            if step % 20 == 0:
                print(f"step {step}/{args.n_iter} loss/s {np.mean(losses[-20:]):.3f} grad {norm.item():.1f} "
                      f"lr {sched.get_last_lr()[0]:.2e} {(time.time() - t0) / 60:.1f} min", flush=True)
            if step % args.val_every == 0 or step >= args.n_iter:
                hist["train_loss"].append({"step": step, "loss_per_s": float(np.mean(losses))})
                losses = []
                after_val(validate(val_set))
            if step >= args.n_iter:
                break
        epoch += 1
    best_step = max((v for v in hist["val"] if v.get("synth_ok", True)), key=lambda v: v["f1"])["step"]
    print(f"done. best validation F1 {best_f1:.4f} at step {best_step}"
          f"{' (no fine-tuned step beat the released model)' if best_step == 0 else ''}; "
          f"weights: {args.out / 'transkun_talentgum.pt'}")


if __name__ == "__main__":
    main()
