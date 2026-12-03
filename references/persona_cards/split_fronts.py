"""Split each persona card front into a background and a foreground PNG, from the Illustrator template.

The person illustration goes between the two:  background  <  person  <  foreground.

    uv run --with pymupdf --with pikepdf --with pillow --with numpy python references/persona_cards/split_fronts.py \
        "~/Downloads/Persona Card Templates_2026-11-24.zip"

Source: "Template File/NYC.Showdown.ArchetypeCards.2026.Templates.ai" in the template zip. Its PDF copy has 28 pages
(front and back of 14 cards) and every page is one flat stack of drawing objects (the .ai's own layers, BG and TEXTURE,
hold everything, so they do not separate anything). This script reads a front's top-level objects in drawing order and
sorts them with the table in FRONTS, made by rendering each object on its own:

  background  the frame card, the colour gradient, the sunburst, the halftone corner vignettes
  foreground  the art window border, "Home of Rivalry" logo, stars and their shadows, name plate, name tab, game icon
  texture     the grunge overlay on the whole card. It is drawn on the background, and on the foreground's own pixels
              only, so the person between them stays clean.

On 8 fronts the stars sit inside the sunburst object; there its children 17 to 30 (star shadows, then stars) go to
the foreground and the rest (sunburst, vignettes) stay in the background.

Output: <game>_front_bg.png (opaque inside the card's rounded corners), <game>_front_fg.png (transparent where the
background shows through) and <game>_front_window.png (greyscale mask of the art window, the colour gradient's shape:
compose_card.py clips the person to it), all 300 dpi like the designers' PNG export. The script checks that background + foreground
matches the flattened front it renders from the same file.
"""
import argparse
import io
import pathlib
import tempfile
import zipfile

import numpy as np
import pikepdf
import pymupdf
from PIL import Image

HERE = pathlib.Path(__file__).resolve().parent
DPI = 300
OPEN, CLOSE = {"q", "BDC", "BMC"}, {"Q", "EMC"}
PAINT = {"Do", "f", "F", "f*", "S", "s", "B", "B*", "b", "b*", "sh", "Tj", "TJ", "'", '"'}
MIXED_FG = range(17, 31)          # inside a mixed sunburst object: star shadows (20-24) and stars (26-30)

# game: page index in the .ai (0-based; duotones.json counts from 1), first foreground object, later objects that stay in the background (halftone vignettes),
# the texture object, the sunburst object that also holds the stars (None when the stars are not in it), and the
# gradient object, whose shape is the art window the person is clipped to
FRONTS = {
    "hoops_there_it_is":  (1, 5, {6}, 12, None, 3),
    "torque_of_the_town": (2, 5, set(), 8, 4, 3),
    "grab_n_go":          (4, 3, {4}, 8, 2, 1),
    "putt_your_luck":     (7, 5, set(), 12, None, 3),
    "pop_fiction":        (8, 3, {4}, 8, 2, 1),
    "punchline":          (10, 3, {4}, 16, 2, 1),
    "pour_decisions":     (12, 3, {4}, 8, 2, 1),
    "rat_pack":           (15, 3, {4}, 8, None, 1),
    "class_dismissed":    (16, 3, {4}, 8, 2, 1),
    "winner":             (19, 3, {4}, 8, None, 1),
    "mid_range":          (21, 5, {6}, 9, None, 3),
    "loser":              (22, 3, {4}, 8, 2, 1),
    "golf":               (24, 3, {4}, 8, 2, 1),
    "kids":               (27, 3, set(), 6, None, 1),
}


def tree(ops):
    """Nest the content stream's operators by q/Q and BDC/EMC."""
    root = {"children": []}
    stack = [root]
    for operands, op in ops:
        name = str(op)
        if name in OPEN:
            group = {"open": (operands, op), "children": []}
            stack[-1]["children"].append(group)
            stack.append(group)
        elif name in CLOSE:
            stack[-1]["close"] = (operands, op)
            stack.pop()
        else:
            stack[-1]["children"].append((operands, op))
    return root


def is_item(child):
    return isinstance(child, dict) or str(child[1]) in PAINT


def flatten(node, keep, path=()):
    """The node's operators; at each path in keep, only the listed child items are drawn (state operators stay)."""
    out = [node["open"]] if "open" in node else []
    allowed = keep.get(path)
    for k, child in enumerate(node["children"]):
        if allowed is not None and is_item(child) and k not in allowed:
            continue
        out += flatten(child, keep, path + (k,)) if isinstance(child, dict) else [child]
    if "close" in node:
        out.append(node["close"])
    return out


def object_level(root):
    """Go down while one group wraps everything; the level below is the page's drawing objects."""
    node, path = root, ()
    while True:
        groups = [(k, c) for k, c in enumerate(node["children"]) if isinstance(c, dict)]
        if len(groups) != 1:
            return path, node
        path, node = path + (groups[0][0],), groups[0][1]


class Page:
    def __init__(self, doc, number):
        single = pymupdf.open()
        single.insert_pdf(doc, from_page=number, to_page=number)
        self.pdf = pikepdf.open(io.BytesIO(single.tobytes(garbage=3, deflate=True)))
        self.root = tree(pikepdf.parse_content_stream(self.pdf.pages[0]))
        self.path, node = object_level(self.root)
        self.node = node
        self.items = [k for k, c in enumerate(node["children"]) if is_item(c)]

    def render(self, keep):
        """RGBA (straight alpha) render of the page with only the kept items."""
        self.pdf.pages[0].Contents = self.pdf.make_stream(pikepdf.unparse_content_stream(flatten(self.root, keep)))
        buffer = io.BytesIO()
        self.pdf.save(buffer)
        pix = pymupdf.open("pdf", buffer.getvalue())[0].get_pixmap(dpi=DPI, alpha=True)
        return np.asarray(Image.frombytes("RGBa", (pix.width, pix.height), pix.samples).convert("RGBA"))


def split(page, first_fg, late_bg, texture, mixed, gradient):
    fg = {k for k in page.items if k >= first_fg and k not in late_bg and k != texture}
    bg = {k for k in page.items if k not in fg and k != texture}
    keep_bg, keep_fg = {page.path: bg | {texture}}, {page.path: fg}
    if mixed is not None:
        stars = page.path + (mixed,)
        children = [k for k, c in enumerate(page.node["children"][mixed]["children"]) if is_item(c)]
        assert any(k in MIXED_FG for k in children), f"object {mixed} has no star children"
        keep_bg[stars] = {k for k in children if k not in MIXED_FG}
        keep_fg[page.path] = fg | {mixed}
        keep_fg[stars] = {k for k in children if k in MIXED_FG}
    background = page.render(keep_bg)
    foreground_only = page.render(keep_fg)
    textured = page.render({**keep_fg, page.path: keep_fg[page.path] | {texture}})
    foreground = textured.copy()
    foreground[..., 3] = foreground_only[..., 3]
    foreground[foreground[..., 3] == 0] = 0
    return background, foreground


def over(bottom, top):
    """Alpha-composite two straight-alpha float arrays."""
    ta = top[..., 3:] / 255
    ba = bottom[..., 3:] / 255
    alpha = ta + ba * (1 - ta)
    rgb = (top[..., :3] * ta + bottom[..., :3] * ba * (1 - ta)) / np.maximum(alpha, 1e-6)
    return np.concatenate([rgb, alpha * 255], axis=-1)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("source", type=pathlib.Path, help="the template zip, or the .ai extracted from it")
    parser.add_argument("--out", type=pathlib.Path, default=HERE)
    parser.add_argument("--only", nargs="*", choices=list(FRONTS), help="limit to these games")
    parser.add_argument("--window-only", action="store_true", help="only write the art window masks")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        source = args.source.expanduser()
        if source.suffix.lower() == ".zip":
            with zipfile.ZipFile(source) as z:
                name = next(n for n in z.namelist() if n.lower().endswith(".ai"))
                source = pathlib.Path(z.extract(name, tmp))
        doc = pymupdf.open(source, filetype="pdf")
        for game, spec in FRONTS.items():
            if args.only and game not in args.only:
                continue
            page = Page(doc, spec[0])
            window = page.render({page.path: {spec[5]}})[..., 3]
            Image.fromarray(window, "L").save(args.out / f"{game}_front_window.png", optimize=True)
            ys, xs = np.nonzero(window > 127)
            print(f"{game}: window x {xs.min()}-{xs.max()}, y {ys.min()}-{ys.max()}")
            if args.window_only:
                continue
            background, foreground = split(page, *spec[1:])
            whole = page.render({})
            rebuilt = over(background.astype(float), foreground.astype(float))
            covered = whole[..., 3] > 0
            error = np.abs(rebuilt[..., :3] - whole[..., :3])[covered].mean()
            Image.fromarray(background).save(args.out / f"{game}_front_bg.png", optimize=True)
            Image.fromarray(foreground).save(args.out / f"{game}_front_fg.png", optimize=True)
            print(f"{game}: page {spec[0]}, {background.shape[1]}x{background.shape[0]}, "
                  f"foreground covers {(foreground[..., 3] > 0).mean():.0%}, bg+fg vs flat front: mean error {error:.2f}/255")


if __name__ == "__main__":
    main()
