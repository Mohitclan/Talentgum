"""Timing metrics of the original model's assessment on the teacher-rated clips, for fitting the tempo score."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import compare_teachers as ct

from ras.core.transcribe import get_transcriber
from ras.pipeline import assess

R = ct.read_sheets(ct.Path(sys.argv[1]))
clips = sorted({(r["folder"], r["video"], r["start"], r["song"]) for r in R})
tr = get_transcriber("transkun")
out = []
for f, v, start, song in clips:
    wav = next((ct.ROOT / "teacher_clips").glob(f"{f}_{v}_{start}_*.wav"))
    res = assess(ct.song_file(song), wav, ct.RUBRIC, tr)
    crit = {k: {"metric": c["metric"], "value": c["value"], "score": c["score"]}
            for k, c in (res.scoring or {}).get("criteria", {}).items()}
    s = res.summary or {}
    out.append({"folder": f, "video": v, "song": song, "criteria": crit,
                "summary": {k: s.get(k) for k in ("mean_bpm", "pause_count", "onset_dev_median_abs_ms",
                                                  "score_notes")}})
    print(f, v, song, {k: crit.get(k, {}).get("value") for k in
          ("tempo", "tempo_consistency", "rhythm_accuracy", "onset_timing", "timing_deviation", "unintended_pauses",
           "fluency")},
          s.get("mean_bpm"), flush=True)
Path(ct.ROOT / "tempo_signals.json").write_text(json.dumps(out, indent=1, default=str))
