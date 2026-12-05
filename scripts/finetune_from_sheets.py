"""Build a Transkun fine-tuning set from the batch annotation sheets (unreviewed, high-confidence clips).

The sheets come from `ras segment` and nobody has checked them, so labels are made by aligning each
clip to its song's score, and only the clips the pipeline was most sure of are used:
status `auto`, coverage `full`, match score >= --min-score. A clip is dropped again if, after
alignment, fewer than --min-correct of its score notes were heard as correct.

Labels (`--labels heard`, the default since 5 Dec 2026): every note the released model heard in the clip,
both hands, extra notes included, with its own onset, offset and velocity. The score only chooses which
clips are trusted (status, match score, share of score notes heard correctly); it adds no notes.

`--labels score` is the first run's labelling, kept for reference only: right-hand score notes at the heard
onset, missing notes added at the timing map's estimate, everything else unlabelled. A model trained on it
learned to drop notes (on synthetic songs onset F1 fell from 0.97 to 0.48 and extra-note recall from 0.82 to
0.01), because every note outside the score was taught as silence. See docs/FINETUNE_GPU.md.

Synthetic songs with exact labels are added (`--synth-train`, `--synth-val`): in training they keep the
model transcribing every note; `synth_validation` lets training reject a step that forgets how.

Validation is a set of whole students, so no student is in both splits.

    python scripts/finetune_from_sheets.py --sheets a.xlsx b.xlsx c.xlsx \
        --classes ~/Downloads/batch-1_upload/classes ~/Downloads/batch-2_upload/classes \
                  ~/Downloads/batch-3_upload/classes \
        --songs ~/Downloads/batch-1_upload/songs --out data/finetune_talentgum_v2
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import time
from pathlib import Path

import numpy as np

SR = 44100
PAD_S = 2.0  # the sheets give whole seconds; pad so no note is cut off


def _secs(t) -> float:
    m, s = str(t).split(":")
    return int(m) * 60 + float(s)


def read_sheets(paths: list[Path], min_score: float) -> list[dict]:
    import openpyxl

    out = []
    for p in paths:
        ws = openpyxl.load_workbook(p, read_only=True)["Song attempts"]
        rows = ws.iter_rows(values_only=True)
        head = [str(h) for h in next(rows)]
        for r in rows:
            if not r[0]:
                continue
            d = dict(zip(head, r))
            video = d.get("video no") or str(d.get("file", "")).removesuffix(".m4a")
            if d["status"] != "auto" or d["full/partial"] != "full" or (d["match score"] or 0) < min_score:
                continue
            out.append({"student": str(d["student"]), "video": str(video), "song": d["song"],
                        "start_s": _secs(d["start mm:ss"]), "end_s": _secs(d["end mm:ss"]),
                        "match_score": float(d["match score"]), "sheet": p.name})
    return out


def find_class(classes: list[Path], student: str, video: str) -> Path | None:
    for root in classes:
        for ext in (".m4a", ".mp4", ".wav", ".flac"):
            f = root / student / f"{video}{ext}"
            if f.exists():
                return f
    return None


def cut(src: Path, start: float, end: float, dst: Path) -> None:
    s = max(0.0, start - PAD_S)
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-ss", f"{s:.2f}", "-t",
                    f"{end + PAD_S - s:.2f}", "-i", str(src), "-ac", "1", "-ar", str(SR), str(dst)], check=True)


def _clean(notes: list[tuple[int, float, float, int]]) -> list[tuple[int, float, float, int]]:
    """A re-struck key ends where it is struck again; overlapping same-pitch notes are ambiguous in MIDI."""
    notes = sorted(notes, key=lambda x: (x[0], x[1]))
    clean = []
    for i, (p, a, b, v) in enumerate(notes):
        if i + 1 < len(notes) and notes[i + 1][0] == p:
            b = min(b, notes[i + 1][1] - 0.01)
        if b - a >= 0.03:
            clean.append((p, a, b, v))
    return clean


def correct_fraction(res: dict) -> float:
    """Share of the (selected-hand) score notes the alignment judged correct: how far the clip is trusted."""
    st = [n["status"] for n in res["notes"] if n.get("ref_index") is not None]
    return sum(s == "correct" for s in st) / len(st) if st else 0.0


def label_heard(heard) -> list[tuple[int, float, float, int]]:
    """Every note the model heard, as heard (pitch, onset, offset, velocity)."""
    return _clean([(int(n.pitch), float(n.onset), float(n.offset), max(1, min(127, int(round(n.velocity or 64)))))
                   for n in heard])


def label_score(res: dict, ref) -> list[tuple[int, float, float, int]]:
    """The first run's labels (score notes only). Kept for reference: it teaches the model to drop notes."""
    shift = int(res.get("transposition", {}).get("applied", 0))
    spb = 60.0 / (res.get("summary", {}).get("mean_bpm") or ref.bpm)
    notes = []
    for n in res["notes"]:
        r = n.get("ref_index")
        if r is None:
            continue
        st = n["status"]
        if st == "correct":
            on, pitch = n.get("perf_onset_s"), int(ref.notes["pitch"][r]) + shift
        elif st in ("wrong_pitch", "wrong_octave") and n.get("perf_pitch") is not None:
            on, pitch = n.get("perf_onset_s"), int(n["perf_pitch"])
        elif st == "missing":
            on, pitch = n.get("expected_onset_s"), int(ref.notes["pitch"][r]) + shift
        else:
            continue
        if on is None:
            continue
        dur = max(0.9 * float(ref.notes["duration_beat"][r]) * spb, 0.05)
        notes.append((pitch, float(on), float(on) + dur, 64))
    return _clean(notes)


class _Keep:
    """Passes transcription through and keeps the last result, so labels can use every heard note."""

    def __init__(self, inner):
        self.inner, self.name, self.sample_rate, self.last = inner, inner.name, inner.sample_rate, None
        self.version = getattr(inner, "version", inner.name)

    def transcribe(self, audio, sr):
        self.last = self.inner.transcribe(audio, sr)
        return self.last


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheets", nargs="+", type=Path)
    ap.add_argument("--classes", nargs="+", type=Path)
    ap.add_argument("--from-clips", type=Path,
                    help="Relabel the clips an earlier build already cut (its folder, e.g. data/finetune_talentgum): "
                         "same clips and validation students, no sheets or class recordings needed")
    ap.add_argument("--songs", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("data/finetune_talentgum_v2"))
    ap.add_argument("--labels", choices=("heard", "score"), default="heard",
                    help="heard: every note the model heard (default); score: the first run's labels (do not use)")
    ap.add_argument("--synth-train", type=int, default=100, help="Synthetic songs added to training (~50 s each)")
    ap.add_argument("--synth-val", type=int, default=30, help="Synthetic songs for the forgetting check")
    ap.add_argument("--min-score", type=float, default=0.85)
    ap.add_argument("--min-correct", type=float, default=0.8)
    ap.add_argument("--val-fraction", type=float, default=0.15)
    ap.add_argument("--limit", type=int, default=0, help="Only the first N clips (for a timing test)")
    ap.add_argument("--rubric", type=Path, default=Path("data/rubrics/talentgum_beginner_v1.json"))
    args = ap.parse_args()
    if not args.from_clips and not (args.sheets and args.classes):
        ap.error("give --sheets and --classes, or --from-clips")

    import shutil

    import pretty_midi

    from ras.core.rubric import load_rubric
    from ras.core.score.reference import load_reference, select_hands
    from ras.core.transcribe import get_transcriber
    from ras.eval import finetune as ft
    from ras.pipeline import assess

    out = args.out
    for d in ("clips", "audio", "midi"):
        (out / d).mkdir(parents=True, exist_ok=True)
    rubric = load_rubric(args.rubric)
    refs = {p.stem: select_hands(load_reference(p), rubric.options.hands)
            for p in sorted(args.songs.iterdir()) if p.suffix.lower() in (".mxl", ".mid", ".midi", ".xml")}

    if args.from_clips:
        with (args.from_clips / "clips_log.csv").open() as f:
            clips = [{"student": r["student"], "video": r["video"], "song": r["song"], "start_s": float(r["start_s"]),
                      "end_s": float(r["end_s"]), "split": r["split"]}
                     for r in csv.DictReader(f) if r["kept"] == "True"]
        students = sorted({c["student"] for c in clips})
        val = {c["student"] for c in clips if c["split"] == "validation"}
    else:
        clips = read_sheets(args.sheets, args.min_score)
        students = sorted({c["student"] for c in clips})
        rng = np.random.default_rng(0)
        val = set(rng.choice(students, max(1, round(len(students) * args.val_fraction)), replace=False).tolist())
    if args.limit:
        clips = clips[: args.limit]
    print(f"{len(clips)} clips from {len(students)} students; validation students: {sorted(val)}", flush=True)

    tr = _Keep(get_transcriber("transkun"))
    log_path = out / "clips_log.csv"
    done = set()
    if log_path.exists():
        with log_path.open() as f:
            done = {r["name"] for r in csv.DictReader(f)}
    logf = log_path.open("a", newline="")
    log = csv.DictWriter(logf, fieldnames=["name", "student", "video", "song", "start_s", "end_s", "split",
                                           "kept", "reason", "correct_frac", "n_labels", "duration"])
    if not done:
        log.writeheader()
    t0 = time.time()
    for k, c in enumerate(clips):
        name = f"{c['student']}_{c['video']}_{int(c['start_s'])}_{c['song']}".replace(")", "-").replace(" ", "_")
        if name in done:
            continue
        split = "validation" if c["student"] in val else "train"
        row = {"name": name, "student": c["student"], "video": c["video"], "song": c["song"],
               "start_s": c["start_s"], "end_s": c["end_s"], "split": split, "kept": False, "reason": "",
               "correct_frac": "", "n_labels": "", "duration": ""}
        if args.from_clips:
            src = args.from_clips / "audio" / f"{name}.wav"
            src = src if src.exists() else None
        else:
            src = find_class(args.classes, c["student"], c["video"])
        if src is None or c["song"] not in refs:
            row["reason"] = "no_audio" if src is None else "no_song_file"
        else:
            wav = out / "clips" / f"{name}.wav"
            try:
                if args.from_clips:
                    shutil.copyfile(src, wav)
                else:
                    cut(src, c["start_s"], c["end_s"], wav)
                res = assess(refs[c["song"]], wav, rubric, tr).model_dump()
                if res["status"] != "completed" or not res["notes"]:
                    row["reason"] = res.get("error_code") or res["status"]
                else:
                    frac = correct_fraction(res)
                    notes = label_heard(tr.last.notes) if args.labels == "heard" else label_score(res, refs[c["song"]])
                    row["correct_frac"], row["n_labels"] = round(frac, 3), len(notes)
                    if frac < args.min_correct:
                        row["reason"] = "too_few_correct"
                    else:
                        audio_dst = out / "audio" / f"{name}.wav"
                        wav.replace(audio_dst)
                        pm = pretty_midi.PrettyMIDI()
                        inst = pretty_midi.Instrument(program=0)
                        inst.notes = [pretty_midi.Note(v, p, a, b) for p, a, b, v in notes]
                        pm.instruments.append(inst)
                        pm.write(str(out / "midi" / f"{name}.mid"))
                        import soundfile as sf
                        row["kept"], row["duration"] = True, round(sf.info(str(audio_dst)).duration, 2)
            except Exception as exc:  # one bad clip must not stop a long run
                row["reason"] = f"error: {exc}"[:200]
            if wav.exists():
                wav.unlink()
        log.writerow(row)
        logf.flush()
        el = time.time() - t0
        print(f"[{k + 1}/{len(clips)}] {name}: {'kept' if row['kept'] else row['reason']} "
              f"({row['correct_frac']}) {el / 60:.1f} min", flush=True)
    logf.close()

    with log_path.open() as f:
        kept = [r for r in csv.DictReader(f) if r["kept"] == "True"]
    rows = [{"canonical_composer": "talentgum", "canonical_title": r["song"], "split": r["split"], "year": 2026,
             "midi_filename": f"midi/{r['name']}.mid", "audio_filename": f"audio/{r['name']}.wav",
             "duration": r["duration"]} for r in kept]
    if not args.limit:
        # fixed seeds, different from `ras synth`'s default 0 that the final benchmark uses
        rows += ft.add_synthetic(out, args.synth_train, seed=101, split="train") if args.synth_train else []
        rows += ft.add_synthetic(out, args.synth_val, seed=202, split="synth_validation") if args.synth_val else []
    with (out / "metadata.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    def minutes(split, composer=None):
        return round(sum(float(r["duration"]) for r in rows if r["split"] == split
                         and (composer is None or r["canonical_composer"] == composer)) / 60, 1)

    summary = {"labels": args.labels, "kept_clips": len(kept),
               "train": sum(r["split"] == "train" for r in rows),
               "validation": sum(r["split"] == "validation" for r in rows),
               "synth_validation": sum(r["split"] == "synth_validation" for r in rows),
               "train_minutes_class": minutes("train", "talentgum"),
               "train_minutes_synthetic": minutes("train", "synthetic"),
               "validation_minutes": minutes("validation"), "synth_validation_minutes": minutes("synth_validation"),
               "validation_students": sorted(val), "min_score": args.min_score, "min_correct": args.min_correct}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(summary)
    if args.limit or not summary["train"] or not summary["validation"]:
        return
    ft.build_pickles(out)
    print(f"Done. Pack it for the GPU machine (from {out.parent}):\n"
          f"  tar -cf ../{out.name}.tar -C {out.parent} --exclude clips {out.name}\n"
          f"then on the GPU: DATA=data/{out.name} OUT=runs/{out.name.replace('finetune_', '')} "
          f"scripts/run_finetune_gpu.sh ~/{out.name}.tar")


if __name__ == "__main__":
    main()
