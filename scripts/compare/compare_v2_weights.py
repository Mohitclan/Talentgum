"""Original vs fine-tuned weights on the teacher-rated clips, rubric v1 and v2.

    .venv/bin/python scripts/compare/compare_v2_weights.py <teacher sheets folder> [teacher to leave out ...]
"""
import json
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import compare_teachers as ct

from ras.core.rubric import load_rubric
from ras.core.transcribe import get_transcriber
from ras.pipeline import assess

W = ct.NEW_W
models = {"original": get_transcriber("transkun"), "ft_v2": get_transcriber("transkun", weight=str(W))}
rubrics = {v: load_rubric(ct.REPO / "data" / "rubrics" / f"talentgum_beginner_{v}.json") for v in ("v1", "v2")}
LEAVE_OUT = {t.lower() for t in sys.argv[2:]}
R = [r for r in ct.read_sheets(ct.Path(sys.argv[1])) if r["teacher"].lower() not in LEAVE_OUT]
print("teachers:", sorted({r["teacher"] for r in R}), flush=True)
K = [k for _, k in ct.CRIT]
out = []
for f, v, start, song in sorted({(r["folder"], r["video"], r["start"], r["song"]) for r in R}):
    wav = next((ct.ROOT / "teacher_clips").glob(f"{f}_{v}_{start}_*.wav"))
    mine = [r for r in R if (r["folder"], r["video"], r["start"]) == (f, v, start)]
    row = {"clip": f"{f}/{v}", "song": song, "teacher": {k: st.mean(r[k] for r in mine) for k in K}}
    for m, tr in models.items():
        for rv, rb in rubrics.items():
            res = assess(ct.song_file(song), wav, rb, tr)
            crit = (res.scoring or {}).get("criteria", {})
            row[f"{m}_{rv}"] = {"ratings": {k: ct.to5(crit.get(k, {}).get("score")) for k in K},
                                "summary": {k: res.summary.get(k) for k in ("correct", "wrong_pitch", "missing",
                                                                            "uncertain", "extra")},
                                "review": res.confidence["needs_review"]}
    out.append(row)
    print(row["clip"], song, {m: row[m]["summary"] for m in ("original_v2", "ft_v2_v2")}, flush=True)
(ct.ROOT / "scores_ft_v2.json").write_text(json.dumps(out, indent=1))
print(f"\nMAE vs teacher average ({len({r['teacher'] for r in R})} teachers), 1-5 scale")
print(f"{'criterion':16}" + "".join(f"{c:>14}" for c in ("orig+rub_v1", "ftv2+rub_v1", "orig+rub_v2", "ftv2+rub_v2")))
tot = {c: [] for c in ("original_v1", "ft_v2_v1", "original_v2", "ft_v2_v2")}
for k in K:
    cells = []
    for c in tot:
        d = [abs(r[c]["ratings"][k] - r["teacher"][k]) for r in out if r[c]["ratings"][k] is not None]
        tot[c] += d
        cells.append(st.mean(d))
    print(f"{k:16}" + "".join(f"{x:14.2f}" for x in cells))
print(f"{'overall':16}" + "".join(f"{st.mean(v):14.2f}" for v in tot.values()))
