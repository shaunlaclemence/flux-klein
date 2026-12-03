"""Put an image on a persona card front: card background, then the person, then the card foreground.

    uv run --with pillow --with numpy --with scipy python compose_card.py IMAGE... --card golf
    uv run --with pillow --with numpy --with scipy python compose_card.py illustrator/out/*_card.png --card all

The image is an EME persona card illustration (the EME Illustrator's output, ~4:5, person on a flat white background):
1. The white background is removed: near-white pixels connected to the image border become transparent, and so do
   large enclosed white areas (the gap between an arm and the body). Edge pixels get partial alpha with the white
   taken out of their colour, so no white fringe shows on the coloured card.
2. The person is trimmed to its own outline and scaled to fill the art window's width, bottom on the window's bottom
   edge (the name plate covers the cut-off body), scaled down if the head would pass the top margin.
3. It is clipped to the art window (references/persona_cards/<game>_front_window.png) and layered between
   <game>_front_bg.png and <game>_front_fg.png, so the stars, logo, name plate and frame stay on top.

--scale and --shift nudge the placement; --debug also writes the cut-out on grey, to check the background removal.
The card layers come from references/persona_cards/split_fronts.py.
"""
import argparse
import json
import pathlib

import numpy as np
from PIL import Image
from scipy import ndimage

HERE = pathlib.Path(__file__).resolve().parent
CARDS = HERE / "references" / "persona_cards"
CARD_LIST = [c["folder"] for c in json.loads((CARDS / "duotones.json").read_text(encoding="utf-8"))["cards"]]


def cut_out(image, tolerance=24, edge=70, hole_fraction=0.002, flat=3):
    """RGBA of image with its flat white background removed.

    The background is the near-white area connected to the top edge: the person reaches the bottom and often the
    sides, and white clothing there must not count. White padding rows at the bottom are cut off first.
    tolerance  how far below 255 (darkest channel) a pixel may be and still count as background white
    edge       the darkest-channel distance from white at which an edge pixel becomes fully opaque
    hole_fraction, flat  an enclosed white area (the gap between an arm and the body) is background too when it is
               bigger than this share of the image and as flat as the background (median and 90th percentile within
               `flat` of the background's); white clothing is shaded, eyes and teeth are small
    """
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32)
    darkness = 255 - rgb.min(axis=2)                       # 0 for white, larger for any colour or shade
    padding = (darkness <= tolerance).mean(axis=1) > 0.98    # rows that are all white
    bottom = len(padding)
    while bottom > 1 and padding[bottom - 1]:
        bottom -= 1
    rgb, darkness = rgb[:bottom], darkness[:bottom]

    white = darkness <= tolerance
    # shrink the white by 2 px first, so a hairline gap in an outline cannot join white clothing to the background
    labels, count = ndimage.label(ndimage.binary_erosion(white, iterations=2, border_value=1))
    seeds = set(np.unique(labels[0]).tolist()) - {0}
    seeded = np.isin(labels, list(seeds))
    reference = np.percentile(darkness[seeded], [50, 90]) if seeded.any() else np.array([0, 0])
    on_edge = set(np.unique(np.concatenate([labels[-1], labels[:, 0], labels[:, -1]])).tolist())
    holes = set()
    for i, region in enumerate(ndimage.find_objects(labels), start=1):
        if i in seeds or i in on_edge or region is None:     # white running off an edge is clothing, not a gap
            continue
        values = darkness[region][labels[region] == i]
        if values.size > hole_fraction * white.size and np.all(np.abs(np.percentile(values, [50, 90]) - reference) <= flat):
            holes.add(i)
    background = ndimage.binary_dilation(np.isin(labels, list(seeds | holes)), iterations=2) & white

    # soft edge: pixels within 3 px of the background get alpha from how far they are from white
    near = ndimage.binary_dilation(background, iterations=3) & ~background
    alpha = np.where(background, 0.0, 1.0)
    alpha[near] = np.clip((darkness[near] - tolerance) / (edge - tolerance), 0, 1)
    # take the white out of semi-transparent colours: c = a*fg + (1-a)*255  =>  fg = (c - (1-a)*255) / a
    a = alpha[..., None]
    colour = np.where(a > 0, (rgb - (1 - a) * 255) / np.maximum(a, 1e-3), 0)
    out = np.concatenate([np.clip(colour, 0, 255), alpha[..., None] * 255], axis=2)
    return Image.fromarray(out.round().astype(np.uint8), "RGBA")


def load_card(game, width):
    layers = [Image.open(CARDS / f"{game}_front_{part}.png") for part in ("bg", "fg", "window")]
    size = layers[0].size
    if width and width != size[0]:
        size = (width, round(size[1] * width / layers[0].width))
        layers = [layer.resize(size, Image.LANCZOS) for layer in layers]
    background, foreground, window = layers
    return background.convert("RGBA"), foreground.convert("RGBA"), window.convert("L")


def compose(person, game, width=None, scale=1.0, shift=(0.0, 0.0), top_margin=0.12):
    background, foreground, window = load_card(game, width)
    x0, y0, x1, y1 = window.point(lambda v: 255 if v > 127 else 0).getbbox()
    ww, wh = x1 - x0, y1 - y0

    person = person.crop(person.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox())
    fit = min(ww / person.width, wh * (1 - top_margin) / person.height) * scale
    person = person.resize((max(1, round(person.width * fit)), max(1, round(person.height * fit))), Image.LANCZOS)
    left = x0 + (ww - person.width) // 2 + round(shift[0] * ww)
    top = y1 - person.height + round(shift[1] * wh)

    layer = Image.new("RGBA", background.size, (0, 0, 0, 0))
    layer.alpha_composite(person, (left, top)) if left >= 0 and top >= 0 else layer.paste(person, (left, top), person)
    clipped = np.asarray(layer).copy()
    clipped[..., 3] = (clipped[..., 3].astype(np.uint16) * np.asarray(window) // 255).astype(np.uint8)

    card = background.copy()
    card.alpha_composite(Image.fromarray(clipped, "RGBA"))
    card.alpha_composite(foreground)
    return card


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("images", nargs="+", type=pathlib.Path)
    parser.add_argument("--card", nargs="+", required=True, choices=CARD_LIST + ["all"], help="card front(s) to use")
    parser.add_argument("--out", type=pathlib.Path, help="output folder (default: next to each image)")
    parser.add_argument("--width", type=int, default=2362, help="card width in px (default 2362, half the 300 dpi "
                        "template; 0 = full 4725)")
    parser.add_argument("--scale", type=float, default=1.0, help="person size multiplier (default 1)")
    parser.add_argument("--shift", type=float, nargs=2, default=(0.0, 0.0), metavar=("X", "Y"),
                        help="move the person by this share of the window's width / height (+ is right / down)")
    parser.add_argument("--tolerance", type=int, default=24, help="background white tolerance (default 24)")
    parser.add_argument("--debug", action="store_true", help="also write the cut-out on grey")
    args = parser.parse_args()

    games = CARD_LIST if "all" in args.card else args.card
    for path in args.images:
        person = cut_out(Image.open(path), tolerance=args.tolerance)
        out_dir = args.out or path.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        if args.debug:
            grey = Image.new("RGBA", person.size, (128, 128, 128, 255))
            grey.alpha_composite(person)
            grey.convert("RGB").save(out_dir / f"{path.stem}_cutout.png")
        for game in games:
            card = compose(person, game, args.width or None, args.scale, tuple(args.shift))
            target = out_dir / f"{path.stem}_{game}.png"
            card.save(target)
            print(target)


if __name__ == "__main__":
    main()
