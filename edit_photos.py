"""Use FLUX.2 Klein to put a fictional player into real cabinet photos."""

import argparse
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

HERE = Path(__file__).resolve().parent
KEEP_SCENE = (
    "Keep image 1's exact framing, viewpoint, cabinet, lane, cage, controls, room, and lighting. "
    "Keep foreground objects in front of the player's body wherever they overlap."
)
REPLACE = (
    "Edit image 1. Replace the main player in the black polo with the fictional person from image 2. "
    "Use the face and hair from image 2 and match their appearance to the lighting in image 1. "
    "Keep the main player's black polo, position, pose, gaze, hands, and scale from image 1."
)
PROMPTS = {
    "insert": (
        "Edit image 1. Add the fictional person from image 2, wearing a plain black polo, standing on "
        "the floor just beyond the end of the cabinet lane behind its front control panel. "
        "They are facing the camera with their arms relaxed at their sides. Match the perspective, "
        "scale, shadows, and overhead lighting of image 1. Keep everyone else where they are."
    ),
    "replace": REPLACE,
    "replace_with_ball": REPLACE + " Keep the same basketball exactly where it is in their hands.",
}


def prepare_reference(source, destination, max_size):
    from PIL import Image, ImageCms, ImageOps

    with Image.open(source) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
        image.thumbnail(max_size, Image.Resampling.LANCZOS)
        profile = original.info.get("icc_profile")
        if profile:
            image = ImageCms.profileToProfile(image, io.BytesIO(profile), ImageCms.createProfile("sRGB"))
        image.save(destination, format="PNG")
    return image.size


def add_edit_arguments(parser, *, backend):
    parser.add_argument("--photos", required=True, type=Path, help="directory of original PNG photos (searched recursively, so an angle subfolder works too)")
    parser.add_argument("--output", required=True, type=Path, help="directory for this run's edited PNGs")
    parser.add_argument("--plan", type=Path, default=HERE / "cabinet_edits.json", help="JSON mapping PNG names to edit types")
    parser.add_argument("--identity", type=Path, default=HERE / "selected/P001/portrait.png",
                        help="fictional player's reference image (default: P001 portrait)")
    parser.add_argument("--only", nargs="+", metavar="PNG", help="process only these filenames from the plan")
    parser.add_argument("--size", default=1024, type=int, help="maximum output edge in pixels")
    parser.add_argument("--seed", default=1, type=int)
    parser.add_argument("--dry-run", action="store_true", help="validate paths and list the edits without loading a model")
    if backend == "mflux":
        parser.add_argument("--model-path", type=Path, help="local MFLUX Klein 4B weights directory")
    else:
        parser.add_argument("--offload", choices=["auto", "sequential", "model", "none"], default="auto")
    parser.set_defaults(backend=backend, func=cmd_edit, edit_parser=parser)


def load_editor(args):
    if args.backend == "mflux":
        from mflux.models.flux2.variants import Flux2KleinEdit

        model = Flux2KleinEdit(model_path=str(args.model_path))

        def edit(scene, identity, prompt, width, height, destination):
            model.generate_image(
                seed=args.seed, prompt=prompt, width=width, height=height,
                image_paths=[scene, identity], num_inference_steps=4,
            ).save(destination)

    else:
        from PIL import Image

        from flux_klein import generate, load_pipeline

        pipe, _ = load_pipeline(args.offload)

        def edit(scene, identity, prompt, width, height, destination):
            with Image.open(scene) as source, Image.open(identity) as portrait:
                image, _, _ = generate(
                    pipe, prompt, refs=[source, portrait], width=width, height=height, seed=args.seed,
                )
            image.save(destination)

    return edit


def cmd_edit(args):
    parser = args.edit_parser

    if args.size < 64 or args.size % 16:
        parser.error("--size must be at least 64 and a multiple of 16")
    if args.output.resolve().is_relative_to(args.photos.resolve()):
        parser.error("--output must be outside the --photos directory")
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if not isinstance(plan, dict) or not plan:
        parser.error("the plan must be a JSON object mapping PNG names to edit types")
    # Photos may sit in angle subfolders; find them by filename anywhere under --photos.
    photos = {path.name: path for path in sorted(args.photos.rglob("*")) if path.suffix.lower() == ".png"}
    names = list(dict.fromkeys(args.only)) if args.only else [name for name in plan if name in photos]
    if not names:
        parser.error(f"no photos from the plan found under {args.photos}")
    for name in names:
        if Path(name).name != name or Path(name).suffix.lower() != ".png" or name not in plan:
            parser.error(f"{name!r} must be a PNG filename in the plan")
        edit_type = plan[name]
        if not isinstance(edit_type, str) or edit_type not in PROMPTS:
            parser.error(f"unknown edit type for {name}: {edit_type!r}")
        if name not in photos:
            parser.error(f"missing photo: {name} is not under {args.photos}")
    if not args.identity.is_file():
        parser.error("--identity must be an image file")
    if args.dry_run:
        print(f"Identity reference: {args.identity}")
        for name in names:
            print(f"{photos[name].parent.name}/{name}: {plan[name]}")
        return
    if args.backend == "mflux" and (args.model_path is None or not args.model_path.is_dir()):
        parser.error("--model-path must be a directory containing local MFLUX Klein 4B weights")

    args.output.mkdir(parents=True, exist_ok=True)
    remaining = [name for name in names if not (args.output / name).exists()]
    if not remaining:
        print("All requested edits already exist in the output directory.")
        return

    print("Loading FLUX.2 Klein 4B", flush=True)
    edit = load_editor(args)
    with TemporaryDirectory(prefix="klein-references-") as tmp:
        identity = Path(tmp) / "identity.png"
        scene = Path(tmp) / "scene.png"
        prepare_reference(args.identity, identity, (512, 512))
        for index, name in enumerate(remaining, start=1):
            edit_type = plan[name]
            prompt = f"{PROMPTS[edit_type]} {KEEP_SCENE}"
            width, height = prepare_reference(photos[name], scene, (args.size, args.size))
            width = max(16, round(width / 16) * 16)
            height = max(16, round(height / 16) * 16)
            print(f"[{index}/{len(remaining)}] {name} ({edit_type}, {width}×{height})", flush=True)
            start = monotonic()
            destination = args.output / name
            with TemporaryDirectory(dir=args.output) as staging:
                staged = Path(staging) / name
                edit(scene, identity, prompt, width, height, staged)
                staged.replace(destination)
            print(f"Saved {destination} in {monotonic() - start:.1f} s", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_edit_arguments(parser, backend="mflux")
    cmd_edit(parser.parse_args())
