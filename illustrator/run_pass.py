"""Run the app's illustrator on the dataset's 60 dev composites, and record the time each card takes.

The 60 composites are the Composites sheet's "Klein 4B BF16 with face pass" pictures, embedded in
dataset/EME Persons Dataset.xlsx (Git LFS), so a fresh clone has them once `git lfs pull` has run.

Steps:
  1. Extract each composite to <out>/frames/<File name>.png (or .jpg). The file name is the card ID, so the seeds
     match earlier runs.
  2. Run simulate.py on all of them in one process, against an illustrator that is already running.
  3. Print one line per image and write <out>/timings.csv and <out>/timings_summary.txt.

Start the illustrator first (Docker, or native_windows.py serve), then from the repo root:
    uv run --python 3.12 --with mediapipe==0.10.21 --with pillow --with requests --with openpyxl python illustrator/run_pass.py
Options: --url, --out, --limit N (the first N images only, for a smoke test), --workbook.

The service caches repeated inputs, so restart it before a pass you want to time: a cached card comes back in well
under a second. The first card includes the model load.
"""
import argparse
import csv
import importlib.util
import json
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKBOOK = ROOT / "dataset" / "EME Persons Dataset.xlsx"
COLUMN = "Klein 4B BF16 with face pass"


def composites(workbook):
    """[(file name, image bytes)] for the dev rows of the Composites sheet, in sheet order."""
    if workbook.read_bytes()[:40].startswith(b"version https://git-lfs"):
        sys.exit(f"{workbook} is a Git LFS pointer, not the workbook. Run: git lfs install, then git lfs pull")
    from openpyxl import load_workbook
    spec = importlib.util.spec_from_file_location("make_v2", ROOT / "dataset" / "make_v2.py")
    make_v2 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(make_v2)
    wb = load_workbook(workbook, read_only=True)
    head, rows = None, []
    for i, r in enumerate(wb["Composites"].iter_rows(values_only=True), 1):
        if r[0] == "File name":
            head = {h: j for j, h in enumerate(r) if h}
        elif head and r[0] and r[head["Pool"]] == "Dev":
            rows.append((i, r[0]))
    wb.close()
    pics = make_v2.embedded_pictures(workbook, "Composites")
    col = head[COLUMN] + 1
    missing = [name for i, name in rows if (i, col) not in pics]
    if missing:
        sys.exit(f"No '{COLUMN}' picture for: {', '.join(missing)}")
    return [(name, pics[(i, col)]) for i, name in rows]


def gpu_name():
    try:
        return subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                              capture_output=True, text=True, timeout=20).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", default="http://127.0.0.1:8010")
    ap.add_argument("--out", default="illustrator/out", type=Path)
    ap.add_argument("--workbook", default=WORKBOOK, type=Path)
    ap.add_argument("--limit", type=int, help="run only the first N images")
    a = ap.parse_args()

    frames_dir = a.out / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for name, data in composites(a.workbook)[:a.limit]:
        path = frames_dir / (name + (".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"))
        path.write_bytes(data)
        frames.append(path)
    print(f"Extracted {len(frames)} composites to {frames_dir}", flush=True)

    started = time.time()
    subprocess.run([sys.executable, str(Path(__file__).with_name("simulate.py")), "--url", a.url,
                    "--out", str(a.out), *map(str, frames)], check=False)
    total = time.time() - started

    rows = []
    for n, frame in enumerate(frames, 1):
        info = a.out / f"{frame.stem}_crop.json"
        if not info.is_file() or info.stat().st_mtime < started:
            rows.append({"n": n, "image": frame.stem, "status": "failed"})
            continue
        d = json.loads(info.read_text(encoding="utf-8"))
        gen = float(d["generationSeconds"]) if d.get("generationSeconds") else None
        rows.append({"n": n, "image": frame.stem, "status": "ok", "crop": d["crop"], "seed": d["seed"],
                     "card": f'{d["card"][0]}x{d["card"][1]}', "gen_s": gen, "wall_s": d["wallSeconds"]})

    with (a.out / "timings.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["n", "image", "status", "crop", "seed", "card", "gen_s", "wall_s"])
        w.writeheader()
        w.writerows(rows)

    print(f"\n{'#':>3}  {'image':<40} {'gen s':>7} {'wall s':>7}  crop")
    for r in rows:
        if r["status"] == "ok":
            gen = f'{r["gen_s"]:.2f}' if r["gen_s"] is not None else "-"
            print(f'{r["n"]:>3}  {r["image"]:<40} {gen:>7} {r["wall_s"]:>7.2f}  {r["crop"]}')
        else:
            print(f'{r["n"]:>3}  {r["image"]:<40} {"FAILED":>7}')

    ok = [r for r in rows if r["status"] == "ok"]
    warm = [r["wall_s"] for r in ok[1:]]
    lines = [f"Illustrator pass, {datetime.now():%Y-%m-%d %H:%M}",
             f"GPU: {gpu_name()}",
             f"Service: {a.url}",
             f"Cards: {len(ok)} of {len(rows)} ok",
             f"Total time: {total:.1f} s ({total / 60:.1f} min), including landmark reading"]
    if ok:
        lines.append(f"First card (includes the model load): {ok[0]['wall_s']:.2f} s")
    if warm:
        lines += [f"Warm cards ({len(warm)}): mean {statistics.mean(warm):.2f} s, median {statistics.median(warm):.2f} s, "
                  f"min {min(warm):.2f} s, max {max(warm):.2f} s"]
        if min(warm) < 2:
            lines.append("Warning: some cards took under 2 s, so the service probably returned cached results. "
                         "Restart it and run again for real timings.")
    summary = "\n".join(lines)
    (a.out / "timings_summary.txt").write_text(summary + "\n", encoding="utf-8")
    print("\n" + summary)
    print(f"\nPer-image timings: {a.out / 'timings.csv'}")
    if len(ok) < len(rows):
        sys.exit(1)


if __name__ == "__main__":
    main()
