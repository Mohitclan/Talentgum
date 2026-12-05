"""Old vs fine-tuned Transkun on the validation students' clips (students the model never trained on).

For each clip: run the full assessment (beginner rubric, right hand) with each model, keep the mistake counts
and total score, save each model's transcription as MIDI, and score each transcription against the clip's
training label (onset within 50 ms, same pitch). Writes compare/clips.csv and compare/midi/.

    .venv/bin/python scripts/compare/compare_models.py
"""
import csv
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# working data (clips, teacher sheets, results) lives outside the repo: it holds children's recordings
ROOT = Path(os.environ.get("TALENTGUM_COMPARE_DIR", REPO.parent / "compare"))
sys.path.insert(0, str(REPO))

import pretty_midi  # noqa: E402

from ras.core.rubric import load_rubric  # noqa: E402
from ras.core.transcribe import get_transcriber  # noqa: E402
from ras.pipeline import assess  # noqa: E402

DATA = REPO / "data" / "finetune_talentgum"
SONGS = Path.home() / "Downloads" / "batch-1_upload" / "songs"
NEW_W = Path(os.environ.get("TALENTGUM_FT_WEIGHT",
                          REPO.parent / "gpu_results" / "talentgum_v2" / "transkun_talentgum.pt"))
RUBRIC = load_rubric(REPO / "data" / "rubrics" / "talentgum_beginner_v1.json")
KEYS = ("correct", "wrong_pitch", "wrong_octave", "missing", "extra")


def song_file(song: str) -> Path:
    for ext in (".mxl", ".mid"):
        if (SONGS / f"{song}{ext}").exists():
            return SONGS / f"{song}{ext}"
    raise FileNotFoundError(song)


def onset_f1(est, ref_midi: Path, tol=0.05):
    ref = sorted((n.start, n.pitch) for i in pretty_midi.PrettyMIDI(str(ref_midi)).instruments for n in i.notes)
    used, hit = set(), 0
    for on, p in sorted((n.onset, n.pitch) for n in est):
        for j, (ro, rp) in enumerate(ref):
            if j not in used and rp == p and abs(ro - on) <= tol:
                used.add(j)
                hit += 1
                break
    pr, rc = hit / max(len(est), 1), hit / max(len(ref), 1)
    return round(2 * pr * rc / (pr + rc), 3) if pr + rc else 0.0


class Keep:
    """Wraps a transcriber to keep its last transcription."""

    def __init__(self, inner):
        self.inner, self.name, self.sample_rate, self.last = inner, inner.name, inner.sample_rate, None

    def transcribe(self, a, sr):
        self.last = self.inner.transcribe(a, sr)
        return self.last


def main():
    clips = [r for r in csv.DictReader(open(DATA / "metadata.csv")) if r["split"] == "validation"]
    models = {"old": Keep(get_transcriber("transkun")), "new": Keep(get_transcriber("transkun", weight=str(NEW_W)))}
    (ROOT / "midi").mkdir(exist_ok=True)
    rows = []
    for i, c in enumerate(clips, 1):
        audio, label = DATA / c["audio_filename"], DATA / c["midi_filename"]
        row = {"clip": audio.name, "song": c["canonical_title"], "seconds": c["duration"]}
        for tag, tr in models.items():
            res = assess(song_file(c["canonical_title"]), audio, RUBRIC, tr)
            s = res.summary or {}
            for k in KEYS:
                row[f"{tag}_{k}"] = s.get(k)
            row[f"{tag}_score"] = res.scoring.get("total_score") if res.scoring else None
            row[f"{tag}_f1_vs_label"] = onset_f1(tr.last.notes, label) if tr.last else None
            if tr.last:
                pm = pretty_midi.PrettyMIDI()
                ins = pretty_midi.Instrument(program=0)
                ins.notes = [pretty_midi.Note(n.velocity, n.pitch, n.onset, n.offset) for n in tr.last.notes]
                pm.instruments.append(ins)
                pm.write(str(ROOT / "midi" / f"{audio.stem}.{tag}.mid"))
        diff = sum(abs((row[f"new_{k}"] or 0) - (row[f"old_{k}"] or 0)) for k in KEYS)
        row["disagreement"] = diff
        rows.append(row)
        print(f"[{i}/{len(clips)}] {audio.name}: extra {row['old_extra']}->{row['new_extra']}, "
              f"missing {row['old_missing']}->{row['new_missing']}, score {row['old_score']}->{row['new_score']}",
              flush=True)
    rows.sort(key=lambda r: -r["disagreement"])
    with open(ROOT / "clips.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print("written", ROOT / "clips.csv")


if __name__ == "__main__":
    main()
