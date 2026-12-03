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
