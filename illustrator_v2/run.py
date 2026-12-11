# /// script
# requires-python = ">=3.10"
# dependencies = ["openpyxl", "huggingface_hub"]
# ///
"""Illustrator v2: the duotone avatar pass on the 60 dev composites, timed per image.

Illustrator v2 is the FLUX.2 [klein] 4B duotone avatar model (`iterate.py duotone`). It redraws each dev composite as a
halftone card avatar in its card's ink, then puts it on the card front. This script runs that pass in a new round, so
nothing is skipped as already made, and records how long each image takes.

    uv run illustrator_v2/run.py
    uv run illustrator_v2/run.py --round v2-server --person P0001

Options: --round (default v2-<date>-<time>); --fresh-picks (see below); any other option, such as --person, --images or
--offload, goes to `iterate.py duotone` unchanged.

Each image's card (and so its ink) is copied from the dataset's V2 workbook into runs/<round>/cards.json first, so the
pass uses the same cards as the dataset. Without that, 5 of the 60 baselines would get a different card, because their
cards were picked in an earlier round. --fresh-picks skips the copy and lets iterate.py pick.

Before the clock starts, it downloads the two models the pass needs, resuming and retrying when a connection drops:
rembg's u2net (176 MB, to ~/.u2net) and the FLUX.2 [klein] 4B weights (about 16 GB, to the Hugging Face cache). Both are
skipped when already there, so the timings never include a download.

For each image it prints and records:
  gen_s    Klein's generation time, as iterate.py measures it (the manifest's "seconds")
  total_s  the whole image: background removal, generation and card compose
  peak_gb  peak GPU memory
The first image's total also includes the model load. Outputs, in runs/<round>/:
  timings.csv, timings_summary.txt, pass.log (the full console output), plus the usual named/ avatars and cards.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# rembg's u2net, as rembg downloads it. rembg uses ~/.u2net/u2net.onnx when it is already there.
U2NET_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx"
U2NET_MD5 = "60024c5c889badc19c04ad937298a77b"
U2NET_PATH = Path.home() / ".u2net" / "u2net.onnx"
# flux_klein.py MODEL_ID, and the files Flux2KleinPipeline.from_pretrained loads from it.
KLEIN_ID = "black-forest-labs/FLUX.2-klein-4B"
KLEIN_FILES = ["model_index.json", "scheduler/*", "text_encoder/*", "tokenizer/*", "transformer/*", "vae/*"]
ATTEMPTS = 100
DONE = re.compile(r"runs[\\/][^\\/]+[\\/]named[\\/](\S+)_DUOTONE\.png: (.+), on (.+)$")
LOADED = re.compile(r"Model \((\w+)\) loaded in (\d+) s, offload: (\S+)")


def dataset_cards():
    """{still file name: card key} from the Details column of the V2 workbook's Dev pool sheet."""
    from openpyxl import load_workbook
    v2 = ROOT / "dataset" / "EME Persons Dataset V2.xlsx"
    if v2.read_bytes()[:40].startswith(b"version https://git-lfs"):
        sys.exit(f"{v2.name} is a Git LFS pointer, not the workbook. Run: git lfs install, then git lfs pull")
    cards = json.loads((ROOT / "plan.json").read_text(encoding="utf-8"))["duotone"]["cards"]
    wb = load_workbook(v2, read_only=True)
    picks = {}
    for row in wb["Dev pool"].iter_rows(values_only=True):
        cells = [c for c in row if isinstance(c, str)]
        file = next((m[1] for c in cells if (m := re.search(r"(P\d{4}_PF1_[A-Z0-9-]+_SYN_T01)", c))), None)
        card = next((m[1] for c in cells if (m := re.search(r"Card:\s*(.+)", c))), None)
        if file and card:
            key = card.strip().lower().replace(" ", "_")
            if key not in cards:
                sys.exit(f"V2 names an unknown card for {file}: {card}")
            picks[file] = key
    wb.close()
    return picks


def md5(path):
    h = hashlib.md5()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(2**20), b""):
            h.update(block)
    return h.hexdigest()


def prefetch_u2net():
    """Download u2net.onnx, resuming after each dropped connection, and check its md5."""
    if U2NET_PATH.is_file() and md5(U2NET_PATH) == U2NET_MD5:
        return
    U2NET_PATH.parent.mkdir(parents=True, exist_ok=True)
    part = U2NET_PATH.with_suffix(".onnx.part")
    for attempt in range(1, ATTEMPTS + 1):
        have = part.stat().st_size if part.exists() else 0
        req = urllib.request.Request(U2NET_URL, headers={"Range": f"bytes={have}-"} if have else {})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                if have and r.status != 206:      # the server ignored the range: start again
                    have = 0
                size = have + int(r.headers.get("Content-Length", 0))
                with part.open("ab" if have else "wb") as f:
                    while block := r.read(2**20):
                        f.write(block)
                        have += len(block)
                        print(f"\r  u2net.onnx {have / 2**20:.0f} / {size / 2**20:.0f} MB", end="", flush=True)
            print()
            if md5(part) == U2NET_MD5:
                part.replace(U2NET_PATH)
                return
            print("  u2net.onnx failed its checksum; downloading it again")
            part.unlink()
        except Exception as e:      # dropped connections surface as URLError, OSError or http.client.IncompleteRead
            if isinstance(e, urllib.error.HTTPError) and e.code == 416:   # the .part is already whole
                if md5(part) == U2NET_MD5:
                    part.replace(U2NET_PATH)
                    return
                part.unlink()
                continue
            print(f"\n  u2net.onnx: {type(e).__name__}: {e}; retrying ({attempt}/{ATTEMPTS})", flush=True)
            time.sleep(5)
    sys.exit(f"Could not download {U2NET_URL}. Download it by hand to {U2NET_PATH}, then run again.")


def prefetch_klein():
    """Download the Klein weights into the Hugging Face cache, retrying; each retry resumes the partial files."""
    from huggingface_hub import snapshot_download
    for attempt in range(1, ATTEMPTS + 1):
        try:
            snapshot_download(KLEIN_ID, allow_patterns=KLEIN_FILES)
            return
        except KeyboardInterrupt:
            raise
        except Exception as e:
            print(f"  {KLEIN_ID}: {type(e).__name__}: {str(e)[:200]}; retrying ({attempt}/{ATTEMPTS})", flush=True)
            time.sleep(10)
    sys.exit(f"Could not download {KLEIN_ID}. Run again to resume.")


def gpu_name():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=20).stdout
        return "; ".join(l.strip() for l in out.splitlines() if l.strip()) or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--round", default=f"v2-{datetime.now():%Y%m%d-%H%M}")
    ap.add_argument("--fresh-picks", action="store_true", help="let iterate.py pick the cards instead of V2's")
    a, rest = ap.parse_known_args()
    out = ROOT / "runs" / a.round
    if (out / "manifest.jsonl").exists():
        sys.exit(f"runs/{a.round} already has images, so they would be skipped. Pick a new --round.")
    out.mkdir(parents=True, exist_ok=True)
    if not a.fresh_picks:
        picks = dataset_cards()
        (out / "cards.json").write_text(json.dumps(picks, indent=1), encoding="utf-8")
        print(f"Using the dataset's card picks for {len(picks)} images (from the V2 workbook)", flush=True)
    t0 = time.time()
    print("Checking the models (downloads only what is missing; not part of the timings)", flush=True)
    prefetch_u2net()
    prefetch_klein()
    downloads = time.time() - t0
    print(f"Models ready in {downloads:.0f} s", flush=True)

    cmd = ["uv", "run", "iterate.py", "duotone", "--round", a.round, *rest]
    print("Running:", " ".join(cmd), flush=True)
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    started = last = time.time()
    done, load = [], None
    with (out / "pass.log").open("w", encoding="utf-8") as log, subprocess.Popen(
            cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1) as proc:
        for line in proc.stdout:
            print(line, end="", flush=True)
            log.write(line)
            if m := LOADED.search(line):
                load = {"variant": m[1], "seconds": int(m[2]), "offload": m[3]}
            elif m := DONE.search(line.strip()):
                now = time.time()
                done.append({"file": m[1], "ink": m[2], "card": m[3], "total_s": round(now - last, 1)})
                last = now
    total = time.time() - started

    manifest = [json.loads(l) for l in (out / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()] \
        if (out / "manifest.jsonl").exists() else []
    if len(manifest) != len(done):
        print(f"Warning: {len(manifest)} manifest records for {len(done)} finished images; gen_s may be missing.")
    rows = []
    for n, d in enumerate(done, 1):
        rec = manifest[n - 1] if n <= len(manifest) and d["file"].startswith(manifest[n - 1]["player"]) else {}
        rows.append({"n": n, "image": d["file"], "ink": d["ink"], "card": d["card"],
                     "gen_s": rec.get("seconds"), "total_s": d["total_s"], "peak_gb": rec.get("peak_gpu_gb"),
                     "size": f'{rec["width"]}x{rec["height"]}' if rec else ""})

    with (out / "timings.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["n", "image", "ink", "card", "size", "gen_s", "total_s", "peak_gb"])
        w.writeheader()
        w.writerows(rows)

    print(f"\n{'#':>3}  {'image':<36} {'gen s':>6} {'total s':>8} {'peak GB':>8}  ink / card")
    for r in rows:
        gen = f'{r["gen_s"]:.1f}' if r["gen_s"] is not None else "-"
        peak = f'{r["peak_gb"]:.2f}' if r["peak_gb"] is not None else "-"
        print(f'{r["n"]:>3}  {r["image"]:<36} {gen:>6} {r["total_s"]:>8.1f} {peak:>8}  {r["ink"]} / {r["card"]}')

    gens = [r["gen_s"] for r in rows if r["gen_s"] is not None]
    warm = [r["total_s"] for r in rows[1:]]
    lines = [f"Illustrator v2 (duotone avatar) pass, round {a.round}, {datetime.now():%Y-%m-%d %H:%M}",
             f"GPU: {gpu_name()}",
             f"Images: {len(rows)} done, exit code {proc.returncode}",
             f"Total time: {total:.0f} s ({total / 60:.1f} min), after {downloads:.0f} s checking the models"]
    if load:
        lines.append(f"Model load: {load['seconds']} s ({load['variant']}, offload {load['offload']})")
    if rows:
        lines.append(f"First image total (includes the model load): {rows[0]['total_s']:.1f} s")
    if gens:
        lines.append(f"Generation, all images: mean {statistics.mean(gens):.1f} s, median {statistics.median(gens):.1f} s, "
                     f"min {min(gens):.1f} s, max {max(gens):.1f} s")
    if warm:
        lines.append(f"Total per image, after the first: mean {statistics.mean(warm):.1f} s, "
                     f"median {statistics.median(warm):.1f} s, min {min(warm):.1f} s, max {max(warm):.1f} s")
    peaks = [r["peak_gb"] for r in rows if r["peak_gb"] is not None]
    if peaks:
        lines.append(f"Peak GPU memory: {max(peaks):.2f} GB")
    summary = "\n".join(lines)
    (out / "timings_summary.txt").write_text(summary + "\n", encoding="utf-8")
    print("\n" + summary)
    print(f"\nPer-image timings: {(out / 'timings.csv').relative_to(ROOT)}")
    print(f"Avatars and cards: {(out / 'named').relative_to(ROOT)}")
    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
