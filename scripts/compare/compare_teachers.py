"""Teacher ratings (average of the teachers) vs the original and the fine-tuned Transkun, on the rated clips.

Teachers rated each clip 1-5 on six criteria. The beginner rubric scores the same six criteria 0-100; that is
mapped to the teachers' scale as 1 + 4 * score / 100 (0 -> 1, 100 -> 5), kept unrounded.

    .venv/bin/python scripts/compare/compare_teachers.py <folder with the teachers' sheet .xlsx exports>

Data folder: $TALENTGUM_COMPARE_DIR (default ../compare, outside the repo). Fine-tuned weights:
$TALENTGUM_FT_WEIGHT (default ../gpu_results/talentgum_v2/transkun_talentgum.pt).
"""
import csv
import datetime as dt
import os
import statistics as st
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# working data (clips, teacher sheets, results) lives outside the repo: it holds children's recordings
ROOT = Path(os.environ.get("TALENTGUM_COMPARE_DIR", REPO.parent / "compare"))
sys.path.insert(0, str(REPO))

import openpyxl  # noqa: E402

from ras.core.rubric import load_rubric  # noqa: E402
from ras.core.transcribe import get_transcriber  # noqa: E402
from ras.pipeline import assess  # noqa: E402

CRIT = [("Correct notes", "correct_notes"), ("Incorrect notes", "incorrect_notes"), ("Missed notes", "missed_notes"),
        ("Extra notes", "extra_notes"), ("Note order", "note_order"), ("Tempo", "tempo")]
SONG = {"marry had a little lamb": "mary", "happy birthday": "happy_birthday", "twinkle twinkle": "twinkle",
        "beliver": "believer", "believer": "believer", "ode to joy": "ode_to_joy"}
SONGS = Path.home() / "Downloads" / "batch-1_upload" / "songs"
CLASSES = sorted((Path.home() / "Downloads").glob("batch-*_upload/classes"))
NEW_W = Path(os.environ.get("TALENTGUM_FT_WEIGHT",
                          REPO.parent / "gpu_results" / "talentgum_v2" / "transkun_talentgum.pt"))
RUBRIC = load_rubric(REPO / "data" / "rubrics" / "talentgum_beginner_v1.json")
PAD_S = 1.0


def mmss(v) -> float:
    """Sheets shows mm:ss as hh:mm:00, so the 'hours' are minutes and the 'minutes' are seconds."""
    if isinstance(v, dt.timedelta):
        s = int(v.total_seconds())
        return (s // 3600) * 60 + (s % 3600) // 60
    if isinstance(v, dt.time):
        return v.hour * 60 + v.minute
    if isinstance(v, dt.datetime):
        return v.hour * 60 + v.minute
    m, s = str(v).split(":")[:2]
    return int(m) * 60 + int(s)


def read_sheets(folder: Path) -> list[dict]:
    rows = []
    for f in sorted(folder.glob("*.xlsx")):
        wb = openpyxl.load_workbook(f, data_only=True)
        ws = wb.worksheets[0]
        teacher = ws.title
        it = ws.iter_rows(values_only=True)
        head = []
        while "Folder" not in head:  # some sheets have an instruction row above the header
            head = [str(h).strip() if h else "" for h in next(it)]
        song = None
        for r in it:
            d = dict(zip(head, r))
            if d.get("Folder") is None and isinstance(d.get("File"), str):
                song = SONG[d["File"].strip().lower()]
                continue
            if d.get("Folder") is None or d.get("Correct notes") is None:
                continue
            rows.append({"teacher": teacher, "folder": int(d["Folder"]), "video": int(d["File"]), "song": song,
                         "start": mmss(d["Start"]), "end": mmss(d["End"]),
                         **{k: float(d[name]) for name, k in CRIT}})
    return rows


def class_file(folder: int, video: int) -> Path:
    for root in CLASSES:
        for d in root.glob(f"{folder})*"):
            for ext in (".m4a", ".mp4"):
                if (d / f"{video}{ext}").exists():
                    return d / f"{video}{ext}"
    raise FileNotFoundError(f"{folder}/{video}")


def song_file(song: str) -> Path:
    return next(p for p in (SONGS / f"{song}.mxl", SONGS / f"{song}.mid") if p.exists())


def to5(score):
    return None if score is None else 1 + 4 * float(score) / 100


def mean(xs):
    xs = [x for x in xs if x is not None]
    return st.mean(xs) if xs else None


def main():
    ratings = read_sheets(Path(sys.argv[1]))
    teachers = sorted({r["teacher"] for r in ratings})
    clips = sorted({(r["folder"], r["video"], r["start"], r["end"], r["song"]) for r in ratings})
    print(f"{len(teachers)} teachers ({', '.join(teachers)}), {len(clips)} clips", flush=True)
    models = {"original": get_transcriber("transkun"), "finetuned": get_transcriber("transkun", weight=str(NEW_W))}
    (ROOT / "teacher_clips").mkdir(exist_ok=True)
    out = []
    for folder, video, start, end, song in clips:
        wav = ROOT / "teacher_clips" / f"{folder}_{video}_{start}_{song}.wav"
        if not wav.exists():
            s = max(0, start - PAD_S)
            subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-ss", f"{s:.2f}", "-t",
                            f"{end + PAD_S - s:.2f}", "-i", str(class_file(folder, video)), "-ac", "1", "-ar",
                            "44100", str(wav)], check=True)
        mine = [r for r in ratings if (r["folder"], r["video"], r["start"]) == (folder, video, start)]
        row = {"clip": f"{folder}/{video} {start // 60}:{start % 60:02d}", "song": song}
        for tag, tr in models.items():
            res = assess(song_file(song), wav, RUBRIC, tr)
            crit = (res.scoring or {}).get("criteria", {})
            for _, k in CRIT:
                row[f"{tag}_{k}"] = to5(crit.get(k, {}).get("score"))
            s = res.summary or {}
            row[f"{tag}_counts"] = (f"ok {s.get('correct')} wrong {s.get('wrong_pitch')} miss {s.get('missing')} "
                                    f"extra {s.get('extra')}")
        for _, k in CRIT:
            vals = [r[k] for r in mine]
            row[f"teacher_{k}"] = st.mean(vals)
            row[f"teacher_sd_{k}"] = st.pstdev(vals)
        out.append(row)
        print(row["clip"], song, "| teachers", [round(row[f"teacher_{k}"], 1) for _, k in CRIT],
              "| original", [None if row[f"original_{k}"] is None else round(row[f"original_{k}"], 1) for _, k in CRIT],
              "| fine-tuned",
              [None if row[f"finetuned_{k}"] is None else round(row[f"finetuned_{k}"], 1) for _, k in CRIT],
              flush=True)

    with open(ROOT / "teacher_vs_models.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)

    # deviation from the teacher average, per criterion; and how far one teacher is from the others (human baseline)
    lines = ["criterion,teacher_vs_teacher_mae,original_mae,finetuned_mae,original_bias,finetuned_bias,n"]
    for name, k in CRIT:
        pairs = [(r[f"teacher_{k}"], r[f"original_{k}"], r[f"finetuned_{k}"]) for r in out]
        o = [abs(b - a) for a, b, _ in pairs if b is not None]
        n_ = [abs(c - a) for a, _, c in pairs if c is not None]
        ob = [b - a for a, b, _ in pairs if b is not None]
        nb = [c - a for a, _, c in pairs if c is not None]
        hum = []
        for folder, video, start, end, song in clips:
            mine = [r for r in ratings if (r["folder"], r["video"], r["start"]) == (folder, video, start)]
            for r in mine:
                others = [x[k] for x in mine if x is not r]
                hum.append(abs(r[k] - st.mean(others)))
        lines.append(f"{name},{mean(hum):.2f},{mean(o):.2f},{mean(n_):.2f},{mean(ob):+.2f},{mean(nb):+.2f},{len(o)}")
    (ROOT / "teacher_vs_models_summary.csv").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
