"""Build dataset/EME Persons Dataset V2.xlsx: the dev and golden pools, one collapsible group of rows per person.

One sheet per pool. People are renumbered in roster order: dev P0001 on, golden G0001 on (the blue person
row keeps the roster ID, which the file names use). Each person has a summary row (who they are) and, grouped under it, one row per variant (Baseline, Accessory,
Headgear, Expression 1, Expression 2) with three pictures side by side:

  - Portrait: the variant's roster still, the newest runs/*/named/<pid>_PF1_<code>_SYN_T01.png
  - Klein 4B BF16: the latest TKM composite with the face pass
  - EME persona card: the illustrator's card made from that composite
  - Duotone avatar: the Klein 4B BF16 composite, background removed, redrawn by Klein 4B as a card avatar (halftone engraving, two
    colours: a random template duotone ink and cream), iterate.py duotone, the newest runs/*/named/<file>_DUOTONE.png;
    the ink's name goes in Details
  - Persona card front: that avatar composed onto a card front of the same colourway (compose_card.py: card
    background, avatar, card foreground), the newest runs/*/named/<file>_CARD.png; the card goes in Details

A Prompts sheet holds the duotone prompt (one for every row, only {ink} changes), the ink wordings and the
card colourways, from plan.json.

The composites and cards are taken from the pictures embedded in the main workbook's Composites sheet
(columns "Klein 4B BF16 with face pass" and "EME persona card"): most of them were generated on another machine
and that workbook is the only copy in this repo. A composite that is on disk is used from disk.

    uv run --with openpyxl --with pillow python dataset/make_v2.py
"""
import argparse
import io
import json
import posixpath
import re
import zipfile
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
from openpyxl.drawing.xdr import XDRPositiveSize2D
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils.units import pixels_to_EMU
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
VARIANTS = ["Baseline", "Accessory", "Headgear", "Expression 1", "Expression 2"]
PIC_H = 220                      # picture height in the sheet, px
THUMB_H = 2 * PIC_H              # stored at 2x so they stay sharp when zoomed
ROW_H_PT = PIC_H * 0.75 + 12     # row height in points, with a little padding
FONT = "Arial"


def sheet_part(z, name):
    """The zip path of the worksheet called name."""
    wbx = z.read("xl/workbook.xml").decode("utf-8")
    rid = re.search(rf'<sheet [^>]*name="{re.escape(name)}"[^>]*r:id="([^"]+)"', wbx).group(1)
    rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    target = re.search(rf'<Relationship [^>]*Id="{rid}"[^>]*Target="([^"]+)"', rels) or \
        re.search(rf'<Relationship [^>]*Target="([^"]+)"[^>]*Id="{rid}"', rels)
    t = target.group(1)
    return t.lstrip("/") if t.startswith("/") else posixpath.normpath(posixpath.join("xl", t))


def rels_of(z, part):
    """{rId: absolute zip path} for a part's relationships."""
    d, f = posixpath.split(part)
    try:
        xml = z.read(f"{d}/_rels/{f}.rels").decode("utf-8")
    except KeyError:
        return {}
    out = {}
    for rel in re.findall(r"<Relationship [^>]*/?>", xml):
        rid = re.search(r'Id="([^"]+)"', rel).group(1)
        target = re.search(r'Target="([^"]+)"', rel).group(1)
        if 'TargetMode="External"' not in rel:
            out[rid] = posixpath.normpath(posixpath.join(d, target))
    return out


def embedded_pictures(path, sheet):
    """{(row, col): image bytes} for the pictures on a sheet, by their top-left cell (1-based)."""
    with zipfile.ZipFile(path) as z:
        part = sheet_part(z, sheet)
        drawing = next(t for t in rels_of(z, part).values() if "/drawings/" in t and t.endswith(".xml"))
        media = rels_of(z, drawing)
        xml = z.read(drawing).decode("utf-8")
        pics = {}
        for a in re.findall(r"<xdr:(?:oneCellAnchor|twoCellAnchor|absoluteAnchor)\b.*?</xdr:(?:oneCellAnchor|twoCellAnchor|absoluteAnchor)>", xml, re.S):
            m = re.search(r"<xdr:from><xdr:col>(\d+)</xdr:col>.*?<xdr:row>(\d+)</xdr:row>", a, re.S)
            e = re.search(r'r:embed="([^"]+)"', a)
            if m and e and e.group(1) in media:
                pics[(int(m.group(2)) + 1, int(m.group(1)) + 1)] = z.read(media[e.group(1)])
    return pics


def newest(pattern):
    found = sorted(ROOT.glob(pattern), key=lambda f: f.stat().st_mtime)
    return found[-1] if found else None


def duotone_picks(name="duotones.json"):
    """{still file name: pick} from every runs/*/<name> (duotones.json: ink, cards.json: card), newer rounds winning."""
    picks = {}
    for f in sorted(ROOT.glob(f"runs/*/{name}"), key=lambda f: f.stat().st_mtime):
        picks.update(json.loads(f.read_text(encoding="utf-8")))
    return picks


def prompts_sheet(ws):
    """The duotone avatar prompt and its settings, as plan.json has them."""
    cfg = json.loads((ROOT / "plan.json").read_text(encoding="utf-8"))["duotone"]
    bold, body = Font(name=FONT, size=11, bold=True), Font(name=FONT, size=10)
    wrap = Alignment(wrap_text=True, vertical="top")
    ws.title = "Prompts"
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 24, 110
    rows = [("Duotone avatar prompt", None),
            ("Model", "FLUX.2 [klein] 4B (distilled), 4 steps, guidance 1.0, run locally (iterate.py duotone)"),
            ("Input", "One image: the Klein 4B BF16 TKM composite with its background removed (rembg u2net). "
                      "No style reference image."),
            ("Prompt (every row)", cfg["prompt"]),
            ("{ink}", "Replaced by the ink of the row's card colourway:"),
            *[(f"  {k}", v) for k, v in cfg["inks"].items()],
            ("Card colourways", "Each row picks a random card front and uses its ink (from the template's design PDF):"),
            *[(f"  {k}", v) for k, v in cfg["cards"].items()],
            ("Notes", cfg.get("note", ""))]
    for r, (a, b) in enumerate(rows, 1):
        ws.cell(row=r, column=1, value=a).font = bold if b is None or not a.startswith("  ") else body
        if b is not None:
            ws.cell(row=r, column=2, value=b).font = body
        ws.cell(row=r, column=1).alignment = ws.cell(row=r, column=2).alignment = wrap


def thumb(src):
    """A JPEG thumbnail THUMB_H tall (src: path or bytes) -> (BytesIO, width, height at sheet size)."""
    with Image.open(src if isinstance(src, Path) else io.BytesIO(src)) as im:
        im = im.convert("RGB")
        w = round(im.width * THUMB_H / im.height)
        im = im.resize((w, THUMB_H), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
    buf.seek(0)
    return buf, round(w * PIC_H / THUMB_H), PIC_H


def place(ws, src, row, col, pad=6):
    """Put a picture in a cell, its top-left corner a few px inside the cell. -> its width in px."""
    buf, w, h = thumb(src)
    img = XLImage(buf)
    img.width, img.height = w, h
    marker = AnchorMarker(col=col - 1, colOff=pixels_to_EMU(pad), row=row - 1, rowOff=pixels_to_EMU(pad))
    img.anchor = OneCellAnchor(_from=marker, ext=XDRPositiveSize2D(pixels_to_EMU(w), pixels_to_EMU(h)))
    ws.add_image(img)
    return w


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--source", default=str(HERE / "EME Persons Dataset.xlsx"), help="the main roster workbook")
    ap.add_argument("--out", default=str(HERE / "EME Persons Dataset V2.xlsx"))
    a = ap.parse_args()

    src = load_workbook(a.source, read_only=True)
    roster = {}
    for r in src["Roster"].iter_rows(min_row=4, values_only=True):
        if r[0] and str(r[0]).startswith("P"):
            roster[r[0]] = r
    head = next(r for r in src["Roster"].iter_rows(min_row=1, max_row=10, values_only=True) if r[0] == "Person ID")
    col = {h: i for i, h in enumerate(head) if h}
    results = {}                                    # (pid, variant) -> still file name
    for r in src["Results"].iter_rows(min_row=9, values_only=True):
        if r[0] and r[1] and r[3] in VARIANTS:
            results[(r[1], r[3])] = r[0]
    comp_rows = {}                                  # (pid, variant) -> Composites row number
    comp_head = None
    for i, r in enumerate(src["Composites"].iter_rows(values_only=True), 1):
        if r[0] == "File name":
            comp_head = {h: j + 1 for j, h in enumerate(r) if h}
        elif comp_head and r[0] and r[1]:
            comp_rows[(r[1], r[3])] = (i, r)
    src.close()
    pics = embedded_pictures(a.source, "Composites")
    klein_col, card_col = comp_head["Klein 4B BF16 with face pass"], comp_head["EME persona card"]
    file_col = comp_head.get("Image file")

    ctx = dict(roster=roster, col=col, results=results, comp_rows=comp_rows, comp_head=comp_head, pics=pics,
               klein_col=klein_col, card_col=card_col, file_col=file_col, duotones=duotone_picks(),
               cards=duotone_picks("cards.json"))
    dev = [pid for pid, r in roster.items() if r[col["Pool"]] == "Dev"]
    golden = [pid for pid, r in roster.items() if r[col["Pool"]] == "Golden"]
    wb = Workbook()
    missing = build_sheet(wb.active, "Dev pool", dev, "P", ctx)
    # Golden people are numbered on their own, G0001 on. Their TKM composites and persona cards aren't made yet
    # (the golden pool stays out of tuning).
    missing += build_sheet(wb.create_sheet(), "Golden pool", golden, "G", ctx)
    prompts_sheet(wb.create_sheet())
    wb.save(a.out)
    print(f"{a.out}: dev {len(dev)} people (P0001-P{len(dev):04d}), golden {len(golden)} people "
          f"(G0001-G{len(golden):04d}), {(len(dev) + len(golden)) * len(VARIANTS)} variant rows")
    print("missing:", ", ".join(missing) if missing else "none")


def build_sheet(ws, name, pids, prefix, ctx):
    """One pool's sheet: a collapsible group per person, numbered <prefix>0001 on. -> what had no picture."""
    roster, col, results, comp_rows, comp_head, pics = (ctx[k] for k in
                                                        ("roster", "col", "results", "comp_rows", "comp_head", "pics"))
    ws.title = name
    ws.sheet_properties.outlinePr.summaryBelow = False     # the person's row sits above its variants
    ws.sheet_view.showGridLines = False

    title = Font(name=FONT, size=14, bold=True)
    hfont = Font(name=FONT, size=10, bold=True, color="FFFFFF")
    hfill = PatternFill("solid", fgColor="1F3864")
    pfont = Font(name=FONT, size=11, bold=True)
    pfill = PatternFill("solid", fgColor="D9E1F2")
    body = Font(name=FONT, size=10)
    grey = Font(name=FONT, size=10, italic=True, color="808080")
    note_fill = PatternFill("solid", fgColor="FFF2CC")
    thin = Side(style="thin", color="BFBFBF")
    box = Border(top=thin, bottom=thin, left=thin, right=thin)
    wrap = Alignment(vertical="top", wrap_text=True)

    ws["A1"] = f"EME Persons Dataset V2: {name.lower()}"
    ws["A1"].font = title
    ws["A2"] = ("One group per person: the blue row says who they are, the rows under it are their variants. Use the "
                "1 / 2 buttons at the top left, or the + / - beside each group, to collapse and expand. People are "
                "numbered in roster order (dev P0001 on, golden G0001 on); the blue row gives the roster ID that "
                "the file names use. Portrait = the roster still; Klein 4B BF16 = the latest TKM camera composite with "
                "the face pass; EME persona card = the illustrator's card from that composite; Duotone avatar = the "
                "Klein 4B BF16 composite redrawn by Klein 4B as a halftone card avatar in its card's duotone ink; Persona "
                "card front = that avatar on the card (ink and card named in Details; prompt on the Prompts sheet). "
                "Yellow column: your notes.")
    ws["A2"].font = body
    ws["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells("A2:I2")
    ws.row_dimensions[2].height = 54

    headers = ["Person / variant", "Details", "Source file", "Portrait", "Klein 4B BF16 (latest)", "EME persona card",
               "Duotone avatar (Klein 4B)", "Persona card front", "Notes"]
    for c, h in enumerate(headers, 1):
        cell = ws.cell(row=4, column=c, value=h)
        cell.font, cell.fill, cell.border = hfont, hfill, box
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = "A5"
    widths = {"A": 16, "B": 30, "C": 34, "D": 56, "E": 34, "F": 26, "G": 34, "H": 24, "I": 36}
    for k, v in widths.items():
        ws.column_dimensions[k].width = v

    row, missing = 5, []
    for n, pid in enumerate(pids, 1):
        r = roster[pid]
        get = lambda h: r[col[h]] if h in col and r[col[h]] is not None else ""
        ws.cell(row=row, column=1, value=f"{prefix}{n:04d}")
        ws.cell(row=row, column=2, value=f"{get('Gender')}, {get('Age band')}, {get('Heritage (prompt)')}, Monk {get('Monk band')}")
        ws.cell(row=row, column=3, value=f"Roster ID {pid}. Hair: {get('Hair')}. Top: {get('Top')}.")
        for c in range(1, 10):
            cell = ws.cell(row=row, column=c)
            cell.font, cell.fill, cell.border, cell.alignment = (pfont if c == 1 else body), pfill, box, wrap
        ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=9)
        ws.row_dimensions[row].height = 30
        row += 1
        for v in VARIANTS:
            fname = results.get((pid, v))
            ws.cell(row=row, column=1, value=v)
            cr = comp_rows.get((pid, v))
            # what the variant is: the headgear wording from the Composites sheet, else the file name's code
            code = fname.split("_")[2] if fname and fname.count("_") >= 3 else ""
            detail = code.partition("-")[2].replace("-", " ").capitalize() if "-" in code else ""
            if cr and v == "Headgear" and "Headgear" in comp_head and cr[1][comp_head["Headgear"] - 1]:
                detail = cr[1][comp_head["Headgear"] - 1]
            duo_name = ctx["duotones"].get(fname) if fname else None
            duo = newest(f"runs/*/named/{fname}_DUOTONE.png") if fname else None
            front = newest(f"runs/*/named/{fname}_CARD.png") if fname else None
            if duo and duo_name:
                detail = f"{detail}\nDuotone: {duo_name}" if detail else f"Duotone: {duo_name}"
            card_name = ctx["cards"].get(fname) if fname else None
            if front and card_name:
                detail = f"{detail}\nCard: {card_name.replace('_', ' ').title()}"
            ws.cell(row=row, column=2, value=detail or None)
            ws.cell(row=row, column=3, value=fname)
            for c in range(1, 10):
                cell = ws.cell(row=row, column=c)
                cell.font, cell.border, cell.alignment = body, box, wrap
            ws.cell(row=row, column=9).fill = note_fill
            # portrait: the newest roster still
            still = newest(f"runs/*/named/{fname}.png") if fname else None
            if still:
                place(ws, still, row, 4)
            else:
                missing.append(f"{pid} {v} portrait")
            # Klein composite and persona card: embedded in the main workbook, or the composite from disk
            if cr:
                crow, cvals = cr
                fc = ctx["file_col"]
                on_disk = ROOT / cvals[fc - 1] if fc and cvals[fc - 1] else None
                klein = on_disk if on_disk and on_disk.is_file() else pics.get((crow, ctx["klein_col"]))
                card = pics.get((crow, ctx["card_col"]))
            else:
                klein = card = None
            for src_img, c, label in [(klein, 5, "Klein composite"), (card, 6, "persona card"), (duo, 7, "duotone avatar"),
                                      (front, 8, "card front")]:
                if src_img is not None:
                    place(ws, src_img, row, c)
                else:
                    ws.cell(row=row, column=c, value="Not generated yet").font = grey
                    missing.append(f"{pid} {v} {label}")
            ws.row_dimensions[row].height = ROW_H_PT
            ws.row_dimensions[row].outlineLevel = 1
            row += 1
    ws.sheet_format.outlineLevelRow = 1
    return missing


if __name__ == "__main__":
    main()
