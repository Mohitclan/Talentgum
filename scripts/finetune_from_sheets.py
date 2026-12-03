"""Build a Transkun fine-tuning set from the batch annotation sheets (unreviewed, high-confidence clips).

The sheets come from `ras segment` and nobody has checked them, so labels are made by aligning each
clip to its song's score, and only the clips the pipeline was most sure of are used:
status `auto`, coverage `full`, match score >= --min-score. A clip is dropped again if, after
alignment, fewer than --min-correct of its score notes were heard as correct.

Labels per score note (right hand, as the beginner rubric):
- correct            -> score pitch at the onset the model heard
- wrong_pitch/octave -> the pitch the model heard, at that onset
- missing            -> score pitch at the timing map's expected onset (the project's existing policy)
- uncertain          -> left out
Notes the model heard that are not in the score (overtones, extra notes) are left unlabelled.

Validation is a set of whole students, so no student is in both splits.

    python scripts/finetune_from_sheets.py --sheets a.xlsx b.xlsx c.xlsx \
        --classes ~/Downloads/batch-1_upload/classes ~/Downloads/batch-2_upload/classes \
                  ~/Downloads/batch-3_upload/classes \
        --songs ~/Downloads/batch-1_upload/songs --out data/finetune_talentgum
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


def label(res: dict, ref) -> tuple[list[tuple[int, float, float, int]], float]:
    shift = int(res.get("transposition", {}).get("applied", 0))
    spb = 60.0 / (res.get("summary", {}).get("mean_bpm") or ref.bpm)
    notes, n_correct, n_ref = [], 0, 0
    for n in res["notes"]:
        r = n.get("ref_index")
        if r is None:
            continue  # an extra note: not in the score
        n_ref += 1
        st = n["status"]
        n_correct += st == "correct"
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
    # a re-struck key ends where it is struck again; overlapping same-pitch notes are ambiguous in MIDI
    notes.sort(key=lambda x: (x[0], x[1]))
    clean = []
    for i, (p, a, b, v) in enumerate(notes):
        if i + 1 < len(notes) and notes[i + 1][0] == p:
            b = min(b, notes[i + 1][1] - 0.01)
        if b - a >= 0.03:
            clean.append((p, a, b, v))
    return clean, (n_correct / n_ref if n_ref else 0.0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheets", nargs="+", type=Path, required=True)
    ap.add_argument("--classes", nargs="+", type=Path, required=True)
    ap.add_argument("--songs", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("data/finetune_talentgum"))
    ap.add_argument("--min-score", type=float, default=0.85)
    ap.add_argument("--min-correct", type=float, default=0.8)
    ap.add_argument("--val-fraction", type=float, default=0.15)
    ap.add_argument("--limit", type=int, default=0, help="Only the first N clips (for a timing test)")
    ap.add_argument("--rubric", type=Path, default=Path("data/rubrics/talentgum_beginner_v1.json"))
    ap.add_argument("--n-iter", type=int, default=20000)
    ap.add_argument("--max-lr", type=float, default=2e-5)
    args = ap.parse_args()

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

    clips = read_sheets(args.sheets, args.min_score)
    students = sorted({c["student"] for c in clips})
    rng = np.random.default_rng(0)
    val = set(rng.choice(students, max(1, round(len(students) * args.val_fraction)), replace=False).tolist())
    if args.limit:
        clips = clips[: args.limit]
    print(f"{len(clips)} clips from {len(students)} students; validation students: {sorted(val)}", flush=True)

    tr = get_transcriber("transkun")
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
        src = find_class(args.classes, c["student"], c["video"])
        if src is None or c["song"] not in refs:
            row["reason"] = "no_audio" if src is None else "no_song_file"
        else:
            wav = out / "clips" / f"{name}.wav"
            try:
                cut(src, c["start_s"], c["end_s"], wav)
                res = assess(refs[c["song"]], wav, rubric, tr).model_dump()
                if res["status"] != "completed" or not res["notes"]:
                    row["reason"] = res.get("error_code") or res["status"]
                else:
                    notes, frac = label(res, refs[c["song"]])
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
    with (out / "metadata.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    summary = {"kept": len(rows), "train": sum(r["split"] == "train" for r in rows),
               "validation": sum(r["split"] == "validation" for r in rows),
               "minutes": round(sum(float(r["duration"]) for r in rows) / 60, 1),
               "validation_students": sorted(val), "min_score": args.min_score, "min_correct": args.min_correct}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(summary)
    if args.limit or not summary["train"] or not summary["validation"]:
        return
    ft.build_pickles(out)
    ckpt = ft.init_checkpoint(out / "checkpoint.pt", args.n_iter, args.max_lr)
    print("Train on a GPU with:\n" + ft.train_command(out, ckpt, args.n_iter, args.max_lr))


if __name__ == "__main__":
    main()
