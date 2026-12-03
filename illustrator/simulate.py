"""Simulate EME's persona-card illustration (hero-video, Output/PersonaCard + Illustrator) on still frames.

What the app does to the winning frame of a game, step by step, and what this script does in its place:

  app (hero-video main @ 01d805a)                          here
  ------------------------------------------------------   ----------------------------------------------------------
  Score's face worker: BlazeFace short-range + 478-point   mediapipe 0.10.21 FaceMesh (refine_landmarks: 478 points,
  face mesh, ONNX ports of MediaPipe's models               same model family; landmarks can differ by a few pixels)
  Score's pose worker: MediaPipe pose, 33 points            mediapipe Pose (model_complexity 1), one body per frame
  job.ts evidenceOf: mesh = landmarks 10/152/234/454,       the same (meshOf, centralBody)
    body = the most central one
  portrait_crop.ts portraitCropWithUncertainty, with the    ported line for line (portrait_crop below), same defaults
    PersonaCard config crop defaults (0.7/0.4/0.5/belly/
    0.5/80)
  refused -> looseCrop (head and shoulders), no face ->     the same order: strict, loose, centre
    centreCropOf
  image_ops.ts cropBoth: the box drawn at 816x1024 on a     the box resized to 816x1024 (bilinear), JPEG quality 92
    canvas, JPEG quality 92
  job.ts seedFor: sha256(cardId), first 4 bytes, big end    the same, from --card-id (default: the file's stem)
  Illustrator: POST /generate {images: [jpeg], seed,        the same body, the same single content-type header
    sizeInMP: 0.5}; the image owns prompt and steps
  cardAsPng: the answer stored as PNG                       saved as <name>_card.png

Not simulated: choosing the frame (the app scores candidate frames from the game's recording and picks one); give
this script the frame you want carded. Pose sees one body per frame (the app can see several and takes the central
one), so use frames with one player in them.

Start the container first (8010, since arcadeos uses 8000), then run (Python 3.12: mediapipe 0.10.21 has no 3.13 build):
    docker run -d --name imagegen-sim --gpus all -p 8010:8000 vidydocker/cardswap-q:latest
    uv run --python 3.12 --with mediapipe==0.10.21 --with pillow --with requests python illustrator/simulate.py FRAME [FRAME ...]
Options: --url, --out, --card-id ID (one frame), --seed N, --size-mp 0.5, --prompt "..." (overrides the image's own).
Writes <out>/<name>_input.jpg (exactly what was posted), _card.png, _side.jpg, _crop.json.
"""
import argparse
import hashlib
import io
import json
import base64
import math
import sys
import time
from pathlib import Path

import numpy as np
import requests
from PIL import Image

CARD_W, CARD_H = 816, 1024           # image_ops.ts CARD_WIDTH / CARD_HEIGHT
CARD_JPEG_QUALITY = 92               # image_ops.ts CARD_JPEG_QUALITY
ASPECT = 4 / 5                       # portrait_crop.ts PORTRAIT_ASPECT
CROP = {"hairPadH": 0.7, "handPad": 0.4, "sidePad": 0.5, "bottom": "belly", "minVis": 0.5, "minFacePx": 80}
HAND_POINTS = range(15, 23)
ARM_POINTS = range(13, 23)


class Refused(Exception):
    pass


# ---- landmarks ---------------------------------------------------------------------------------------------------
def read_still(rgb):
    """-> (face mesh dict or None, central body as [(x, y, vis)] in pixels, faces found)."""
    import mediapipe as mp
    h, w = rgb.shape[:2]
    with mp.solutions.face_mesh.FaceMesh(static_image_mode=True, max_num_faces=5, refine_landmarks=True,
                                         min_detection_confidence=0.5) as fm:
        res = fm.process(rgb)
    faces = res.multi_face_landmarks or []
    mesh = None
    if faces:
        # The app reads the face at the central body's head; with one player that is the biggest face.
        def size(f):
            ys = [p.y for p in f.landmark]; return max(ys) - min(ys)
        lm = max(faces, key=size).landmark
        at = lambda i: (lm[i].x * w, lm[i].y * h)
        mesh = {"forehead": at(10), "chin": at(152), "cheekL": at(234), "cheekR": at(454)}   # job.ts meshOf
    with mp.solutions.pose.Pose(static_image_mode=True, model_complexity=1, min_detection_confidence=0.5) as pose:
        pr = pose.process(rgb)
    body = [(p.x * w, p.y * h, p.visibility) for p in pr.pose_landmarks.landmark] if pr.pose_landmarks else []
    return mesh, body, len(faces)


# ---- portrait_crop.ts, ported ------------------------------------------------------------------------------------
def _face_h(f): return math.hypot(f["chin"][0] - f["forehead"][0], f["chin"][1] - f["forehead"][1])
def _face_w(f): return math.hypot(f["cheekR"][0] - f["cheekL"][0], f["cheekR"][1] - f["cheekL"][1])
def _mean(pts):
    pts = [p for p in pts if p is not None]
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)) if pts else None
def _clamp(v, lo, hi): return min(max(v, lo), hi)
def _round(v): return math.floor(v + 0.5)   # JS Math.round


def portrait_crop(face, pose, W, H, p=CROP):
    """portraitCropWithUncertainty: the strict 4:5 crop, or Refused(reason)."""
    h, w = _face_h(face), _face_w(face)
    if not math.isfinite(h) or h <= 0: raise Refused("no_face")
    if h < p["minFacePx"]: raise Refused("face_too_small")
    seen = lambda i: pose[i] if i < len(pose) and pose[i][2] >= p["minVis"] else None
    hands = [q for q in map(seen, HAND_POINTS) if q]
    arms = [q for q in map(seen, ARM_POINTS) if q]
    top = face["forehead"][1] - p["hairPadH"] * h
    uncertain = any(i < len(pose) and pose[i][2] < p["minVis"] for i in HAND_POINTS)
    shoulders = _mean([seen(11), seen(12)])
    shoulder_y = shoulders[1] if shoulders else face["chin"][1]
    raised = [q for q in hands if q[1] < shoulder_y]
    for q in raised: top = min(top, q[1] - p["handPad"] * h)
    hips = _mean([seen(23), seen(24)])
    if shoulders:
        if p["bottom"] == "shoulders": bottom = shoulders[1] + 0.35 * h
        elif hips: bottom = shoulders[1] + (2 / 3) * (hips[1] - shoulders[1])
        else: bottom = shoulders[1] + 1.6 * h
    else:
        bottom = face["chin"][1] + 2.0 * h
    anchors = [(q[0], q[1]) for q in arms] + ([shoulders] if shoulders else [])
    raw_l = (min(a[0] for a in anchors) if anchors else face["cheekL"][0]) - p["sidePad"] * w
    raw_r = (max(a[0] for a in anchors) if anchors else face["cheekR"][0]) + p["sidePad"] * w
    cl, cr = max(0, raw_l), min(W, raw_r)
    top, bottom = max(0, top), min(H, bottom)
    bw = max(cr - cl, (bottom - top) * ASPECT); bh = bw / ASPECT
    if bw > W: bw = W; bh = min(bh, H)
    if bh > H: bh = H; bw = min(bw, W)
    fcx = (face["cheekL"][0] + face["cheekR"][0]) / 2
    fcy = (face["forehead"][1] + face["chin"][1]) / 2
    x_lo, x_hi = max(0, cr - bw), min(cl, W - bw)
    y_lo, y_hi = max(0, bottom - bh), min(top, H - bh)
    if x_lo > x_hi or y_lo > y_hi: raise Refused("does_not_fit")
    box = {"x": _round(_clamp(fcx - bw / 2, x_lo, x_hi)), "y": _round(_clamp(fcy - bh * 0.38, y_lo, y_hi)),
           "w": _round(bw), "h": _round(bh)}
    if box["x"] < 0 or box["y"] < 0 or box["x"] + box["w"] > W or box["y"] + box["h"] > H: raise Refused("does_not_fit")
    if box["y"] > face["forehead"][1] - p["hairPadH"] * h + 1: raise Refused("does_not_fit")
    inside = lambda q: box["x"] <= q[0] <= box["x"] + box["w"] and box["y"] <= q[1] <= box["y"] + box["h"]
    in_frame = lambda q: 0 <= q[0] <= W and 0 <= q[1] <= H
    if not all(inside(q) for q in raised if in_frame(q)): raise Refused("does_not_fit")
    if not all(box["x"] <= q[0] <= box["x"] + box["w"] for q in arms if in_frame(q)): raise Refused("does_not_fit")
    return box, uncertain


def loose_crop(face, W, H):
    """looseCrop: head and shoulders from the face alone."""
    h = max(1, _face_h(face)); cx = (face["cheekL"][0] + face["cheekR"][0]) / 2
    bh = min(H, 4.2 * h); bw = bh * ASPECT
    if bw > W: bw = W; bh = bw / ASPECT
    w = math.floor(bw); hh = math.floor(w / ASPECT)
    top = min(max(0, face["forehead"][1] - 0.9 * h), H - hh)
    left = min(max(0, cx - w / 2), W - w)
    return {"x": _round(left), "y": _round(max(0, top)), "w": w, "h": hh}


def centre_crop(W, H):
    """job.ts centreCropOf."""
    h = min(H, math.floor(W / ASPECT)); w = math.floor(h * ASPECT)
    return {"x": (W - w) // 2, "y": (H - h) // 2, "w": w, "h": h}


def card_input(im, box):
    """image_ops.ts clampBox + encodeRegion at card size: the JPEG the illustrator is sent."""
    sx = min(max(0, _round(box["x"])), im.width - 1); sy = min(max(0, _round(box["y"])), im.height - 1)
    sw = min(_round(box["w"]), im.width - sx); sh = min(_round(box["h"]), im.height - sy)
    region = im.crop((sx, sy, sx + sw, sy + sh)).resize((CARD_W, CARD_H), Image.BILINEAR)
    buf = io.BytesIO(); region.save(buf, "JPEG", quality=CARD_JPEG_QUALITY)
    return buf.getvalue(), region


def seed_for(card_id):
    """job.ts seedFor: sha256(cardId), first 4 bytes as a big-endian unsigned int."""
    return int.from_bytes(hashlib.sha256(card_id.encode()).digest()[:4], "big")


# ---- the service -------------------------------------------------------------------------------------------------
def wait_healthy(url, timeout=600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if requests.get(url + "/health", timeout=5).ok: return
        except requests.RequestException:
            pass
        time.sleep(5)
    sys.exit(f"{url}/health did not answer 200 within {timeout}s (see: docker logs imagegen-sim)")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("frames", nargs="+")
    ap.add_argument("--url", default="http://127.0.0.1:8010")
    ap.add_argument("--out", default="illustrator/out")
    ap.add_argument("--card-id", help="the card id the seed is hashed from (one frame only; default: the file stem)")
    ap.add_argument("--seed", type=int, help="use this seed instead of hashing the card id")
    ap.add_argument("--size-mp", type=float, default=0.5, help="illustrator.sizeInMP (app default 0.5)")
    ap.add_argument("--prompt", help="override the image's built-in prompt (the app never sends one)")
    a = ap.parse_args()
    if a.card_id and len(a.frames) > 1: sys.exit("--card-id names one card: give one frame with it")
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    wait_healthy(a.url)
    for path in map(Path, a.frames):
        im = Image.open(path).convert("RGB"); W, H = im.size
        mesh, body, nfaces = read_still(np.asarray(im))
        crop, why = None, None
        if mesh:
            try: crop, unc = portrait_crop(mesh, body, W, H); kind = "strict" + (" (uncertain hands)" if unc else "")
            except Refused as e: why = str(e); crop = loose_crop(mesh, W, H); kind = f"loose ({why})"
        else:
            crop = centre_crop(W, H); kind = "centre (no face)"
        jpeg, region = card_input(im, crop)
        card_id = a.card_id or path.stem
        seed = a.seed if a.seed is not None else seed_for(card_id)
        body_json = {"images": [base64.b64encode(jpeg).decode()], "seed": seed, "sizeInMP": a.size_mp}
        if a.prompt: body_json["prompt"] = a.prompt
        t0 = time.time()
        r = requests.post(a.url + "/generate", data=json.dumps(body_json), headers={"content-type": "application/json"},
                          timeout=900)
        wall = time.time() - t0
        if not r.ok:
            print(f"{path.name}: HTTP {r.status_code} {r.text[:300]}"); continue
        card = Image.open(io.BytesIO(r.content)).convert("RGB")
        (out / f"{path.stem}_input.jpg").write_bytes(jpeg)
        card.save(out / f"{path.stem}_card.png")
        side = Image.new("RGB", (CARD_W * 2, CARD_H), "white")
        side.paste(region, (0, 0)); side.paste(card.resize((CARD_W, round(card.height * CARD_W / card.width))), (CARD_W, 0))
        side.save(out / f"{path.stem}_side.jpg", quality=88)
        (out / f"{path.stem}_crop.json").write_text(json.dumps(
            {"frame": str(path), "frameSize": [W, H], "faces": nfaces, "body": bool(body), "crop": kind, "box": crop,
             "cardId": card_id, "seed": seed, "sizeInMP": a.size_mp, "card": [card.width, card.height],
             "generationSeconds": r.headers.get("X-Generation-Seconds"), "wallSeconds": round(wall, 2)}, indent=2))
        print(f"{path.name}: crop {kind} {crop}, seed {seed}, card {card.width}x{card.height}, "
              f"gen {r.headers.get('X-Generation-Seconds')}s")


if __name__ == "__main__":
    main()
