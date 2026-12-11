# /// script
# requires-python = ">=3.10"
# dependencies = ["openpyxl"]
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

For each image it prints and records:
  gen_s    Klein's generation time, as iterate.py measures it (the manifest's "seconds")
  total_s  the whole image: background removal, generation and card compose
  peak_gb  peak GPU memory
The first image's total also includes the model load. Outputs, in runs/<round>/:
  timings.csv, timings_summary.txt, pass.log (the full console output), plus the usual named/ avatars and cards.
"""
import argparse
import csv
import json
import os
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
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


def gpu_name():
    try:
        return subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                              capture_output=True, text=True, timeout=20).stdout.strip() or "unknown"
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
             f"Total time: {total:.0f} s ({total / 60:.1f} min)"]
    if load:
        lines.append(f"Model load: {load['seconds']} s ({load['variant']}, offload {load['offload']})")
    if rows:
        lines.append(f"First image total (includes model load and first downloads): {rows[0]['total_s']:.1f} s")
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
