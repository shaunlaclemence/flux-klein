# Illustrator v2: the duotone avatar model

Illustrator v2 is the FLUX.2 [klein] 4B duotone avatar pass, `iterate.py duotone`. The app's own illustrator, which
v1 refers to, is in [`../illustrator/`](../illustrator/README.md). For each dev composite, v2:

1. Removes the background with rembg u2net.
2. Redraws the composite with Klein as a halftone card avatar in its card's duotone ink. The prompt is `plan.json`
   `duotone.prompt`, with 4 steps and guidance 1.0.
3. Puts the avatar on that card's front with `compose_card.py`.

[`run.py`](run.py) runs the full pass on the 60 dev images (12 people × 5 variants) and times each image.

## Run the full pass on a fresh clone (cmd)

Requirements:
- An NVIDIA GPU. 6 GB works, with weights streamed layer by layer.
- Git for Windows with Git LFS. The composites are embedded in `dataset/EME Persons Dataset.xlsx`, which is stored in
  LFS.
- [uv](https://docs.astral.sh/uv/).
- Internet on the first run: about 16 GB of Klein weights from Hugging Face, plus rembg's u2net.

Use cmd, not an MSYS2 shell (UCRT64 or MINGW64). MSYS2 starts with a minimal PATH that leaves out Windows programs,
so `uv`, `nvidia-smi` and Git LFS can be missing there even when they are installed.

If `where uv` finds nothing, install uv, then open a new cmd window so it is on the PATH. It installs to
`%USERPROFILE%\.local\bin`:

```cmd
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Then clone and run:

```cmd
git lfs install
git clone https://github.com/shaunlaclemence/flux-klein.git
cd flux-klein
git lfs pull
uv run flux_klein.py --check
uv run illustrator_v2/run.py
```

`flux_klein.py --check` confirms that PyTorch sees the GPU. It downloads nothing.

### Downloads

Before the clock starts, `run.py` makes sure the two models are on disk. It prints `Models ready in N s` when they are:
- rembg's u2net, 176 MB, to `%USERPROFILE%\.u2net\u2net.onnx`, checked against its md5.
- FLUX.2 [klein] 4B, about 16 GB, to the Hugging Face cache.

When a connection drops, the download resumes from where it stopped and retries, up to 100 times. Both models are
skipped once they are there, so the timings never include a download. If it still gives up, run the same command
again: it carries on from the partial files.

On a slow or unreliable link, download the models once on their own: start the one-image run below, let it get past
`Models ready`, then start the full pass.

To try one image first:

```cmd
uv run illustrator_v2/run.py --round v2-smoke --person P0001 --images baseline
```

Options:
- `--fresh-picks`: let iterate.py pick each card instead of using the dataset's (see below).
- `--round NAME`: the output round. The default is `v2-<date>-<time>`. It must be a new round, because a round that
  already has an image skips it.
- Anything else goes to `iterate.py duotone` unchanged: `--person P0001` (repeatable), `--images baseline headgear`,
  `--offload sequential`, `--size 1024`.

## What it records

While it runs, it prints iterate.py's own output, including `saved ... in N s, peak X GB` for each image. At the end it
prints a table with one row per image, then a summary.

| Column | Meaning |
|---|---|
| `gen_s` | Klein's generation time, as iterate.py measures it. It does not include the model load. |
| `total_s` | The whole image: background removal, generation and card compose. The first image also includes the model load and any first downloads. |
| `peak_gb` | Peak GPU memory |
| `ink`, `card` | The duotone ink and card front the image was given |

The summary has:
- the GPU, with one entry per GPU
- the time spent checking the models
- the model load time
- the first image's time
- the mean, median, min and max of the rest

Everything goes in `runs/<round>/`, which is gitignored:

| Path | Contents |
|---|---|
| `timings.csv` | One row per image |
| `timings_summary.txt` | The summary |
| `pass.log` | The full console output |
| `named/<file>_DUOTONE.png` | Klein's avatar |
| `named/<file>_CARD.png` | The card front |
| `manifest.jsonl` | iterate.py's record of each image: prompt, seed, model and seconds |
| `index.html` | The contact sheet |

## Same picks as the dataset

Before the pass starts, `run.py` copies each image's card from the V2 workbook (Dev pool, Details column) into
`runs/<round>/cards.json`. The ink is that card's colourway, so every image gets the same card and ink as the dataset.

Without this step, `iterate.py` picks a card at random (`--pick-seed`). That matches the dataset for 55 of the 60
images. The other 5 are baselines whose cards were picked in an earlier round: P0001, P0002, P0037, P0038 and P0040.
To let iterate.py pick anyway, pass `--fresh-picks`.

Seeds are each person's Image seed from the roster, so with the same card the avatars match too, up to GPU
nondeterminism.
