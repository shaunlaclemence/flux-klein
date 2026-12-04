"""Build the dev pool stats workbook from EME Persons Dataset V2.

    uv run --with openpyxl python dataset/make_dev_stats.py [V2.xlsx] [--out "dataset/EME Dev Stats.xlsx"]

Data      one row per dev still, copied as values from V2's Dev pool sheet: the person (gender, age band, ethnicity,
          Monk tone, from the blue person row), the variant and its detail, the duotone ink and card (from Details)
          and the relaxed likeness rating (column H). The earlier strict rating comes from
          EME Duotone Likeness Summary.xlsx (Ratings, column J), matched on the V2 row.
Overview, Breakdowns, People
          every number is a formula over Data (COUNTIF / COUNTIFS / SUMPRODUCT / INDEX-MATCH), so editing a rating
          or adding a row in Data recomputes them. Data ranges run to row 500.
"""
import argparse
import re
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
LAST = 500                                   # Data rows the formulas cover (2..LAST)
FONT = "Arial"
NAVY = "1F3864"
INPUT_BLUE = "0000FF"
THIN = Side(style="thin", color="BFBFBF")

DATA_COLS = [                                # header, width
    ("V2 row", 8), ("Dev ID", 9), ("Roster ID", 10), ("Gender", 9), ("Age band", 10), ("Ethnicity", 18),
    ("Monk tone", 11), ("Variant", 13), ("Variant detail", 15), ("Duotone ink", 12), ("Card", 20),
    ("Likeness (relaxed)", 17), ("Earlier strict", 13), ("No #", 7), ("Source file", 36),
]
COL = {name: get_column_letter(i) for i, (name, _) in enumerate(DATA_COLS, start=1)}
VARIANTS = ["Baseline", "Accessory", "Headgear", "Expression 1", "Expression 2"]
AGES = ["18-29", "30-44", "45-59", "60+"]
INKS = ["Blue", "Navy", "Pink", "Red", "Dark red", "Green", "Dark green"]   # plan.json duotone.inks order
INKS_AVAILABLE, CARDS_AVAILABLE = 7, 14                                   # plan.json duotone.inks / .cards


def rng(name):
    c = COL[name]
    return f"Data!${c}$2:${c}${LAST}"


def read_v2(path):
    ws = load_workbook(path, read_only=True)["Dev pool"]
    rows, person = [], None
    for r, (a, b, c, *rest) in enumerate(ws.iter_rows(min_row=1, max_col=10, values_only=True), start=1):
        h = rest[4] if len(rest) > 4 else None                                 # column H
        if r < 5 or a is None:
            continue
        if re.fullmatch(r"P\d{4}", str(a)):
            parts = [p.strip() for p in str(b).split(",")]
            roster = re.search(r"Roster ID (P\d{4})", str(c or ""))
            person = {"Dev ID": a, "Roster ID": roster[1] if roster else a, "Gender": parts[0],
                      "Age band": parts[1], "Ethnicity": ", ".join(parts[2:-1]),
                      "Monk tone": int(parts[-1].split()[-1])}
            continue
        lines = [x.strip() for x in str(b or "").splitlines() if x.strip()]
        ink = next((x.split(":", 1)[1].strip() for x in lines if x.startswith("Duotone:")), None)
        card = next((x.split(":", 1)[1].strip() for x in lines if x.startswith("Card:")), None)
        detail = [x for x in lines if not x.startswith(("Duotone:", "Card:"))]
        rows.append({**person, "V2 row": r, "Variant": a, "Variant detail": detail[0] if detail else None,
                     "Duotone ink": ink, "Card": card, "Likeness (relaxed)": h, "Source file": c})
    return rows


def read_strict(path):
    if not path.is_file():
        return {}
    ws = load_workbook(path, read_only=True)["Ratings"]
    out = {}
    for row in ws.iter_rows(min_row=9, min_col=2, max_col=10, values_only=True):
        if row[0] is not None and str(row[0]).isdigit():
            out[int(row[0])] = row[8]                                       # B = V2 row, J = earlier strict
    return out


def style_header(cells):
    for c in cells:
        c.font = Font(name=FONT, bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=NAVY)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = Border(bottom=THIN)


def title(ws, text, sub):
    ws["B2"] = text
    ws["B2"].font = Font(name=FONT, bold=True, size=16, color=NAVY)
    ws["B3"] = sub
    ws["B3"].font = Font(name=FONT, italic=True, size=10, color="595959")


def table(ws, top, heading, header, rows, widths=None):
    """rows: lists of values/formulas. Percent columns are those whose header ends in 'rate' or 'coverage'."""
    ws.cell(top, 2, heading).font = Font(name=FONT, bold=True, size=12, color=NAVY)
    for j, h in enumerate(header):
        ws.cell(top + 1, 2 + j, h)
    style_header([ws.cell(top + 1, 2 + j) for j in range(len(header))])
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            cell = ws.cell(top + 2 + i, 2 + j, v)
            cell.font = Font(name=FONT, bold=(j == 0))
            cell.border = Border(bottom=THIN)
            h = header[j].lower()
            if h.endswith(("rate", "coverage")):
                cell.number_format = "0.0%"
            elif h.startswith("stills per"):
                cell.number_format = "0.0"
            if j:
                cell.alignment = Alignment(horizontal="center")
    return top + 2 + len(rows) + 1


def rate_cols(r, crit):
    """Stills / Yes / No / Yes rate / Strict yes / Strict rate for a COUNTIFS criteria string, at row r."""
    lk, st = rng("Likeness (relaxed)"), rng("Earlier strict")
    return [f"=COUNTIFS({crit})", f'=COUNTIFS({crit},{lk},"Yes")', f'=COUNTIFS({crit},{lk},"No")',
            f'=IFERROR(D{r}/(D{r}+E{r}),"n.a.")', f'=COUNTIFS({crit},{st},"Yes")',
            f'=IFERROR(G{r}/COUNTIFS({crit},{st},"<>"),"n.a.")']


RATE_HEADER = ["Stills", "Likeness Yes", "Likeness No", "Yes rate", "Strict Yes", "Strict rate"]


def group_table(ws, top, heading, field, labels, people=True):
    rows = []
    for i, label in enumerate(labels):
        r = top + 2 + i
        crit = f'{rng(field)},$B{r}'
        extra = [f'=COUNTIFS({crit},{rng("Variant")},"Baseline")'] if people else []
        cols = rate_cols(r, crit)
        if people:                     # columns shift by one: C = People, D = Stills, ...
            lk, st = rng("Likeness (relaxed)"), rng("Earlier strict")
            cols = [f"=COUNTIFS({crit})", f'=COUNTIFS({crit},{lk},"Yes")', f'=COUNTIFS({crit},{lk},"No")',
                    f'=IFERROR(E{r}/(E{r}+F{r}),"n.a.")', f'=COUNTIFS({crit},{st},"Yes")',
                    f'=IFERROR(H{r}/COUNTIFS({crit},{st},"<>"),"n.a.")']
        rows.append([label] + extra + cols)
    header = [field] + (["People"] if people else []) + RATE_HEADER
    return table(ws, top, heading, header, rows)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("v2", nargs="?", type=Path, default=HERE / "EME Persons Dataset V2.xlsx")
    p.add_argument("--summary", type=Path, default=HERE / "EME Duotone Likeness Summary.xlsx")
    p.add_argument("--out", type=Path, default=HERE / "EME Dev Stats.xlsx")
    args = p.parse_args()

    rows = read_v2(args.v2)
    strict = read_strict(args.summary)
    for row in rows:
        row["Earlier strict"] = strict.get(row["V2 row"])
    people = list(dict.fromkeys(r["Dev ID"] for r in rows))
    n = len(rows)
    print(f"{len(people)} people, {n} stills, {sum(1 for r in rows if r['Earlier strict'])} strict ratings")

    wb = Workbook()
    ov = wb.active
    ov.title = "Overview"
    br, pp, da = wb.create_sheet("Breakdowns"), wb.create_sheet("People"), wb.create_sheet("Data")

    # Data: values from V2 (blue = input), No # is a helper formula numbering the No ratings
    for j, (h, w) in enumerate(DATA_COLS, start=1):
        da.cell(1, j, h)
        da.column_dimensions[get_column_letter(j)].width = w
    style_header([da.cell(1, j) for j in range(1, len(DATA_COLS) + 1)])
    lk, no = COL["Likeness (relaxed)"], COL["No #"]
    for i, row in enumerate(rows, start=2):
        for j, (h, _) in enumerate(DATA_COLS, start=1):
            cell = da.cell(i, j)
            if h == "No #":
                cell.value = f'=IF({lk}{i}="No",COUNTIF(${lk}$2:{lk}{i},"No"),"")'
                cell.font = Font(name=FONT)
            else:
                cell.value = row.get(h)
                cell.font = Font(name=FONT, color=INPUT_BLUE)
    da.freeze_panes = "C2"
    da.auto_filter.ref = f"A1:{get_column_letter(len(DATA_COLS))}{n + 1}"

    # Overview
    title(ov, "EME dev pool stats", f"Computed from the Data sheet: {n} stills copied from EME Persons Dataset V2.xlsx "
          "(Dev pool). Blue text in Data is copied input; every number here is a formula.")
    var, ink, card = rng("Variant"), rng("Duotone ink"), rng("Card")
    lkr, st, dev = rng("Likeness (relaxed)"), rng("Earlier strict"), rng("Dev ID")
    head = [
        ("People", f'=COUNTIF({var},"Baseline")', None),
        ("Stills (avatars and card fronts)", f'=COUNTA({dev})', None),
        ("Stills per person", "=IFERROR(C7/C6,0)", "0.0"),
        ("Duotone inks used", f'=SUMPRODUCT(({ink}<>"")/COUNTIF({ink},{ink}&""))', None),
        ("Duotone inks available", INKS_AVAILABLE, None),
        ("Ink coverage", "=IFERROR(C9/C10,0)", "0.0%"),
        ("Cards used", f'=SUMPRODUCT(({card}<>"")/COUNTIF({card},{card}&""))', None),
        ("Cards available", CARDS_AVAILABLE, None),
        ("Card coverage", "=IFERROR(C12/C13,0)", "0.0%"),
        ("Likeness reviewed (relaxed)", f'=COUNTIF({lkr},"Yes")+COUNTIF({lkr},"No")', None),
        ("Likeness Yes", f'=COUNTIF({lkr},"Yes")', None),
        ("Likeness No", f'=COUNTIF({lkr},"No")', None),
        ("Likeness Yes rate", "=IFERROR(C16/C15,0)", "0.0%"),
        ("Earlier strict reviewed", f'=COUNTIF({st},"Yes")+COUNTIF({st},"No")', None),
        ("Earlier strict Yes", f'=COUNTIF({st},"Yes")', None),
        ("Earlier strict Yes rate", "=IFERROR(C20/C19,0)", "0.0%"),
        ("Strict No, relaxed Yes", f'=COUNTIFS({st},"No",{lkr},"Yes")', None),
    ]
    ov.cell(5, 2, "Headline").font = Font(name=FONT, bold=True, size=12, color=NAVY)
    for i, (label, value, fmt) in enumerate(head, start=6):
        ov.cell(i, 2, label).font = Font(name=FONT)
        c = ov.cell(i, 3, value)
        is_input = not (isinstance(value, str) and value.startswith("="))
        c.font = Font(name=FONT, bold=True, color=INPUT_BLUE if is_input else "000000")
        c.alignment = Alignment(horizontal="center")
        if fmt:
            c.number_format = fmt
        for col in (2, 3):
            ov.cell(i, col).border = Border(bottom=THIN)
    ov["D10"] = "plan.json duotone.inks (7 card colourways)"
    ov["D13"] = "references/persona_cards (14 card fronts)"
    for ref in ("D10", "D13"):
        ov[ref].font = Font(name=FONT, italic=True, size=9, color="595959")

    top = 24
    rows_v = [[v] + rate_cols(top + 2 + i, f"{var},$B{top + 2 + i}") for i, v in enumerate(VARIANTS)]
    end = table(ov, top, "By variant", ["Variant"] + RATE_HEADER, rows_v)
    tot = end - 1
    ov.cell(tot, 2, "Total").font = Font(name=FONT, bold=True)
    for j, col in enumerate("CDEFGH"):
        first, last = top + 2, top + 1 + len(VARIANTS)
        if col == "F":
            f = f'=IFERROR(D{tot}/(D{tot}+E{tot}),"n.a.")'
        elif col == "H":
            f = f'=IFERROR(G{tot}/COUNTIF({st},"<>"),"n.a.")'
        else:
            f = f"=SUM({col}{first}:{col}{last})"
        c = ov.cell(tot, 3 + j, f)
        c.font = Font(name=FONT, bold=True)
        c.alignment = Alignment(horizontal="center")
        c.border = Border(top=Side(style="thin", color="000000"))
        if col in "FH":
            c.number_format = "0.0%"
    ov.cell(tot + 1, 2, "Check: total stills match").font = Font(name=FONT, italic=True, size=9, color="595959")
    chk = ov.cell(tot + 1, 3, f'=IF(C{tot}=C7,"OK","MISMATCH")')
    chk.font = Font(name=FONT, italic=True, size=9)
    chk.alignment = Alignment(horizontal="center")

    top = tot + 4
    ov.cell(top, 2, "Likeness No (relaxed)").font = Font(name=FONT, bold=True, size=12, color=NAVY)
    hdr = ["#", "Dev ID", "Variant", "Variant detail", "Duotone ink", "Card", "V2 row"]
    for j, h in enumerate(hdr):
        ov.cell(top + 1, 2 + j, h)
    style_header([ov.cell(top + 1, 2 + j) for j in range(len(hdr))])
    nor = rng("No #")
    for k in range(1, 11):
        r = top + 1 + k
        ov.cell(r, 2, f'=IF({k}<=$C$17,{k},"")')
        for j, field in enumerate(["Dev ID", "Variant", "Variant detail", "Duotone ink", "Card", "V2 row"], start=1):
            ov.cell(r, 2 + j, f'=IF($B{r}="","",IFERROR(INDEX({rng(field)},MATCH($B{r},{nor},0))&"",""))')
        for j in range(len(hdr)):
            c = ov.cell(r, 2 + j)
            c.font = Font(name=FONT)
            c.alignment = Alignment(horizontal="center")
            c.border = Border(bottom=THIN)
    ov.cell(top + 12, 2, "Lists the first 10 No ratings, in Data order.").font = Font(
        name=FONT, italic=True, size=9, color="595959")

    for col, w in zip("ABCDEFGH", (2, 30, 12, 13, 15, 13, 20, 12)):
        ov.column_dimensions[col].width = w

    # Breakdowns
    title(br, "Breakdowns", "People counts each person once (their Baseline row). Rates are Yes / (Yes + No).")
    top = 5
    top = group_table(br, top, "By gender", "Gender", sorted({r["Gender"] for r in rows}))
    top = group_table(br, top, "By age band", "Age band", [a for a in AGES if a in {r["Age band"] for r in rows}]
                      + sorted({r["Age band"] for r in rows} - set(AGES)))
    top = group_table(br, top, "By Monk skin tone", "Monk tone", sorted({r["Monk tone"] for r in rows}))
    top = group_table(br, top, "By ethnicity", "Ethnicity", sorted({r["Ethnicity"] for r in rows}))
    details = {}
    for v in VARIANTS[1:]:
        for r in rows:
            if r["Variant"] == v and r["Variant detail"]:
                details.setdefault(r["Variant detail"], v)
    det_sorted = sorted(details, key=lambda d: (VARIANTS.index(details[d]) if details[d] not in ("Expression 1", "Expression 2") else 3, d))
    top = group_table(br, top, "By variant detail (expressions counted across Expression 1 and 2)", "Variant detail",
                      det_sorted, people=False)
    used_inks = [i for i in INKS if i in {r["Duotone ink"] for r in rows}]
    top = group_table(br, top, "By duotone ink", "Duotone ink", used_inks, people=False)
    # cards: also show each card's ink
    cards = sorted({r["Card"] for r in rows if r["Card"]})
    rows_c = []
    for i, c in enumerate(cards):
        r = top + 2 + i
        crit = f"{card},$B{r}"
        lk_, st_ = rng("Likeness (relaxed)"), rng("Earlier strict")
        rows_c.append([c, f'=IFERROR(INDEX({ink},MATCH($B{r},{card},0)),"")', f"=COUNTIFS({crit})",
                       f'=COUNTIFS({crit},{lk_},"Yes")', f'=COUNTIFS({crit},{lk_},"No")',
                       f'=IFERROR(E{r}/(E{r}+F{r}),"n.a.")', f'=COUNTIFS({crit},{st_},"Yes")',
                       f'=IFERROR(H{r}/COUNTIFS({crit},{st_},"<>"),"n.a.")'])
    table(br, top, "By card", ["Card", "Duotone ink"] + RATE_HEADER, rows_c)
    for col, w in zip("ABCDEFGHI", (2, 24, 12, 10, 13, 13, 11, 12, 12)):
        br.column_dimensions[col].width = w

    # People
    title(pp, "By person", "Attributes come from each person's first row in Data; counts and rates are formulas.")
    hdr = ["Dev ID", "Roster ID", "Gender", "Age band", "Ethnicity", "Monk tone", "Stills", "Likeness Yes",
           "Likeness No", "Yes rate", "Strict Yes", "Strict rate", "Inks used", "Cards used"]
    rows_p = []
    for i, pid in enumerate(people):
        r = 7 + i
        crit = f"{dev},$B{r}"
        look = lambda f: f'=IFERROR(INDEX({rng(f)},MATCH($B{r},{dev},0)),"")'
        rows_p.append([pid, look("Roster ID"), look("Gender"), look("Age band"), look("Ethnicity"), look("Monk tone"),
                       f"=COUNTIFS({crit})", f'=COUNTIFS({crit},{lkr},"Yes")', f'=COUNTIFS({crit},{lkr},"No")',
                       f'=IFERROR(I{r}/(I{r}+J{r}),"n.a.")', f'=COUNTIFS({crit},{st},"Yes")',
                       f'=IFERROR(L{r}/COUNTIFS({crit},{st},"<>"),"n.a.")',
                       f'=SUMPRODUCT(({dev}=$B{r})/COUNTIFS({dev},{dev}&"",{ink},{ink}&""))',
                       f'=SUMPRODUCT(({dev}=$B{r})/COUNTIFS({dev},{dev}&"",{card},{card}&""))'])
    table(pp, 5, "People", hdr, rows_p)
    for col, w in zip("ABCDEFGHIJKLMNO", (2, 9, 10, 9, 10, 18, 10, 8, 12, 12, 10, 11, 11, 10, 11)):
        pp.column_dimensions[col].width = w

    for ws in (ov, br, pp):
        ws.sheet_view.showGridLines = False
    args.out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(args.out)
    print(args.out)


if __name__ == "__main__":
    main()
