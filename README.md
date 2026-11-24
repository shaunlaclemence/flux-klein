# FLUX.2 [klein] 4B: prompt iteration for the likeness test set

Finds the best prompt for each of the test plan's four shots, then generates the full set.

| File | What it is |
|---|---|
| `plan.json` | Players (fictional, with pool and skin-tone target) and the prompt variants per shot |
| `iterate.py` | The pipeline: `run`, `pick`, `batch`, `sheet`, `swap`, `edit` |
| `flux_klein.py` | Model loading and one-off generation |
| `runs/<round>/` | Images, `manifest.jsonl` log, and `index.html` contact sheet per round |
| `selected/` | The images you picked as references, plus `selected.json` |

## Real cabinet photos

The 15 source PNGs are in `references/cabinet_photos/`, split by whether a player is in the shot, then by pose, then by camera position. Every position faces the player. Left and right are as seen from the hoop looking at the player.

| Camera position | `no_person/` | `with_person/neutral/` | `with_person/pose/` (holding the ball) |
|---|---|---|---|
| `low_left/`: low, on the left side of the lane | 0617 | 0627 | 0633 |
| `high_left/`: high, on the left side of the lane | 0618 | 0629, 0630 | 0631, 0632 |
| `low_right/`: low, on the right side of the lane | 0615 | 0622 | 0634, 0635 |
| `high_right/`: high, on the right side of the lane | 0620 | 0626 | 0636 |

## Person swap round

`swap` makes one complete set per player and seed: a newly generated **portrait** of the persona, then that persona swapped into five real photos, with the rest of each photo kept the same.

| Slot | Kind | Image 1 (photo with the player) | Image 2 (same spot, empty) |
|---|---|---|---|
| `low_left` | neutral | 0627 | 0617 |
| `high_left` | neutral | 0629 | 0618 |
| `low_right` | neutral | 0622 | 0615 |
| `high_right` | neutral | 0626 | 0620 |
| `high_left_pose` | pose | 0631 | 0618 |

Image 3 is always the portrait. The slots, the photos they use, and the prompt variants (two for `neutral`, two for `pose`) are in the `swap` section of `plan.json`.

```powershell
uv run iterate.py swap --round s1 --player P001 --dry-run
uv run iterate.py swap --round s1 --player P001 --seeds 1 2
```

- Open `runs/s1/index.html` to compare. Pick and promote the best variant for a slot with `pick --round s1 --player P001 --shot high_left --variant 0 --seed 1 --promote`; that sets the best prompt for every slot of the same kind.
- Once both kinds are promoted, `--best` runs only the promoted prompts.
- `--portrait selected` reuses the player's picked portrait instead of generating a new one.
- `--slot` and `--variants` limit a run. `--size 768` explores faster (576×768 instead of 768×1024).

## Edit real cabinet photos

`edit_photos.py` passes each cabinet photo to FLUX.2 Klein as the first input and the fictional player's portrait as the second. Point `--photos` at the top folder for everything, or at any subfolder (for example `with_person/pose/high_left`) for just those photos. `cabinet_edits.json` labels them for insertion, replacement, or replacement while holding the ball. The edit instructions preserve the photographed angle and framing, and keep the placeholder's pose for replacement shots.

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
