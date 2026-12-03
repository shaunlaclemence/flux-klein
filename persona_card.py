# /// script
# requires-python = ">=3.10,<3.14"
# dependencies = [
#   "torch>=2.6",
#   "diffusers>=0.43",
#   "transformers",
#   "accelerate",
#   "safetensors",
#   "pillow",
#   "numpy",
#   "scipy",
#   "rembg",
#   "onnxruntime",
# ]
#
# [tool.uv.sources]
# torch = { index = "pytorch-cu126" }
#
# [[tool.uv.index]]
# name = "pytorch-cu126"
# url = "https://download.pytorch.org/whl/cu126"
# explicit = true
# ///
"""Make a persona card front from a photo, in one run.

    uv run persona_card.py photo.png --card golf
    uv run persona_card.py photo.png --card "hoops there it is" winner
    uv run persona_card.py a.png b.png --card random
    uv run persona_card.py photo.png --card golf --model klein-base-4b

For each image and card:
  1. remove the background (rembg u2net), leaving the person on plain white
  2. FLUX.2 [klein] 4B (--model), run locally, redraws it in one pass as the card avatar: the halftone engraving style and
     the card's duotone (its ink and cream), from the prompt alone (plan.json duotone.prompt; no style image)
  3. assemble the card: the card front's background, the avatar (white removed, fitted to the art window), then
     the card front's foreground (references/persona_cards/<card>_front_bg/fg.png, via compose_card.py)

Saves <image>_<card>.png (the card) and <image>_<card>_avatar.png (Klein's drawing) in --out (default: next to
the image). Cards: the 14 in references/persona_cards; a card's name, its title, or a unique start ("hoops")
works. The ink is the card's colourway from the template's design PDF (plan.json duotone.cards).
Models (--model):
  klein-4b       black-forest-labs/FLUX.2-klein-4B, distilled: 4 steps, guidance 1.0 (default; ~40 s a card on a
                 6 GB laptop GPU after loading). The one the V2 avatars and the saved prompt were made with.
  klein-base-4b  black-forest-labs/FLUX.2-klein-base-4B, undistilled: 50 steps, guidance 4.0, ~25x slower.
Both are Apache 2.0 and load through flux_klein.py; --steps and --guidance override the model's defaults.
The model loads once for all images and cards.
"""
import argparse
import hashlib
import json
import random
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
MODELS = {"klein-4b": "distilled", "klein-base-4b": "base"}     # --model -> flux_klein.load_pipeline variant


def resolve_card(name, cards):
    """A card name as the user typed it ("Hoops There It Is", "hoops", "golf") -> its file name stem."""
    key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if key in cards:
        return key
    starts = [c for c in cards if c.startswith(key)]
    if len(starts) == 1:
        return starts[0]
    sys.exit(f"Unknown or ambiguous card {name!r}. Cards: {', '.join(sorted(cards))}")


def remove_background(image):
    """The image with its background replaced by plain white (rembg u2net; its default, BRIA, is non-commercial)."""
    from PIL import Image
    from rembg import new_session, remove

    cut = remove(image.convert("RGB"), session=new_session("u2net"))
    flat = Image.new("RGB", cut.size, "white")
    flat.paste(cut, mask=cut.getchannel("A"))
    return flat


def main():
    cfg = json.loads((HERE / "plan.json").read_text(encoding="utf-8"))
    duo = cfg["duotone"]
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0], epilog="Cards: " + ", ".join(sorted(duo["cards"])))
    p.add_argument("images", nargs="+", type=Path, help="photo(s) of a person")
    p.add_argument("--card", nargs="+", required=True, help="card front(s), e.g. golf, \"hoops there it is\", "
                   "winner; 'random' picks one per image; 'all' makes all 14")
    p.add_argument("--out", type=Path, help="output folder (default: next to each image)")
    p.add_argument("--seed", type=int, help="Klein seed (default: from the image's contents, so reruns match)")
    p.add_argument("--size", type=int, default=1024, help="long edge of Klein's drawing (default 1024)")
    p.add_argument("--width", type=int, default=0, help="card width in px (default 0: full 4725 x 7087)")
    p.add_argument("--model", choices=list(MODELS), default="klein-4b",
                   help="klein-4b: FLUX.2 [klein] 4B distilled (default); klein-base-4b: the undistilled base, ~25x slower")
    p.add_argument("--steps", type=int, help="default: the model's (4 distilled, 50 base)")
    p.add_argument("--guidance", type=float, help="default: the model's (1.0 distilled, 4.0 base)")
    p.add_argument("--offload", choices=["auto", "sequential", "model", "none"], default="auto")
    args = p.parse_args()

    from PIL import Image

    import compose_card
    from flux_klein import BASE_MODEL_ID, MODEL_ID, PRESETS, generate, load_pipeline

    variant = MODELS[args.model]
    steps = args.steps or PRESETS[variant]["steps"]
    guidance = args.guidance if args.guidance is not None else PRESETS[variant]["guidance"]
    print(f"Model: {BASE_MODEL_ID if variant == 'base' else MODEL_ID}, {steps} steps, guidance {guidance}")

    for image in args.images:
        if not image.is_file():
            sys.exit(f"No such image: {image}")
    pipe = None
    for image_path in args.images:
        data = image_path.read_bytes()
        seed = args.seed if args.seed is not None else int(hashlib.sha256(data).hexdigest()[:8], 16)
        if "all" in args.card:
            cards = sorted(duo["cards"])
        elif "random" in args.card:
            cards = [random.Random(seed).choice(sorted(duo["cards"]))]
        else:
            cards = [resolve_card(c, duo["cards"]) for c in args.card]
        out_dir = args.out or image_path.parent
        out_dir.mkdir(parents=True, exist_ok=True)

        t0 = time.time()
        with Image.open(image_path) as im:
            photo = remove_background(im)
        print(f"{image_path.name}: background removed in {time.time() - t0:.0f} s", flush=True)
        scale = min(args.size / max(photo.size), 1)
        w, h = (max(16, round(v * scale / 16) * 16) for v in photo.size)

        for card in cards:
            ink = duo["cards"][card]
            prompt = duo["prompt"].replace("{ink}", duo["inks"][ink])
            if pipe is None:
                pipe, _ = load_pipeline(args.offload, variant)
            avatar, secs, _ = generate(pipe, prompt, [photo], w, h, steps, guidance, seed)
            stem = out_dir / f"{image_path.stem}_{card}"
            avatar.save(f"{stem}_avatar.png")
            front = compose_card.compose(compose_card.cut_out(avatar), card, args.width or None)
            front.save(f"{stem}.png")
            print(f"  {card} ({ink} ink): drawn in {secs:.0f} s -> {stem}.png", flush=True)


if __name__ == "__main__":
    main()
