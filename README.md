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

## Persona card references

From `Persona Card Templates_2026-11-24.zip` (Swingers Persona Card Templates):

- `references/poses/`: the two reference poses for the final test, the `Illustrations/Green.png` (`pose_1.png`, finger to lips) and `Green 2.png` (`pose_2.png`, one-handed dunk) illustrations converted to greyscale. The transparent background is kept.
- `references/persona_cards/<game>_front.png` and `<game>_back.png`: the 14 card designs from `PNG/`, at full size and byte-identical to the zip. `<game>` is the card's name in lower case with underscores, such as `torque_of_the_town`.
- `references/persona_cards/duotones.json`: each card's duotone pair, the `top` and `bottom` colours of the gradient behind the art. They're measured on the front, where the stat boxes don't hide the gradient; front and back use the same pair. The values are sampled from the PNGs, so they're approximate, not the design file's swatches.

## Synthetic people roster

`dataset/EME Persons Dataset.xlsx` is the roster for the first test set in the EME AI testing doc (section 5.2): 60 fictional adults, 40 dev and 20 golden, balanced across Monk band, height, accessory, headgear, expression, gender and age. Its label sheet has one row per image (300: baseline, accessory, headgear and two expressions per person) with the file name and prompts, and its coverage sheet checks the counts. `dataset/make_roster.py` rebuilds it with a fixed seed:

```powershell
python dataset/make_roster.py "dataset/EME Persons Dataset.xlsx" --tones 1 5 10
```

Open the result in Excel once and save it, so the formulas get their values.

- **Current scope: Monk bands 1, 5 and 10 only (`--tones 1 5 10`).** That gives 18 people (12 dev, 4 per band; 6 golden, 2 per band) and 90 images. They are the same people, with the same IDs, as in the full 60-person roster for those bands. Ages and variants are rebalanced for the smaller pools, and anyone whose baseline is already generated keeps everything that shapes it. At this size the golden pool is below the doc's minimums, which the coverage sheet marks "Below doc minimum". Leave out `--tones` for the full 60.
- `--seed N` builds a different roster; the same seed always rebuilds the same people.
- Each person has an exact age, with visible age cues in the prompt from 30 up (the cues are on the Codes sheet), and their own image seed.
- No two people in a pool share a hairstyle, and no two of the same gender in a Monk band share a heritage.
- The Roster sheet's last column shows a thumbnail of each person's newest generated baseline from `runs/*/named/`. Rebuild to refresh it.
- The **Results** sheet has one row per planned image. Each row shows whether the image has been generated, plus its round, time, seed, a preview and its measured Monk band. Yellow columns are for the reviewer: Pass / Regenerate / Fail, issues and reviewer name.
- A rebuild keeps everything typed into the yellow columns (Results review and the Label sheet's labelling columns), matched by file name. Save the workbook in Excel before rebuilding, and close it first, or the rebuild can't overwrite it.

Generate people from the roster with `roster`. It reads the prompts from the workbook and uses each person's image seed:

```powershell
uv run iterate.py roster --round p2 --first 5
uv run iterate.py roster --round p2 --person P0002 --person P0003
uv run iterate.py roster --round p2 --first 5 --images baseline accessory headgear expression
```

- The default is the baseline only (Prompt A). Accessory, headgear and expression images are Prompt B edits of the baseline, so only one thing changes.
- Each image is also copied to `runs/<round>/named/` under its roster file name, e.g. `P0001_PF1_BASE_SYN_T01.png`.
- Golden-pool people are refused, as they must stay out of tuning.
- Each image's skin tone is measured against Google's Monk swatches when it's made. `uv run iterate.py skin` prints the measurements for everyone. Studio lighting squeezes faces toward the middle of the scale, so the measurement is a flag; the two-person rating decides.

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
- `--slot` and `--variants` limit a run; `--variants neutral=6 pose=3` sets one prompt per kind. `--size 768` explores faster (576×768 instead of 768×1024).
- `--random-neutral 2 --random-pose 1` swaps into randomly picked photos from `with_person/` instead of the five slots, spread across camera angles. The same `--random-seed` picks the same photos again.
- `--portrait-file P001=path/to/portrait.png` uses a specific portrait instead of generating one.

### Face pass

In these photos a face is only 55–110 px tall, too small for the 4-step model to draw clean eyes or hold the likeness. `facefix` redraws each face at 1024 px from the player's portrait, then blends it back:

```powershell
uv run iterate.py facefix --round s2
```

1. OpenCV face detectors find the face. Their stray hits are dropped by voting.
2. A crop about 6× the face width is scaled up to 1024 px. With a smaller crop, Klein re-frames the face as a new front-facing headshot.
3. Klein redraws only the face with the `swap.face_fix` prompt from `plan.json`, keeping the head turn and framing.
4. The redrawn face is aligned to the original face and blended in with a soft oval edge, matching the original colour. If the face can't be found or doesn't line up, the redraw isn't used.

The result is saved next to the swap as `<name>_f<hash>.png`, and the raw redraw goes in `<shot>_face/`. `--player` and `--shot` limit a run.

## Pose illustrations

`illustrate` draws a player into each greyscale reference pose in `references/poses/`. It keeps the illustration's art style and pose, and swaps in the player's own face, hair and clothes:

```powershell
uv run iterate.py illustrate --round i2 --photo P001=runs/s2/P001/low_right_0622/<face-passed swap>.png
```

- Give one `--photo` per player. A face-passed swap works well, because it shows the face and the outfit.
- Use the pose and one photo only. Adding the portrait as a third reference (`--portrait-file`) makes Klein re-compose the figure instead of keeping the pose.
- The prompt and the per-pose descriptions are under `illustrate` in `plan.json`. The output is 1024×1536, about 2 minutes per image.
- Each result also gets a `_grey.png` copy. It's converted to greyscale, with its darkest ink and middle grey moved to the reference's, so all the drawings share one tonal range. The background is white, not transparent.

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
