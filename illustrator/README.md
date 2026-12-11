# EME persona card illustrator

The EME app turns the best frame of a game into an illustrated persona card. This folder reproduces that card
generation offline, and the repo root has the tools that put an illustration on a printed card front.

| I want to... | Use |
|---|---|
| See exactly what the app's illustrator makes from a frame | [`simulate.py`](simulate.py) with the `vidydocker/cardswap-q` container ([Run the app's illustrator](#run-the-apps-illustrator)) |
| Card all 60 dev composites and time each one | [`run_pass.py`](run_pass.py) ([The full pass](#the-full-pass-all-60-dev-composites-timed)) |
| Run the same illustrator without Docker, on a Windows GPU | [`native_windows.py`](native_windows.py) ([Native Windows GPU](#native-windows-gpu)) |
| Put an illustration (person on white) on a card front | [`compose_card.py`](../compose_card.py) ([Put an illustration on a card](#put-an-illustration-on-a-card)) |
| Go from a photo to a finished duotone card front in one command | [`persona_card.py`](../persona_card.py) ([Photo in, card out](#photo-in-card-out-flux2-klein-duotone)) |

The dataset's "EME persona card" pictures come from the first route, and its duotone avatars and card fronts from the
last. [dataset/README.md](../dataset/README.md) has the whole dataset pipeline.

## What the app does

The app is hero-video, at `Output/PersonaCard` and `Illustrator`. Here is what it does, and how
[`simulate.py`](simulate.py) matches each step:

1. **Read the face mesh and pose with MediaPipe.** The app runs ONNX ports of MediaPipe's models. The script runs
   Python `mediapipe` 0.10.21, so landmarks can differ by a few pixels.
2. **Crop to 4:5** with the app's crop rules (`portrait_crop.ts`). It tries a strict crop first, then a loose
   head-and-shoulders crop, then a centre crop. The script ports this line for line.
3. **Resize** to 816×1024 and save as JPEG quality 92. Same in the script.
4. **Make the seed** from the card ID, sha256 like the app's `seedFor`. Same in the script.
5. **Request the card:** `POST /generate {images: [jpeg], seed, sizeInMP: 0.5}`. The prompt, steps and white
   background are built into the image, not sent by the app. The script sends the same request.
6. **Store the answer as PNG.** Same in the script.

The script's docstring maps each step to the app code it copies.

Two things differ:
- **Frame choice.** The app scores the candidate frames from the game recording and picks one. With the script, you
  pass the frame you want carded.
- **One body per frame.** The script's pose model sees one body, while the app takes the most central of several. Use
  frames with one player in them.

## What is in the illustrator image

The illustrator is `vidydocker/cardswap-q:latest`, public on Docker Hub, about 20 GB, built 2026-11-05.

- **Service:** ComfyUI at commit `4ef23c3`, run in-process by `/app/api.py` on port 8000.
  - `GET /health`
  - `POST /generate`, with the options `lora: "bfs"`, `paste_back`, `headroom` and `preview`.
  - The app sends only `images`, `seed` and `sizeInMP`.
- **Models:**

  | Model | Role | Size |
  |---|---|---|
  | `qwen_image_2.1_turbo_int8_convrot` | Diffusion model | 7.3 GB |
  | `qwen3vl_8b_int8_convrot` | Text and image encoder | 9.4 GB |
  | `qwen_image_2.1_vae_bf16` | VAE | 0.7 GB |
  | `bfs_head_v1.1_qwen_2.1` | Head-swap LoRA, used for card swaps | 0.3 GB |

  It runs a three-step Euler schedule.
- **App code:**
  - `headroom.py` (u2netp + YuNet) checks the space above the head.
  - `paste_back.py` (SegFormer face parsing) pastes the face back for card swaps.
  - `api_store.py`, and the ComfyUI nodes `api_nodes.py` and `fast_qwen21.py`.

## Run the app's illustrator

### One-shot setup prompt

Paste this into Claude Code on the machine with the GPU, after copying `simulate.py` there (the repo is private):

```text
Set up the EME persona-card illustrator on this PC and simulate the app's card generation.

1. Check the prerequisites and report anything missing instead of working around it:
   - an NVIDIA GPU (nvidia-smi): 24 GB of VRAM keeps all models on the GPU; less works but each card is slower
   - Docker Desktop with the WSL 2 backend running, and the GPU visible in containers:
     docker run --rm --gpus all ubuntu nvidia-smi
   - about 40 GB free on the Docker disk
   - uv (https://docs.astral.sh/uv/)
   - On a GPU with less than 24 GB, Docker needs more RAM than the default. If docker info shows a MemTotal under 20 GB,
     tell me to set memory=24GB and swap=16GB under [wsl2] in %USERPROFILE%\.wslconfig and run wsl --shutdown. Do not run
     wsl --shutdown yourself: it stops every container.
2. Pull and start the image. It is public on Docker Hub and about 20 GB.
   Pick a free host port, 8010 unless it is taken:
     docker pull vidydocker/cardswap-q:latest
     docker run -d --name imagegen-sim --gpus all -p 8010:8000 vidydocker/cardswap-q:latest
   Wait for GET http://127.0.0.1:8010/health to answer 200. The models load on the first /generate, not at start.
3. Put simulate.py in a folder named illustrator/, then run it on the frames I give you, or on any photo of one person
   if I gave none:
     uv run --python 3.12 --with mediapipe==0.10.21 --with pillow --with requests python illustrator/simulate.py FRAME [FRAME ...]
   Add --url http://127.0.0.1:<port> if you used a port other than 8010.
4. Show me each illustrator/out/<name>_side.jpg (the app's input next to the card).
   Report the crop kind, the seed and the gen seconds that each run prints.
   The first card includes the model load; quote the warm times separately.
Leave the container running and tell me how to stop it: docker stop imagegen-sim
```

### Manual use

Start the container. It uses port 8010, because arcadeos uses 8000:

```powershell
docker run -d --name imagegen-sim --gpus all -p 8010:8000 vidydocker/cardswap-q:latest
```

Then card a frame. Use Python 3.12, because mediapipe 0.10.21 has no 3.13 build:

```powershell
uv run --python 3.12 --with mediapipe==0.10.21 --with pillow --with requests python illustrator/simulate.py path\to\frame.jpg
```

Options:
- `--card-id ID`: hash the seed from this card ID, to reproduce a real card. The default is the file name.
- `--seed N`: use this seed directly.
- `--size-mp`: `illustrator.sizeInMP`, default 0.5.
- `--prompt "..."`: override the image's built-in prompt. The app never sends one.
- `--url`, `--out`: the service address and the output folder.

Outputs go to `illustrator/out/`, which is gitignored:

| File | Contents |
|---|---|
| `<name>_input.jpg` | Exactly what was posted |
| `<name>_card.png` | The card |
| `<name>_side.jpg` | The input next to the card |
| `<name>_crop.json` | The crop box and kind, the seed and the timings |

On a 6 GB RTX 3060 Laptop GPU a card takes about 22–26 s warm, and 33–38 s for the first one. The container holds
about 4.4 GB of VRAM while it runs. Stop it before running FLUX.2 [klein] on a small GPU:

```powershell
docker stop imagegen-sim
```

### The full pass: all 60 dev composites, timed

[`run_pass.py`](run_pass.py) runs the illustrator on the dataset's 60 dev composites and times each card:

1. Takes each composite from the Composites sheet of `dataset/EME Persons Dataset.xlsx`. They are the "Klein 4B BF16
   with face pass" pictures. A fresh clone needs Git LFS for this (`git lfs pull`).
2. Runs `simulate.py` on all 60.
3. Prints one line per image, with gen and wall seconds and the crop, then a summary: the GPU, the first card (which
   includes the model load), and the warm cards' mean, median, min and max.

Start the illustrator (container or native), then run this from the repo root:

```powershell
uv run --python 3.12 --with mediapipe==0.10.21 --with pillow --with requests --with openpyxl python illustrator/run_pass.py
```

Options:
- `--limit N`: run only the first N images, as a smoke test.
- `--url`, `--out`: the service address and the output folder.

Outputs go to `illustrator/out/`:
- `frames/`: the extracted composites.
- The usual four files per card.
- `timings.csv`: one row per image.
- `timings_summary.txt`: the summary.

The service caches repeated inputs. Restart it before a pass you want timed, or the cards come back cached in under
a second. The script warns when that happens.

## Native Windows GPU

`native_windows.py` runs the same PersonaCard service on the NVIDIA GPU through Windows PyTorch, with no Docker.

Requirements:
- Git, uv, internet access, and an NVIDIA driver compatible with CUDA 13.0.
- A dedicated runtime directory on a drive with space for the weights, temporary downloads and the Python environment.

What the install does:
- Downloads the three PersonaCard checkpoints, the headroom models and the ComfyUI nodes from the published image, and
  verifies the pinned manifest and the compressed layer checksums.
- Checks out ComfyUI at `4ef23c3` and applies the image's BF16 text-encoder patch.
- Provisions the single-photo PersonaCard workflow.

From the repo root, run the install once, then start the service:

```powershell
$runtime = '..\work\illustrator-setup'
uv run --python 3.12.16 --with requests python illustrator/native_windows.py install $runtime
python illustrator/native_windows.py serve $runtime
```

The service listens on `127.0.0.1:8010`; press Ctrl+C in its terminal to stop it. For another port, use
`serve $runtime --port 8011` and pass the matching `--url` to the simulator.

The first request loads the models. The executor caches repeated inputs, so measure warm speed with distinct frames:

```powershell
uv run --python 3.12.16 --with mediapipe==0.10.21 --with pillow --with requests python illustrator/simulate.py first-frame.jpg second-frame.jpg
```

## The card fronts

There are 14 persona cards, one per game: Hoops There It Is, Torque Of The Town, Grab n Go, Putt Your Luck, Pop
Fiction, Punchline, Pour Decisions, Rat Pack, Class Dismissed, Winner, Mid Range, Loser, Golf and Kids. Their layers
are in [`references/persona_cards/`](../references/persona_cards/), at 300 dpi (4725×7087):

| File | Contents |
|---|---|
| `<card>_front_bg.png` | Background: the frame card, colour gradient, sunburst, halftone vignettes and grunge texture |
| `<card>_front_fg.png` | Foreground, drawn over the person: the art window border, logo, stars, name plate, name tab and game icon |
| `<card>_front_window.png` | Greyscale mask of the art window; the person is clipped to it |
| `<card>_back.png` | The card back |
| `duotones.json` | Each card's title, files, sources and duotone colours |

[`split_fronts.py`](../references/persona_cards/split_fronts.py) makes the front layers from the designers' template
zip, `Persona Card Templates_2026-11-24.zip`, which contains `NYC.Showdown.ArchetypeCards.2026.Templates.ai`:

```powershell
uv run --with pymupdf --with pikepdf --with pillow --with numpy python references/persona_cards/split_fronts.py "path\to\Persona Card Templates_2026-11-24.zip"
```

The .ai file's own layers don't separate the artwork, so the script sorts each front's drawing objects into background
and foreground. It checks that background plus foreground rebuilds the flattened front.

Each card's duotone ink is in `plan.json` under `duotone.cards`. The colourways come from the template's design PDF:

| Ink | Cards |
|---|---|
| Blue | Hoops There It Is, Torque Of The Town, Grab n Go, Punchline |
| Pink | Pour Decisions, Putt Your Luck |
| Dark red | Pop Fiction, Mid Range |
| Navy | Rat Pack |
| Dark green | Class Dismissed, Golf |
| Red | Loser |
| Green | Winner, Kids |

## Put an illustration on a card

[`compose_card.py`](../compose_card.py) takes an illustration of a person on a flat white background, such as the
illustrator's `_card.png`, and builds the card front from it:

1. **Removes the white.**
   - Near-white connected to the top edge is background. It seeds from the top only, so white clothing at the bottom
     and sides stays.
   - Large, flat enclosed white areas, such as the gap between an arm and the body, are removed too.
   - Edges get soft alpha with the white taken out of their colour, so no white fringe shows.
2. **Fits the person** to the art window's width, bottom-aligned, with a 12% top margin.
3. **Layers it:** card background, then the person clipped to the window, then the card foreground.

```powershell
uv run --with pillow --with numpy --with scipy python compose_card.py illustrator/out/P0001_PF1-TKM_BASE_SYN_T01_card.png --card golf
```

Options:
- `--card all`: makes all 14 fronts.
- `--width 0`: full size. The default is 2362 px wide, half size.
- `--scale` and `--shift X Y`: nudge the person.
- `--tolerance`: how close to white counts as background.
- `--debug`: also writes the cut-out on grey, to check the background removal.

Output: `<image>_<card>.png`, next to the image or in `--out`.

## Photo in, card out: FLUX.2 [klein] duotone

[`persona_card.py`](../persona_card.py) makes a finished card front from any photo of one person, in one run:

1. **Remove the background:** rembg u2net. rembg's default model, BRIA RMBG 2.0, is non-commercial, so the script
   names u2net explicitly.
2. **Redraw the photo:** FLUX.2 [klein] 4B redraws it in one pass as the card avatar, a halftone engraving in the
   card's duotone ink and pale cream.
   - The prompt is `plan.json` `duotone.prompt`, the same one used for the dataset's 60 avatars.
   - It uses no style image.
3. **Assemble the card:** card background, avatar and card foreground, via `compose_card.py`.

```powershell
uv run persona_card.py photo.png --card golf
```

```powershell
uv run persona_card.py photo.png --card "hoops there it is" winner --model klein-base-4b
```

Options:
- `--card`: a card's name, its title, a unique start (`hoops`), `random` or `all`. Several cards share one model load.
- `--model`:
  - `klein-4b`: distilled, 4 steps, guidance 1.0. The default, about 40 s a card on a 6 GB laptop GPU after loading.
  - `klein-base-4b`: undistilled, 50 steps, guidance 4.0, about 25 times slower.
  - Both are Apache 2.0. `--steps` and `--guidance` override the model's defaults.
- `--seed`: the default comes from the image's contents, so reruns match.
- `--size`: the avatar's long edge, default 1024.
- `--width`: card width in px. The default, 0, is full size.
- `--offload`: how weights are kept on the GPU, default `auto`.

Output: `<image>_<card>.png` (the card) and `<image>_<card>_avatar.png` (Klein's drawing), next to the image or in
`--out`.

Known limits of the prompt:
- Deep and medium skin tones come out lighter, drawn mostly in cream.
- The distilled model ignores negations, so the prompt never mentions what to leave out. Naming glasses, even as "no
  glasses", adds them.
- Raised fists and closed eyes are sometimes lost. That caused all four of the dev pool's likeness No ratings.
