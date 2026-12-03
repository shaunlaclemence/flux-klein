# EME Illustrator simulator

[simulate.py](simulate.py) runs still frames through the EME persona-card illustrator the same way the app (hero-video, `Output/PersonaCard` + `Illustrator`) does:

1. Read the face mesh and pose (MediaPipe).
2. Crop to 4:5 with the app's own crop rules: strict, then loose head-and-shoulders, then centre.
3. Resize to 816×1024 and save as JPEG quality 92.
4. Make the seed from the card id, sha256 like the app's `seedFor`.
5. `POST /generate {images, seed, sizeInMP: 0.5}` to the `vidydocker/cardswap-q` container. The prompt, steps and white background come from the image, not the app.
6. Save the card as PNG.

The script's docstring maps each step to the app code it copies.

**Two things differ from the app:**
- **Frame choice.** The app scores candidate frames from the game recording and picks one. Here you pass the frame you want carded.
- **Landmarks.** The app runs ONNX ports of MediaPipe's models, and this script runs Python `mediapipe`, so landmarks can differ by a few pixels. The crop box can move slightly, but the request to the container matches the app's.

## One-shot setup prompt

Paste this into Claude Code on the machine with the GPU, after copying `simulate.py` there (the repo is private):

```text
Set up the EME persona-card illustrator on this PC and simulate the app's card generation.

1. Check the prerequisites and report anything missing instead of working around it:
   - an NVIDIA GPU (nvidia-smi): 24 GB of VRAM keeps all models on the GPU; less works but each card is slower
   - Docker Desktop with the WSL 2 backend running, and the GPU visible in containers:
     docker run --rm --gpus all ubuntu nvidia-smi
   - about 50 GB free on the Docker disk
   - uv (https://docs.astral.sh/uv/)
   - On a GPU with less than 24 GB, Docker needs more RAM than the default. If docker info shows a MemTotal under 20 GB,
     tell me to set memory=24GB and swap=16GB under [wsl2] in %USERPROFILE%\.wslconfig and run wsl --shutdown. Do not run
     wsl --shutdown yourself: it stops every container.
2. Pull and start the image. It is public on Docker Hub and about 46 GB.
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

## Manual use

```powershell
docker run -d --name imagegen-sim --gpus all -p 8010:8000 vidydocker/cardswap-q:latest
```

```powershell
uv run --python 3.12 --with mediapipe==0.10.21 --with pillow --with requests python illustrator/simulate.py path\to\frame.jpg
```

Options:
- `--card-id ID`: hash the seed from this card id. Use it to reproduce a real card.
- `--seed N`: use this seed directly.
- `--size-mp`: `illustrator.sizeInMP`, default 0.5.
- `--prompt "..."`: override the image's built-in prompt. The app never sends one.
- `--url`, `--out`: the service address and the output folder.

Outputs go to `illustrator/out/`, which is git-ignored:
- `_input.jpg`: exactly what was posted
- `_card.png`: the card
- `_side.jpg`: the input next to the card
- `_crop.json`: the crop box and kind, the seed and the timings

On a 6 GB RTX 3060 Laptop GPU a card takes about 22–26 s warm and 33–38 s for the first.

## Native Windows GPU

`native_windows.py` runs the PersonaCard service on the NVIDIA GPU through Windows PyTorch. Choose a dedicated runtime directory on a drive with space for the weights, temporary downloads and Python environment. The install command needs Git, uv, internet access and an NVIDIA driver compatible with CUDA 13.0. It downloads the three PersonaCard checkpoints, its headroom models and its ComfyUI nodes from the published image. It verifies the pinned manifest and compressed layer checksums. It checks out ComfyUI at `4ef23c3` and applies the image's BF16 text-encoder patch.

From the repository root in PowerShell, run the install once, then start the service:

```powershell
$runtime = '..\work\illustrator-setup'
uv run --python 3.12.16 --with requests python illustrator/native_windows.py install $runtime
python illustrator/native_windows.py serve $runtime
```

The service listens on `127.0.0.1:8010`. Press Ctrl+C in its terminal to stop it. Use `serve $runtime --port 8011` to select another port and pass the matching `--url` to the simulator.

In another terminal, send a frame and a different warm input through the same running process:

```powershell
uv run --python 3.12.16 --with mediapipe==0.10.21 --with pillow --with requests python illustrator/simulate.py first-frame.jpg second-frame.jpg
```

The native path uses the image's Qwen-Image-2.1-Turbo INT8 diffusion model, Qwen3-VL 8B INT8 encoder, BF16 VAE and three-step Euler schedule. The first request loads the models. Use distinct inputs to measure warm performance because the executor caches repeated inputs. The installer provisions the single-photo PersonaCard workflow.

## Put the output on a persona card

`compose_card.py` (repo root) takes an illustrator output (person on white), removes the white, fits the person to
the card's art window and layers it between the card front's background and foreground
(`references/persona_cards/<game>_front_bg.png` / `_front_fg.png`, split from the Illustrator template by
`split_fronts.py`).

```powershell
uv run --with pillow --with numpy --with scipy python compose_card.py illustrator/out/P0001_PF1-TKM_BASE_SYN_T01_card.png --card golf
```

`--card all` makes all 14 fronts; `--scale` and `--shift X Y` nudge the person; `--debug` also writes the cut-out.

## One command: photo in, persona card out

`persona_card.py` (repo root) does the whole thing in one run: removes the photo's background (rembg u2net),
has FLUX.2 [klein] 4B redraw it in one pass as the card avatar (halftone engraving in the chosen card's duotone
ink and cream, from the saved prompt in `plan.json` `duotone`, no style image), then assembles the card front
(card background, avatar, card foreground).

```powershell
uv run persona_card.py photo.png --card golf
```

```powershell
uv run persona_card.py photo.png --card "hoops there it is" winner --model klein-base-4b
```

`--card` takes a card's name, its title or a unique start (`hoops`), `random` or `all`. `--model` is `klein-4b`
(distilled, default, ~40 s a card on a 6 GB laptop GPU) or `klein-base-4b` (undistilled, ~25x slower). Output:
`<image>_<card>.png` and `<image>_<card>_avatar.png`, next to the image or in `--out`.
