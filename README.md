# FLUX.2 [klein] 4B: prompt iteration for the likeness test set

Finds the best prompt for each of the test plan's four shots, then generates the full set.

| File | What it is |
|---|---|
| `plan.json` | Players (fictional, with pool and skin-tone target) and the prompt variants per shot |
| `iterate.py` | The pipeline: `run`, `pick`, `batch`, `sheet` |
| `flux_klein.py` | Model loading and one-off generation |
| `runs/<round>/` | Images, `manifest.jsonl` log, and `index.html` contact sheet per round |
| `selected/` | The images you picked as references, plus `selected.json` |

## Edit real cabinet photos

`edit_photos.py` passes each cabinet photo to FLUX.2 Klein as the first input and the fictional player's portrait as the second. The 15 source PNGs are in `references/cabinet_photos/`, split into one subfolder per camera angle:

| Folder | Camera angle | Photos |
|---|---|---|
| `a_centre_facing_arcade/` | Low behind the lane, roughly centred, looking straight up the lane toward the arcade machines. Clear view. | 0615, 0617, 0622, 0627, 0631, 0633 |
| `b_behind_frame_facing_arcade/` | Same direction, but the camera sits behind part of the cabinet (the clear "COMBO" panel and black frame, or the orange neighbouring cabinet in 0630), which crosses the foreground. | 0618, 0629, 0630, 0632 |
| `c_left_cage_facing_storage/` | From the left side of the lane with the cage mesh along the left edge, turned toward the storage area (wooden frames and pallets). 0635 is a close-up with the lane out of shot. | 0620, 0626, 0634, 0635, 0636 |

Point `--photos` at the top folder for everything, or at one angle folder for just that angle. `cabinet_edits.json` labels them for insertion, replacement, or replacement while holding the ball. The edit instructions preserve the photographed angle and framing, and keep the placeholder's pose for replacement shots.

On the existing NVIDIA CUDA setup, use the `edit` command.

```sh
uv run iterate.py edit \
  --photos references/cabinet_photos \
  --output /path/to/klein-edits \
  --only IMG_0618.png IMG_0634.png
```

On Apple Silicon, use MFLUX.

```sh
uv venv --python 3.13
uv pip install 'mflux==0.24.0'
.venv/bin/hf download mflux-community/flux2-klein-4b-mflux-q4 --local-dir /path/to/klein-model
.venv/bin/python edit_photos.py \
  --photos references/cabinet_photos \
  --model-path /path/to/klein-model \
  --output /path/to/klein-edits \
  --only IMG_0618.png IMG_0634.png
```

Omit `--only` to process all 15 photos. Add `--dry-run` to validate the inputs and see the edit plan without loading a model. The default identity is `selected/P001/portrait.png`. Use `--identity` to switch players and use a new output directory for a different identity, seed, or size. Rerunning in the same directory resumes by skipping existing PNGs. The source PNGs stay at full resolution and the edited files default to a 1024-pixel long edge.

## The loop

Shots build on each other: **portrait → gameplay → dim → alt**. For each shot:

1. **Run** every prompt variant for one or two development players. Use `--size 768` to explore faster.
   ```powershell
   uv run iterate.py run --round r1 --player P001 --player P002 --shot portrait --seeds 1 2 --size 768
   ```
2. **Review** `runs/r1/index.html` in a browser. Each image shows its prompt and the exact `pick` command.
   You can also ask Claude to review the round against the shot's goal.
3. **Refine.** Edit the variants in `plan.json`, or try a new prompt directly:
   ```powershell
   uv run iterate.py run --round r2 --player P001 --shot portrait --only-custom --prompt "close-up headshot of {person}, ..."
   ```
4. **Pick** the best image as that player's reference for the next shot, and `--promote` its prompt:
   ```powershell
   uv run iterate.py pick --round r2 --player P001 --shot portrait --variant 3 --seed 1 --promote
   ```

When all four shots have a promoted prompt, generate everyone in one go:

```powershell
uv run iterate.py batch --round final --seed 1
```

## Rules built in

- **Golden players stay out of tuning.** `run` refuses them; only `batch` generates them, with the promoted prompts.
- **Everything is logged.** Each image's player ID, pool, shot, model, prompt, seed, references, time and peak GPU memory go into `runs/<round>/manifest.jsonl`.
- **Nothing is redone.** The same prompt and seed in the same round is skipped, so you can rerun a command safely.

## Speed on the 6 GB laptop

About 3 minutes to load the model per command, then roughly 1–1.5 minutes per 1024 px image. Explore at 768 px, then confirm the winner at 1024.
