"""The original model on the teacher-rated clips with rubric v1 and v2 (teacher-style counting, steadiness tempo)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import compare_teachers as ct

from ras.core.rubric import load_rubric
from ras.core.transcribe import get_transcriber
from ras.pipeline import assess

tr = get_transcriber("transkun")
rubrics = {v: load_rubric(ct.REPO / "data" / "rubrics" / f"talentgum_beginner_{v}.json") for v in ("v1", "v2")}
R = ct.read_sheets(ct.Path(sys.argv[1]))
out = []
for f, v, start, song in sorted({(r["folder"], r["video"], r["start"], r["song"]) for r in R}):
    wav = next((ct.ROOT / "teacher_clips").glob(f"{f}_{v}_{start}_*.wav"))
    row = {"folder": f, "video": v, "song": song}
    for name, rb in rubrics.items():
        res = assess(ct.song_file(song), wav, rb, tr)
        crit = (res.scoring or {}).get("criteria", {})
        row[name] = {"ratings": {k: ct.to5(crit.get(k, {}).get("score")) for _, k in ct.CRIT},
                     "summary": {k: res.summary.get(k) for k in ("correct", "wrong_pitch", "missing", "uncertain",
                                                                 "extra",
                                                                 "replayed", "paired_late", "before_start",
                                                                 "missing_in_dropouts")},
                     "confidence": res.confidence["value"], "needs_review": res.confidence["needs_review"],
                     "reasons": res.confidence["reasons"]}
    out.append(row)
    print(f, v, song, "v1", row["v1"]["summary"], "| v2", row["v2"]["summary"], row["v2"]["needs_review"], flush=True)
(ct.ROOT / "scores_v2.json").write_text(json.dumps(out, indent=1))
