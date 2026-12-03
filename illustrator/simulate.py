"""Simulate the EME Illustrator (hero-video src/Modules/Illustrator) on any photos.

Does what the app does, without the app:
  1. Crop the photo to 4:5 around the face (like PersonaCard's portrait crop; a centred 4:5 crop when no face is found)
     and resize it to the card input, 816 x 1024 JPEG.
  2. POST /generate {images: [jpeg], seed, sizeInMP: 0.5} to the cardswap-q container, as the app does. The seed is the
     first 4 bytes of sha256(card id), as in PersonaCard's seedFor(); the prompt is the image's own DEFAULT_PROMPT.
  3. Save the input, the card and a side-by-side next to each other, and print the timing headers.

Start the container first (port 8010, since arcadeos uses 8000):
    docker run -d --name imagegen-sim --gpus all -p 8010:8000 vidydocker/cardswap-q:latest
Then:
    uv run --with pillow --with opencv-python-headless --with requests python illustrator/simulate.py PHOTO [PHOTO ...]
Options: --url, --out, --seed N (instead of the card-id hash), --prompt "..." (override the image's prompt).
"""
import argparse
import base64
import hashlib
import io
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import requests
from PIL import Image

CARD_W, CARD_H = 816, 1024


def face_box(im):
    """The largest face as (x, y, w, h), or None. OpenCV's bundled Haar cascade: rough, but enough to place the crop."""
    gray = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2GRAY)
    det = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    faces = det.detectMultiScale(gray, 1.1, 5, minSize=(gray.shape[0] // 12,) * 2)
    return max(faces, key=lambda f: f[2] * f[3]) if len(faces) else None


def card_input(im):
    """A 4:5 crop around the face (face about a third of the crop's height, hair kept), resized to 816 x 1024."""
    W, H = im.size
    f = face_box(im)
    if f is None:
        h = min(H, int(W * 5 / 4)); w = int(h * 4 / 5); x, y = (W - w) // 2, (H - h) // 2
    else:
        fx, fy, fw, fh = f
        h = min(H, int(fh * 3.0)); w = min(W, int(h * 4 / 5)); h = int(w * 5 / 4)
        x = int(min(max(0, fx + fw / 2 - w / 2), W - w))
        y = int(min(max(0, fy - fh * 0.6), H - h))
    return im.crop((x, y, x + w, y + h)).resize((CARD_W, CARD_H), Image.LANCZOS)


def seed_for(card_id):
    return int.from_bytes(hashlib.sha256(card_id.encode()).digest()[:4], "big")


def wait_healthy(url, timeout=600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            r = requests.get(url + "/health", timeout=5)
            if r.ok:
                return
        except requests.RequestException:
            pass
        time.sleep(5)
    sys.exit(f"{url}/health did not answer 200 within {timeout}s (docker logs imagegen-sim)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("photos", nargs="+")
    ap.add_argument("--url", default="http://127.0.0.1:8010")
    ap.add_argument("--out", default="illustrator/out")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--prompt")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    wait_healthy(a.url)
    for p in map(Path, a.photos):
        inp = card_input(Image.open(p).convert("RGB"))
        buf = io.BytesIO(); inp.save(buf, "JPEG", quality=90); jpeg = buf.getvalue()
        seed = a.seed if a.seed is not None else seed_for(p.stem)
        body = {"images": [base64.b64encode(jpeg).decode()], "seed": seed, "sizeInMP": 0.5}
        if a.prompt:
            body["prompt"] = a.prompt
        t0 = time.time()
        r = requests.post(a.url + "/generate", data=json.dumps(body), headers={"content-type": "application/json"},
                          timeout=900)
        wall = time.time() - t0
        if not r.ok:
            print(f"{p.name}: HTTP {r.status_code} {r.text[:300]}"); continue
        card = Image.open(io.BytesIO(r.content)).convert("RGB")
        (out / f"{p.stem}_input.jpg").write_bytes(jpeg)
        (out / f"{p.stem}_card.jpg").write_bytes(r.content)
        side = Image.new("RGB", (CARD_W * 2, CARD_H), "white")
        side.paste(inp, (0, 0)); side.paste(card.resize((CARD_W, round(card.height * CARD_W / card.width))), (CARD_W, 0))
        side.save(out / f"{p.stem}_side.jpg", quality=88)
        print(f"{p.name}: seed {seed}, card {card.width}x{card.height}, wall {wall:.1f}s, "
              f"gen {r.headers.get('X-Generation-Seconds')}s, cache {r.headers.get('X-Image-Cache')}")


if __name__ == "__main__":
    main()
