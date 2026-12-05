"""Workbook: teacher average vs fine-tune v2 and the original model, on the rated clips.

    .venv/bin/python scripts/compare/make_v2_sheet.py [teacher to leave out ...]

Reads <data folder>/scores_ft_v2.json from compare_v2_weights.py; writes the .xlsx to the data folder.
"""
import json
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import compare_teachers as ct  # noqa: E402
from openpyxl import Workbook  # noqa: E402
from openpyxl.comments import Comment  # noqa: E402
from openpyxl.formatting.rule import CellIsRule  # noqa: E402
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side  # noqa: E402
from openpyxl.utils import get_column_letter as L  # noqa: E402

ROOT = ct.ROOT  # data folder, outside the repo
from make_model_sheet import NAMES, ORDER  # noqa: E402

OUT = ROOT / "TalentGum_teachers_vs_finetune_v2.xlsx"
CRIT = [n for n, _ in ct.CRIT]
KEYS = [k for _, k in ct.CRIT]
F = "Arial"
BOLD, NORMAL = Font(name=F, bold=True), Font(name=F)
BLUE, GREEN = Font(name=F, color="0000FF"), Font(name=F, color="008000")
HEAD = PatternFill("solid", fgColor="D9E2F3")
GREY = PatternFill("solid", fgColor="F2F2F2")
T_FILL, V2_FILL, O_FILL = (PatternFill("solid", fgColor=c) for c in ("E2EFDA", "FFF2CC", "EDEDED"))
THIN = Border(*(Side(style="thin", color="BFBFBF"),) * 4)
C = Alignment(horizontal="center", vertical="center", wrap_text=True)
RED_F, YEL_F = PatternFill("solid", fgColor="F8CBAD"), PatternFill("solid", fgColor="FFE699")


def box(ws, r, c1, c2, font=None, fill=None, fmt=None):
    for c in range(c1, c2 + 1):
        x = ws.cell(r, c)
        x.border = THIN
        if font:
            x.font = font
        elif x.font.name != F:
            x.font = Font(name=F, color=x.font.color, bold=x.font.bold)
        if fill:
            x.fill = fill
        if fmt:
            x.number_format = fmt


def main():
    leave_out = {t.lower() for t in sys.argv[1:]}
    ratings = [r for r in ct.read_sheets(ROOT / "teacher_sheets") if r["teacher"].lower() not in leave_out]
    teachers = sorted({r["teacher"] for r in ratings})
    scores = {tuple(map(int, s["clip"].split("/"))): s for s in json.loads((ROOT / "scores_ft_v2.json").read_text())}
    wb = Workbook()
    wb.remove(wb.active)

    # ---- teacher ratings (raw) ----
    tr = wb.create_sheet("Teacher ratings")
    head = ["Teacher", "Student Name", "Folder", "File", "Song"] + CRIT
    for c, h in enumerate(head, 1):
        tr.cell(1, c, h).alignment = C
    box(tr, 1, 1, len(head), BOLD, HEAD)
    song_of = {fv: s for s, cl in ORDER for fv in cl}
    flat = [fv for _, cl in ORDER for fv in cl]
    rows = sorted(ratings, key=lambda x: (x["teacher"], flat.index((x["folder"], x["video"]))))
    for i, x in enumerate(rows, 2):
        for c, val in enumerate([x["teacher"], NAMES[x["folder"]], x["folder"], x["video"],
                                 song_of[(x["folder"], x["video"])]] + [x[k] for k in KEYS], 1):
            cell = tr.cell(i, c, val)
            if c > 5:
                cell.font, cell.number_format, cell.alignment = BLUE, "0", C
        box(tr, i, 1, len(head))
    n_tr = len(rows) + 1
    tr.cell(n_tr + 2, 1, f"Source: the teachers' Google Sheets ({', '.join(teachers)}), values as given."
                         + (f" Left out: {len(leave_out)} teacher(s) whose scores ran 1-2 points lower on "
                            "almost everything." if leave_out else "")).font = Font(name=F, italic=True)
    for c, w in enumerate([12, 13, 8, 6, 22] + [11] * 6, 1):
        tr.column_dimensions[L(c)].width = w
    tr.row_dimensions[1].height = 32
    tr.freeze_panes = "A2"

    # ---- student ratings: teacher avg | fine-tune v2 | original | gaps ----
    ws = wb.create_sheet("Student ratings", 0)
    ws["A1"] = "Teachers vs fine-tuned model v2: rating per student on the 6 criteria (1-5)"
    ws["A1"].font = Font(name=F, bold=True, size=14)
    ws["A2"] = (f"Teacher average = mean of {len(teachers)} teachers. Both models scored with the beginner rubric "
                "v2 (teacher-style counting, steadiness tempo). Gap = model - teacher average.")
    ws["A2"].font = Font(name=F, italic=True)
    g = [("Teacher average", T_FILL, 5), ("Fine-tuned v2", V2_FILL, 11), ("Original model", O_FILL, 17),
         ("Gap: fine-tuned v2 - teachers", V2_FILL, 23), ("Gap: original - teachers", O_FILL, 29)]
    for title, fill, col in g:
        ws.merge_cells(start_row=4, start_column=col, end_row=4, end_column=col + 5)
        ws.cell(4, col, title).alignment = C
        box(ws, 4, col, col + 5, BOLD, fill)
    head = ["Song", "Student Name", "Folder", "File"] + CRIT * 5 + ["Fine-tuned v2 heard", "Needs teacher review"]
    for c, h in enumerate(head, 1):
        ws.cell(5, c, h).alignment = C
    box(ws, 5, 1, len(head), BOLD, HEAD)
    ws.row_dimensions[5].height = 32
    rng = lambda col: f"'Teacher ratings'!${col}$2:${col}${n_tr}"  # noqa: E731
    r, first = 6, 6
    for song, clips in ORDER:
        for f, v in clips:
            s = scores[(f, v)]
            for c, val in enumerate([song, NAMES[f], f, v], 1):
                ws.cell(r, c, val)
            for i, k in enumerate(KEYS):
                tcol = L(6 + i)
                ws.cell(r, 5 + i, f"=AVERAGEIFS({rng(tcol)},{rng('C')},$C{r},{rng('D')},$D{r})")
                ws.cell(r, 11 + i, round(s["ft_v2_v2"]["ratings"][k], 2)).font = BLUE
                ws.cell(r, 17 + i, round(s["original_v2"]["ratings"][k], 2)).font = BLUE
                ws.cell(r, 23 + i, f"={L(11 + i)}{r}-{L(5 + i)}{r}")
                ws.cell(r, 29 + i, f"={L(17 + i)}{r}-{L(5 + i)}{r}")
            sm = s["ft_v2_v2"]["summary"]
            ws.cell(r, 35, f"correct {sm['correct']}, wrong {sm['wrong_pitch']}, missed {sm['missing']}"
                           f"{', unsure ' + str(sm['uncertain']) if sm['uncertain'] else ''}, extra {sm['extra']}")
            ws.cell(r, 36, "Yes" if s["ft_v2_v2"]["review"] else "No")
            box(ws, r, 1, len(head))
            for c in range(3, 35):
                ws.cell(r, c).alignment = C
                ws.cell(r, c).number_format = "+0.00;-0.00;0.00" if c >= 23 else "0.00"
            ws.cell(r, 36).alignment = C
            r += 1
    last = r - 1
    for col in (23, 29):
        ref = f"{L(col)}{first}:{L(col + 5)}{last}"
        ws.conditional_formatting.add(ref, CellIsRule(operator="notBetween", formula=["-1", "1"], fill=RED_F))
        ws.conditional_formatting.add(ref, CellIsRule(operator="notBetween", formula=["-0.5", "0.5"], fill=YEL_F))
    # average gap and bias rows
    for rr, label, fn in ((last + 1, "Average gap (size)", "abs"), (last + 2, "Bias (+ model higher)", "bias")):
        ws.cell(rr, 1, label)
        for col in range(23, 35):
            ref = f"{L(col)}{first}:{L(col)}{last}"
            ws.cell(rr, col, f"=SUMPRODUCT(ABS({ref}))/COUNT({ref})" if fn == "abs" else f"=AVERAGE({ref})")
        box(ws, rr, 1, len(head), BOLD, GREY, "+0.00;-0.00;0.00" if fn == "bias" else "0.00")
        for col in range(23, 35):
            ws.cell(rr, col).alignment = C
            ws.cell(rr, col).number_format = "+0.00;-0.00;0.00" if fn == "bias" else "0.00"
    ws.cell(last + 4, 1, "Blue = model output (1 + 4 x rubric score/100). Gap colours: yellow = more than 0.5 "
                         "from the teachers, red = more than 1.").font = Font(name=F, italic=True)
    for c, w in enumerate([20, 12, 7, 6] + [10] * 30 + [40, 12], 1):
        ws.column_dimensions[L(c)].width = w
    ws.freeze_panes = "E6"

    # ---- summary ----
    sm = wb.create_sheet("Summary", 0)
    sm["A1"] = f"Teachers vs fine-tuned model v2 ({len(scores)} clips, {len(teachers)} teachers)"
    sm["A1"].font = Font(name=F, bold=True, size=14)
    sm["A2"] = ("Average gap from the teacher average on the 1-5 scale; lower = closer. 'One teacher vs the "
                "others' is normal human disagreement, for scale.")
    sm["A2"].font = Font(name=F, italic=True)
    head = ["Criterion", "One teacher vs the others", "Fine-tuned v2 gap", "Original gap",
            "Fine-tuned v2 bias", "Original bias", "Closer to teachers"]
    for c, h in enumerate(head, 1):
        sm.cell(4, c, h).alignment = C
    box(sm, 4, 1, len(head), BOLD, HEAD)
    sm.row_dimensions[4].height = 32
    for i, (name, k) in enumerate(ct.CRIT):
        h = []
        for _, cl in ORDER:
            for f, v in cl:
                mine = [x for x in ratings if (x["folder"], x["video"]) == (f, v)]
                h += [abs(x[k] - st.mean(y[k] for y in mine if y is not x)) for x in mine]
        rr = 5 + i
        sr = lambda col: f"'Student ratings'!{L(col + i)}${last + 1}"  # noqa: E731
        sb = lambda col: f"'Student ratings'!{L(col + i)}${last + 2}"  # noqa: E731
        vals = [name, round(st.mean(h), 2), "=" + sr(23), "=" + sr(29), "=" + sb(23), "=" + sb(29),
                f'=IF(ABS(C{rr}-D{rr})<0.05,"Same",IF(C{rr}<D{rr},"Fine-tuned v2","Original"))']
        for c, val in enumerate(vals, 1):
            cell = sm.cell(rr, c, val)
            if 2 <= c <= 6:
                cell.number_format = "0.00" if c < 5 else "+0.00;-0.00;0.00"
                cell.alignment = C
                cell.font = GREEN if c > 2 else BLUE
        sm.cell(rr, 2).comment = Comment("Hardcoded: average distance of each teacher's rating from the mean of "
                                         "the others, computed in Python from 'Teacher ratings'.", "Claude")
        box(sm, rr, 1, len(head))
    vals = ["All 6 criteria", "=AVERAGE(B5:B10)", "=AVERAGE(C5:C10)", "=AVERAGE(D5:D10)", "=AVERAGE(E5:E10)",
            "=AVERAGE(F5:F10)", '=IF(ABS(C11-D11)<0.05,"Same",IF(C11<D11,"Fine-tuned v2","Original"))']
    for c, val in enumerate(vals, 1):
        cell = sm.cell(11, c, val)
        if 2 <= c <= 6:
            cell.number_format = "0.00" if c < 5 else "+0.00;-0.00;0.00"
            cell.alignment = C
    box(sm, 11, 1, len(head), BOLD, GREY)
    for c in range(2, 7):
        sm.cell(11, c).number_format = "0.00" if c < 5 else "+0.00;-0.00;0.00"
    notes = [
        "How to read it",
        "Fine-tuned v2 = 5 Dec 2026 retrain (labels of every heard note + synthetic songs, 6000 steps, best step "
        "4000). Synthetic-mistakes test: onset F1 0.997 vs 0.970 original; mistake detection F1 0.92 vs 0.81.",
        "Both models use the beginner rubric v2 (teacher-style counting, steadiness tempo). Rubric v2 was tuned on "
        "these same 10 clips, so the gaps are in-sample.",
        "Bias: + = model rates higher than the teachers, - = lower.",
        "Only 10 clips, rated mostly 4-5 by the teachers: a sanity check, not proof.",
    ]
    for i, t in enumerate(notes):
        sm.cell(13 + i, 1, t).font = BOLD if i == 0 else NORMAL
    for c, w in enumerate([18, 16, 14, 14, 14, 14, 16], 1):
        sm.column_dimensions[L(c)].width = w
    wb.save(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
