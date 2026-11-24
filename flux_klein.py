# /// script
# requires-python = ">=3.10,<3.14"
# dependencies = [
#   "torch>=2.6",
#   "diffusers>=0.43",
#   "transformers",
#   "accelerate",
#   "safetensors",
#   "pillow",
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
"""FLUX.2 [klein] 4B, local, one file.

Run with uv (installs everything on first run, then downloads ~16 GB of weights):

    uv run flux_klein.py --check
    uv run flux_klein.py --prompt "studio headshot of a fictional man in his 30s, neutral light" --out portrait.png
    uv run flux_klein.py --image portrait.png --prompt "same person, waist-up, playing an arcade game, dim venue lighting" --out edit.png

Model: black-forest-labs/FLUX.2-klein-4B (Apache 2.0). Defaults follow the model card's
example: 1024 x 1024, 4 steps, guidance 1.0.

Memory: the transformer (7.75 GB) and text encoder (8 GB) are each bigger than a 6 GB
laptop GPU, so on small GPUs the script streams weights layer by layer (sequential offload).
That is slow but fits. On a GPU with 16 GB or more it uses the faster model offload.

iterate.py imports load_pipeline() and generate() from this file.
"""

import argparse
import sys
import time
from pathlib import Path

MODEL_ID = "black-forest-labs/FLUX.2-klein-4B"
# Undistilled sibling (Apache 2.0). Only its transformer differs; the text encoder and VAE
# files are identical to MODEL_ID's, so we reuse those instead of downloading them again.
BASE_MODEL_ID = "black-forest-labs/FLUX.2-klein-base-4B"
# Model card settings: distilled 4 steps / guidance 1.0 (no negative prompt);
# base 50 steps / guidance 4.0 (real classifier-free guidance, negative prompt works).
PRESETS = {"distilled": {"steps": 4, "guidance": 1.0}, "base": {"steps": 50, "guidance": 4.0}}


def gpu_info():
    """Return (name, GB) for GPU 0, or None if PyTorch sees no CUDA GPU."""
    import torch

    if not torch.cuda.is_available():
        return None
    props = torch.cuda.get_device_properties(0)
    return props.name, props.total_memory / 1024**3


def load_pipeline(offload="auto", variant="distilled"):
    """Load FLUX.2 [klein] 4B once. variant is "distilled" or "base".

    Returns (pipe, offload_mode_used).
    """
    import torch
    from diffusers import Flux2KleinPipeline, Flux2Transformer2DModel

    info = gpu_info()
    if info is None:
        sys.exit("No CUDA GPU visible to PyTorch. Check the NVIDIA driver, then try again.")
    name, vram = info
    print(f"torch {torch.__version__}, CUDA build {torch.version.cuda}, GPU: {name}, {vram:.1f} GB")

    t0 = time.time()
    if variant == "base":
        transformer = Flux2Transformer2DModel.from_pretrained(
            BASE_MODEL_ID, subfolder="transformer", torch_dtype=torch.bfloat16)
        pipe = Flux2KleinPipeline.from_pretrained(MODEL_ID, transformer=transformer, torch_dtype=torch.bfloat16)
        # MODEL_ID's config marks the pipeline as distilled, which switches guidance off.
        pipe.register_to_config(is_distilled=False)
    else:
        pipe = Flux2KleinPipeline.from_pretrained(MODEL_ID, torch_dtype=torch.bfloat16)
    mode = offload
    if mode == "auto":
        mode = "sequential" if vram < 16 else "model"
    if mode == "sequential":
        pipe.enable_sequential_cpu_offload()
    elif mode == "model":
        pipe.enable_model_cpu_offload()
    else:
        pipe.to("cuda")
    print(f"Model ({variant}) loaded in {time.time() - t0:.0f} s, offload: {mode}")
    return pipe, mode


def generate(pipe, prompt, refs=None, width=1024, height=1024, steps=4, guidance=1.0, seed=0, negative=None):
    """Generate one image. refs is a list of PIL images (up to 4) or None.

    negative only has an effect on the base model with guidance above 1.
    Returns (image, seconds, peak_gpu_gb).
    """
    import torch

    torch.cuda.reset_peak_memory_stats()
    t0 = time.time()
    extra = {}
    if negative and guidance > 1 and not pipe.config.is_distilled:
        with torch.no_grad():
            extra["negative_prompt_embeds"], _ = pipe.encode_prompt(prompt=negative)
    elif negative:
        print("  note: negative prompt ignored (needs --base and guidance above 1)")
    image = pipe(
        image=refs or None,
        prompt=prompt,
        width=width,
        height=height,
        num_inference_steps=steps,
        guidance_scale=guidance,
        generator=torch.Generator(device="cpu").manual_seed(seed),
        **extra,
    ).images[0]
    return image, time.time() - t0, torch.cuda.max_memory_allocated() / 1024**3


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--check", action="store_true", help="only check PyTorch and the GPU, then exit")
    p.add_argument("--prompt", help="text prompt")
    p.add_argument("--image", action="append", default=[], help="reference image to edit from (repeat for up to 4)")
    p.add_argument("--out", default="output.png", help="output file (default: output.png)")
    p.add_argument("--width", type=int, default=1024)
    p.add_argument("--height", type=int, default=1024)
    p.add_argument("--base", action="store_true", help="use the undistilled base model (50 steps, guidance 4, slower)")
    p.add_argument("--negative", help="negative prompt (base model only)")
    p.add_argument("--steps", type=int, help="default: 4 distilled, 50 base")
    p.add_argument("--guidance", type=float, help="default: 1.0 distilled, 4.0 base")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--offload", choices=["auto", "sequential", "model", "none"], default="auto",
                   help="auto: sequential under 16 GB of GPU memory, model offload above")
    args = p.parse_args()

    if args.check:
        import torch

        info = gpu_info()
        print(f"torch {torch.__version__}, CUDA build {torch.version.cuda}")
        print(f"GPU: {info[0]}, {info[1]:.1f} GB" if info else "No CUDA GPU visible to PyTorch.")
        sys.exit(0 if info else 1)
    if not args.prompt:
        p.error("--prompt is required")
    if len(args.image) > 4:
        p.error("FLUX.2 [klein] takes at most 4 reference images")

    from PIL import Image

    variant = "base" if args.base else "distilled"
    steps = args.steps or PRESETS[variant]["steps"]
    guidance = args.guidance if args.guidance is not None else PRESETS[variant]["guidance"]
    pipe, _ = load_pipeline(args.offload, variant)
    refs = [Image.open(path).convert("RGB") for path in args.image]
    image, secs, peak = generate(pipe, args.prompt, refs, args.width, args.height,
                                 steps, guidance, args.seed, args.negative)
    out = Path(args.out)
    image.save(out)
    print(f"Saved {out.resolve()}")
    print(f"Generation: {secs:.0f} s, peak GPU memory: {peak:.1f} GB, seed {args.seed}")


if __name__ == "__main__":
    main()
