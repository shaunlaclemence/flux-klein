# EME persons dataset: how it is generated

This folder holds the synthetic-people dataset for the EME AI testing track. The dataset has 18 fictional people,
each in 5 variants. Every image is made locally with FLUX.2 [klein] 4B. This README covers the whole chain:
roster → stills → TKM camera composites → persona cards → review workbooks → stats.

The source is "EME AI Testing Track: Development and Testing Approach" (Nov 17, 2026), section 5.2 and Appendix A.
The roster workbook's README sheet lists every rule and assumption that the doc leaves open.

## The workbooks

| File | What it is | Made by |
|---|---|---|
| `EME Persons Dataset.xlsx` | The roster and its tracking sheets: Roster, Label sheet, Results, Composites, Coverage, Codes. It is the source of truth for people, prompts, seeds and file names. | `make_roster.py`, then columns R–V of Composites were added by hand (see the warning below) |
| `EME Persons Dataset V2.xlsx` | The review workbook. Dev pool and Golden pool sheets have one collapsible group per person, with every picture side by side. A Prompts sheet holds the duotone prompt. | `make_v2.py` |
| `EME Duotone Likeness Summary.xlsx` | A reviewer's likeness decisions for the 60 dev avatars: relaxed and earlier strict ratings, with reasons. Its Ratings sheet links to V2 column H. | Hand review |
| `EME Dev Stats.xlsx` | Dev pool stats, every number a formula over a Data sheet: likeness by variant, gender, age, Monk tone, ink, card and person. | `make_dev_stats.py` |

All `.xlsx` files are stored in Git LFS (`.gitattributes`). Never commit Excel lock files (`~$*`). `.gitignore` already
excludes them.

## The people

- **18 people:** 12 in the dev pool (4 per Monk band) and 6 in the golden pool (2 per band). The scope is cut to Monk
  bands 1, 5 and 10. The people kept are the same, with the same IDs, as in the full 60-person roster.
- **5 images each:** baseline, accessory, headgear, expression 1 and expression 2. That gives 90 images: 60 dev and
  30 golden.
- **File names** follow doc 2.3, `Person_Camera_Variant_Source_Take`, for example `P0001_PF1_ACC-GLASSES_SYN_T01`.
  - The TKM camera composite of a still adds `-TKM` to the camera: `P0001_PF1-TKM_ACC-GLASSES_SYN_T01`.
  - The variant codes are on the roster's Codes sheet.
- **Seeds:** the roster seed (20261126) rebuilds the same people. Each person also has their own Image seed (Roster
  sheet), so every image regenerates exactly.
- **V2 renumbering:** V2 numbers the people per pool, dev P0001–P0012 and golden G0001–G0006. The blue person row
  keeps the roster ID, which the file names use. So V2's P0012 is roster person P0040.

### The golden pool stays out of tuning

Golden people are held out for the final test. `iterate.py` refuses golden IDs in every tuning command (`run`,
`roster`, `composite`, `tkmview`, `duotone`). Generate them only with frozen prompts, never while iterating on a
prompt.

## Requirements

- An NVIDIA GPU with a recent driver.
  - A 6 GB laptop GPU works: weights stream layer by layer (sequential offload), at about 30–60 s an image.
  - 16 GB or more uses the faster model offload.
- [uv](https://docs.astral.sh/uv/). Every script runs with `uv run`, which installs its own dependencies.
- About 16 GB for the FLUX.2 [klein] 4B weights, downloaded from Hugging Face on the first run. Check the setup with:

  ```powershell
  uv run flux_klein.py --check
  ```
- For composites only, the real TKM camera frame `references/tkm_camera/frame_2026-11-30_1706_1x1.png`. It shows a
  real person, so it is gitignored and kept local. Get it from someone who has it.

## Generating the dataset, step by step

Run everything from the repo root. Generated images go to `runs/<round>/`, which is gitignored and local to each
machine:

| Path | Contents |
|---|---|
| `runs/<round>/manifest.jsonl` | One line per image: person ID, pool, condition, model, prompt and seed, as the test plan requires |
| `runs/<round>/named/` | Copies under their dataset file names. Later steps always take the newest named copy across all rounds. |

Each command also prints a contact sheet for the round. Name each round after what it is for (`p3`, `t5`, `d2`...).

### 1. Roster workbook

```powershell
uv run --with openpyxl --with pillow python dataset/make_roster.py "dataset/EME Persons Dataset.xlsx" --tones 1 5 10
```

- This builds the Roster, Label sheet, Results, Composites, Coverage and Codes sheets. Results and Composites show
  whatever `runs/` holds.
- Rebuilding keeps the hand-entered columns (labeller entries and reviews).
- Afterwards, open the workbook in Excel and save it once. The prompts are formulas, and `iterate.py` reads their
  saved values.

> **Warning:** do not rebuild this workbook without the machine that made the composites.
> - Columns R–V of the Composites sheet were added by hand: the Klein 4B BF16 composite, the EME persona card, a Qwen
>   Edit comparison and timings.
> - Most of those pictures were generated on another machine, and this workbook is their only copy in the repo.
>   `make_v2.py` and `iterate.py duotone` read them from here.
> - `make_roster.py` does not write those columns, so a rebuild drops them.

### 2. Studio stills (Prompts A and B)

```powershell
uv run iterate.py roster --round p3 --person P0001 --images baseline accessory headgear expression
```

- The baseline is made from Prompt A, a waist-up studio photo, at 16:9, 1024×576.
- Each variant is a Prompt B edit of that baseline, so exactly one thing changes.
  - `expression` makes both expressions.
  - `--dry-run` prints the prompts without loading the model.
  - Without `--person`, it makes the first 5 people.
- To check skin-tone drift against the Monk swatches, run the command below. Its measurements feed the Results
  sheet.

  ```powershell
  uv run iterate.py skin
  ```

### 3. TKM camera composites (Prompt C)

```powershell
uv run iterate.py composite --round t5 --person P0001 --images baseline headgear accessory "expression 1" "expression 2"
```

This swaps each still's person into the real TKM cabinet camera frame, then runs the face pass. The face pass redraws
the face from the still so the likeness holds, and removes the black corners that Klein adds.

- The swap and face-pass prompts, and the per-person seed overrides, are in `plan.json` under `tkm_view`.
- `tkmview` is the older approach: it generates the camera view from the still alone, with no real frame.

### 4. EME persona cards (the app's illustrator)

Run each composite through the EME app's illustrator with `illustrator/simulate.py`, and put the card in the
Composites sheet's "EME persona card" column. See [illustrator/README.md](../illustrator/README.md).

### 5. Duotone avatars and card fronts

```powershell
uv run iterate.py duotone --round d3
```

The default is the whole dev pool, all 5 images, drawn from the Klein 4B BF16 composite in the roster's Composites
sheet. `--source portrait` uses the studio still instead. For each image:

1. rembg (u2net) removes the background.
2. Klein 4B redraws the image as a halftone engraving in one card's duotone ink and cream.
   - It uses one prompt for every image, in `plan.json` `duotone.prompt`; only `{ink}` changes.
   - It uses no style image.
3. `compose_card.py` puts the avatar on that card's front.

Each image gets a random card (`--pick-seed`), and the ink is that card's colourway. The picks are saved in
`runs/<round>/duotones.json` and `cards.json`, so a rerun keeps them. The outputs are
`named/<file>_DUOTONE.png` and `named/<file>_CARD.png`.

To rerun this whole pass and time each image, use Illustrator v2: [illustrator_v2/README.md](../illustrator_v2/README.md).

### 6. Review workbook (V2)

```powershell
uv run --with openpyxl --with pillow python dataset/make_v2.py
```

- **What it shows:** for each variant, the portrait still, the Klein 4B BF16 composite, the EME persona card, the
  duotone avatar and the card front.
- **Where the pictures come from:** always the newest copies in `runs/*/named/`. A composite or card that is only in
  the roster workbook is taken from there.
- **Details column:** the variant detail, the duotone ink and the card.
- **Prompts sheet:** the duotone prompt and inks, copied from `plan.json`.
- **Likeness (relaxed) column (H):** a reviewer entered these. Keep them when you rebuild.

### 7. Stats

```powershell
uv run --with openpyxl python dataset/make_dev_stats.py
```

- This copies the 60 dev rows from V2 into the Data sheet of `EME Dev Stats.xlsx`. It also takes the earlier strict
  rating from the likeness summary.
- It builds the Overview, Breakdowns and People sheets from formulas. Editing a rating in Data updates every number.
- openpyxl saves formulas without values. Open the workbook in Excel and save it once, or the values stay blank in
  previews.

## Sharing on OneDrive

The team opens the workbooks from the shared OneDrive / SharePoint folder. Copying a new version over a workbook that
someone has open in Excel (desktop or browser) does not stick: Excel's co-authoring saves the old version back within
a minute and reports a merge conflict.

To update a shared workbook:

1. Check the workbook is closed everywhere, including Excel in a browser tab.
2. Check whether the cloud copy has edits of its own: compare its cell values with the version that was last copied
   up.
3. Copy the new version, then watch its size for 5 minutes.
4. If it reverts, stop overwriting it. Upload the new version under a temporary name, rename the old file to
   `... (old).xlsx`, then rename the new one into place.

## Scripts

| Script | Role |
|---|---|
| `make_roster.py` | Builds the roster workbook (`--seed`, `--tones`, `--keep`, `--previews`) |
| `make_v2.py` | Builds the V2 review workbook from the roster and `runs/` |
| `make_dev_stats.py` | Builds the stats workbook from V2 (`[V2.xlsx] --summary --out`) |
| `../iterate.py` | Generation: `roster`, `skin`, `composite`, `tkmview`, `duotone`, plus the older `run` / `pick` / `batch` / `illustrate` prompt-tuning commands |
| `../flux_klein.py` | Loads FLUX.2 [klein] 4B (distilled or base) and generates one image; `iterate.py` uses it |
| `../plan.json` | Every prompt that is not on the roster: `tkm_view`, `duotone`, `illustrate`, and defaults |
