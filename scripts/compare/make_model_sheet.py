"""Excel workbook: the models' 1-5 ratings in the teachers' sheet layout, plus the comparison with the teachers.

    .venv/bin/python scripts/compare/make_model_sheet.py
"""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import compare_teachers as ct  # noqa: E402
from openpyxl import Workbook  # noqa: E402
from openpyxl.comments import Comment  # noqa: E402
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side  # noqa: E402
from openpyxl.utils import get_column_letter as L  # noqa: E402

ROOT = ct.ROOT  # data folder, outside the repo

OUT = ROOT / "TalentGum_model_ratings_vs_teachers.xlsx"
ORDER = [("Mary had a little lamb", [(32, 1), (13, 2)]), ("Happy Birthday", [(32, 5), (2, 3)]),
         ("Twinkle Twinkle", [(33, 1), (2, 4)]), ("Believer", [(32, 10), (21, 8)]),
         ("Ode to Joy", [(2, 14), (33, 2)])]
# student names stay out of the repo: {"folder": "name"} in <data folder>/student_names.json
_names_file = ct.ROOT / "student_names.json"
_names = json.loads(_names_file.read_text()) if _names_file.exists() else {}
NAMES = {f: _names.get(str(f), f"Folder {f}") for _, clips in ORDER for f, _ in clips}
CRIT = [name for name, _ in ct.CRIT]
KEYS = [k for _, k in ct.CRIT]

F = "Arial"
BOLD = Font(name=F, bold=True)
NORMAL = Font(name=F)
BLUE = Font(name=F, color="0000FF")  # hardcoded model output (input)
GREEN = Font(name=F, color="008000")  # link to another sheet
HEAD_FILL = PatternFill("solid", fgColor="D9E2F3")
SONG_FILL = PatternFill("solid", fgColor="F2F2F2")
THIN = Border(*(Side(style="thin", color="BFBFBF"),) * 4)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def mmss(s: int) -> str:
    return f"{s // 60}:{s % 60:02d}"


def style_row(ws, r, n, font=NORMAL, fill=None):
    for c in range(1, n + 1):
        cell = ws.cell(r, c)
        if font is not NORMAL or cell.font.name != F:
            cell.font = font if font is not NORMAL else Font(name=F, color=cell.font.color, bold=cell.font.bold)
        cell.border = THIN
        if fill:
            cell.fill = fill


def main():
    ratings = ct.read_sheets(ROOT / "teacher_sheets")
    model = {}
    for r in csv.DictReader(open(ROOT / "teacher_vs_models.csv")):
        fv, start = r["clip"].split()
        f, v = map(int, fv.split("/"))
        model[(f, v)] = r
    clip_info = {(r["folder"], r["video"]): r for r in ratings}

    wb = Workbook()
    wb.remove(wb.active)

    # ---- model sheets, in the teachers' layout ----
    model_cells = {}  # (tag, folder, video) -> {key: exact-cell address}
    for tag, title in (("original", "Original model"), ("finetuned", "Fine-tuned model")):
        ws = wb.create_sheet(title)
        head = ["Student Name", "Folder", "File", "Start", "End", "Link"] + CRIT + [""] + \
               [f"{c} (exact)" for c in CRIT] + ["Notes the model heard"]
        for c, h in enumerate(head, 1):
            ws.cell(1, c, h)
        style_row(ws, 1, len(head), BOLD, HEAD_FILL)
        for c in range(1, len(head) + 1):
            ws.cell(1, c).alignment = CENTER
        ws["G1"].comment = Comment("Whole-number rating 1-5, like the teachers' sheets: the exact rating "
                                   "(columns N-S) rounded.", "Claude")
        ws["N1"].comment = Comment("Exact rating = 1 + 4 x (rubric criterion score 0-100 / 100). Rubric: "
                                   "talentgum_beginner_v1 (right hand). Model output, not a formula.", "Claude")
        r = 2
        for song, clips in ORDER:
            ws.cell(r, 3, song).font = BOLD
            style_row(ws, r, len(head), BOLD, SONG_FILL)
            r += 1
            for f, v in clips:
                info, m = clip_info[(f, v)], model[(f, v)]
                vals = [NAMES[f], f, v, mmss(info["start"]), mmss(info["end"]), f"{v}.mp4"]
                for c, val in enumerate(vals, 1):
                    ws.cell(r, c, val)
                cells = {}
                for i, k in enumerate(KEYS):
                    exact = ws.cell(r, 14 + i, round(float(m[f"{tag}_{k}"]), 2))
                    exact.font, exact.number_format = BLUE, "0.00"
                    cells[k] = f"'{title}'!{exact.coordinate}"
                    ws.cell(r, 7 + i, f"=ROUND({exact.coordinate},0)").number_format = "0"
                ws.cell(r, 20, m[f"{tag}_counts"].replace("ok", "correct"))
                style_row(ws, r, len(head))
                for c in range(2, 19):
                    ws.cell(r, c).alignment = CENTER
                model_cells[(tag, f, v)] = cells
                r += 1
        ws.cell(r + 1, 1, "Blue = model output (exact rating). Columns G-L round it to a whole number like the "
                           "teachers' scores. Scale: see the 'Scale' sheet.").font = Font(name=F, italic=True)
        widths = [14, 8, 6, 8, 8, 9] + [11] * 6 + [2] + [11] * 6 + [38]
        for c, w in enumerate(widths, 1):
            ws.column_dimensions[L(c)].width = w
        ws.row_dimensions[1].height = 32
        ws.freeze_panes = "G2"

    # ---- teachers' raw ratings ----
    tr = wb.create_sheet("Teacher ratings")
    head = ["Teacher", "Student Name", "Folder", "File", "Song", "Start", "End"] + CRIT
    for c, h in enumerate(head, 1):
        tr.cell(1, c, h)
    style_row(tr, 1, len(head), BOLD, HEAD_FILL)
    song_of = {fv: s for s, clips in ORDER for fv in clips}
    flat = [fv for _, cl in ORDER for fv in cl]
    rows = sorted(ratings, key=lambda x: (x["teacher"], flat.index((x["folder"], x["video"]))))
    for i, x in enumerate(rows, 2):
        vals = [x["teacher"], NAMES[x["folder"]], x["folder"], x["video"], song_of[(x["folder"], x["video"])],
                mmss(x["start"]), mmss(x["end"])] + [x[k] for k in KEYS]
        for c, val in enumerate(vals, 1):
            cell = tr.cell(i, c, val)
            if c > 7:
                cell.font, cell.number_format, cell.alignment = BLUE, "0", CENTER
        style_row(tr, i, len(head))
    n_tr = len(rows) + 1
    tr.cell(n_tr + 2, 1, "Source: the teachers' Google Sheets shared by the user, values as given.").font = \
        Font(name=F, italic=True)
    for c, w in enumerate([12, 13, 8, 6, 22, 8, 8] + [11] * 6, 1):
        tr.column_dimensions[L(c)].width = w
    tr.row_dimensions[1].height = 32
    for c in range(1, len(head) + 1):
        tr.cell(1, c).alignment = CENTER
    tr.freeze_panes = "A2"

    # ---- comparison: one row per clip and criterion ----
    cp = wb.create_sheet("Comparison")
    head = ["Song", "Student Name", "Folder", "File", "Criterion", "Teacher average", "Teacher lowest",
            "Teacher highest", "Original model", "Fine-tuned model", "Original gap", "Fine-tuned gap",
            "Closer to teachers"]
    for c, h in enumerate(head, 1):
        cp.cell(1, c, h)
    style_row(cp, 1, len(head), BOLD, HEAD_FILL)
    rng = lambda col: f"'Teacher ratings'!${col}$2:${col}${n_tr}"  # noqa: E731
    r = 2
    for song, clips in ORDER:
        for f, v in clips:
            for i, (name, k) in enumerate(zip(CRIT, KEYS)):
                col = L(8 + i)  # criterion column in Teacher ratings
                crit_rng = rng(col)
                cond = f"{rng('C')},C{r},{rng('D')},D{r}"
                vals = [song, NAMES[f], f, v, name,
                        f"=AVERAGEIFS({crit_rng},{cond})",
                        f"=_xlfn.MINIFS({crit_rng},{cond})",
                        f"=_xlfn.MAXIFS({crit_rng},{cond})",
                        "=" + model_cells[("original", f, v)][k], "=" + model_cells[("finetuned", f, v)][k],
                        f"=ABS(I{r}-F{r})", f"=ABS(J{r}-F{r})",
                        f'=IF(ABS(K{r}-L{r})<0.05,"Same",IF(K{r}<L{r},"Original","Fine-tuned"))']
                for c, val in enumerate(vals, 1):
                    cell = cp.cell(r, c, val)
                    if 6 <= c <= 12:
                        cell.number_format = "0.00" if c != 7 and c != 8 else "0"
                        cell.alignment = CENTER
                    if c in (9, 10):
                        cell.font = GREEN
                style_row(cp, r, len(head))
                if i == 0:
                    for c in range(1, len(head) + 1):
                        cp.cell(r, c).border = Border(top=Side(style="medium", color="808080"),
                                                      left=THIN.left, right=THIN.right, bottom=THIN.bottom)
                r += 1
    last = r - 1
    cp.cell(last + 2, 1, "Gap = how far the model's rating is from the teacher average on the 1-5 scale (lower is "
                         "closer). Green = linked from the model sheets.").font = Font(name=F, italic=True)
    for c, w in enumerate([22, 13, 8, 6, 16, 11, 10, 10, 11, 11, 11, 11, 14], 1):
        cp.column_dimensions[L(c)].width = w
    cp.row_dimensions[1].height = 32
    for c in range(1, len(head) + 1):
        cp.cell(1, c).alignment = CENTER
    cp.freeze_panes = "F2"
    cp.auto_filter.ref = f"A1:M{last}"

    # ---- summary ----
    sm = wb.create_sheet("Summary", 0)
    sm["A1"] = "Model ratings vs teacher ratings (10 clips, 5 teachers)"
    sm["A1"].font = Font(name=F, bold=True, size=14)
    sm["A2"] = ("Average gap from the teacher average, on the teachers' 1-5 scale. Lower = closer to the teachers. "
                "'One teacher vs the other four' is normal human disagreement, for scale.")
    sm["A2"].font = Font(name=F, italic=True)
    head = ["Criterion", "One teacher vs the other four", "Original model gap", "Fine-tuned model gap",
            "Original model bias", "Fine-tuned model bias", "Closer to teachers"]
    for c, h in enumerate(head, 1):
        sm.cell(4, c, h)
    style_row(sm, 4, len(head), BOLD, HEAD_FILL)
    for c in range(1, len(head) + 1):
        sm.cell(4, c).alignment = CENTER
    sm.row_dimensions[4].height = 32
    human = {}
    for name, k in ct.CRIT:  # leave-one-out teacher disagreement, computed here (needs per-teacher loops)
        import statistics as st
        h = []
        for _, clips in ORDER:
            for f, v in clips:
                mine = [x for x in ratings if (x["folder"], x["video"]) == (f, v)]
                h += [abs(x[k] - st.mean(y[k] for y in mine if y is not x)) for x in mine]
        human[k] = round(st.mean(h), 2)
    crng = lambda col: f"Comparison!${col}$2:${col}${last}"  # noqa: E731
    for i, (name, k) in enumerate(ct.CRIT):
        r = 5 + i
        vals = [name, human[k], f'=AVERAGEIFS({crng("K")},{crng("E")},A{r})',
                f'=AVERAGEIFS({crng("L")},{crng("E")},A{r})',
                f'=SUMPRODUCT(({crng("E")}=A{r})*({crng("I")}-{crng("F")}))/COUNTIF({crng("E")},A{r})',
                f'=SUMPRODUCT(({crng("E")}=A{r})*({crng("J")}-{crng("F")}))/COUNTIF({crng("E")},A{r})',
                f'=IF(ABS(C{r}-D{r})<0.05,"Same",IF(C{r}<D{r},"Original","Fine-tuned"))']
        for c, val in enumerate(vals, 1):
            cell = sm.cell(r, c, val)
            if 2 <= c <= 6:
                cell.number_format = "0.00" if c < 5 else "+0.00;-0.00;0.00"
                cell.alignment = CENTER
        sm.cell(r, 2).font = BLUE
        sm.cell(r, 2).comment = Comment("Hardcoded: average distance of each teacher's rating from the mean of the "
                                        "other four, computed in Python from 'Teacher ratings'.", "Claude")
        style_row(sm, r, len(head))
    r = 11
    vals = ["All 6 criteria", "=AVERAGE(B5:B10)", f'=AVERAGE({crng("K")})', f'=AVERAGE({crng("L")})',
            f'=AVERAGE({crng("I")})-AVERAGE({crng("F")})', f'=AVERAGE({crng("J")})-AVERAGE({crng("F")})',
            '=IF(ABS(C11-D11)<0.05,"Same",IF(C11<D11,"Original","Fine-tuned"))']
    for c, val in enumerate(vals, 1):
        cell = sm.cell(r, c, val)
        if 2 <= c <= 6:
            cell.number_format = "0.00" if c < 5 else "+0.00;-0.00;0.00"
            cell.alignment = CENTER
    style_row(sm, r, len(head), BOLD, SONG_FILL)
    notes = [
        "How to read it",
        "Bias: + means the model rates higher (more generous) than the teachers, - means lower.",
        "Model ratings come from the beginner rubric (right hand): criterion score 0-100 mapped to 1 + 4 x score/100.",
        "Teacher scores are used as given. One teacher's missed/extra scores look reversed (1 where others gave "
        "4-5); flipped, the overall gaps are 0.72 (teachers), 0.80 (original), 0.95 (fine-tuned).",
        "Only 10 clips, rated mostly 4-5: a sanity check, not proof.",
        "Fine-tuned model = the 5 Dec 2026 run (runs/talentgum, best step 13000). It also failed the synthetic test "
        "(onset F1 0.48 vs 0.97): do not deploy it.",
    ]
    for i, t in enumerate(notes):
        cell = sm.cell(13 + i, 1, t)
        cell.font = BOLD if i == 0 else NORMAL
    for c, w in enumerate([18, 16, 14, 14, 14, 14, 14], 1):
        sm.column_dimensions[L(c)].width = w

    # ---- scale ----
    sc = wb.create_sheet("Scale")
    rows = [("Parameter", 1, 2, 3, 4, 5),
            ("Meaning", 0.2, 0.4, 0.6, 0.8, 1.0),
            ("Correct notes", "Almost none", "Few", "About half", "Most", "All"),
            ("Incorrect notes", "Wrong throughout", "Many wrong", "Several wrong", "1-3 wrong", "None wrong"),
            ("Missed notes", "Wrong throughout", "Many wrong", "Several wrong", "1-3 wrong", "None wrong"),
            ("Extra notes", "Wrong throughout", "Many wrong", "Several wrong", "1-3 wrong", "None wrong"),
            ("Note order", "Scrambled", "Many out of order", "Some swaps", "One slip", "Exact order"),
            ("Tempo", "No steady beat", "Very uneven", "Off but followable", "Slight drift",
             "Steady, near perfect BPM")]
    for i, row in enumerate(rows, 1):
        for c, val in enumerate(row, 1):
            cell = sc.cell(i, c, val)
            cell.font = BOLD if i == 1 or c == 1 else NORMAL
            cell.border, cell.alignment = THIN, CENTER
            if i == 1:
                cell.fill = HEAD_FILL
    sc.cell(10, 1, "The teachers' scale, copied from their sheets' Description tab. The model's rubric score "
                   "(0-100) maps onto it as 1 + 4 x score/100.").font = Font(name=F, italic=True)
    for c, w in enumerate([16, 17, 17, 17, 14, 22], 1):
        sc.column_dimensions[L(c)].width = w

    wb.save(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
