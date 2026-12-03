"""Install or serve the published PersonaCard graph on a native Windows GPU."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile


IMAGE = "vidydocker/cardswap-q"
MANIFEST = "sha256:a7807010d6cf1a061894370d3a34dec0a0906724019836cc7f3a5a3c4bdf4e0d"
COMFY_REV = "4ef23c34d950eecc37040a21ee1741a49d2e44b1"
CLIP = "qwen3vl_8b_int8_convrot.safetensors"
WEIGHTS = {
    14: ("diffusion_models/qwen_image_2.1_turbo_int8_convrot.safetensors",
         "8144a0182964aa8403ad6dbc011db837304167d235161b9aabaa8532e967314c"),
    15: (f"text_encoders/{CLIP}", "8bfd0f6e12abf2d2d697ecc888e5e90b0d6741d6708f05799f53afa560452e8f"),
    16: ("vae/qwen_image_2.1_vae_bf16.safetensors",
         "bb21f7473051e1ac368515dd3f2e15cd44d7a11748ee8823e1ddca3e4876b7c9"),
}


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def extract_layer(session, base_url, layer, files):
    """Verify the registry blob and extract only the regular files in the allowlist."""
    with tempfile.TemporaryDirectory(dir=next(iter(files.values())).parent) as temp:
        archive = Path(temp) / "layer.tgz"
        with session.get(f"{base_url}/blobs/{layer['digest']}", stream=True, timeout=(20, 120)) as response:
            response.raise_for_status()
            with archive.open("wb") as stream:
                for chunk in response.iter_content(2**20):
                    stream.write(chunk)
        if archive.stat().st_size != layer["size"] or "sha256:" + sha256(archive) != layer["digest"]:
            raise RuntimeError(f"Layer verification failed: {layer['digest']}")
        pending = dict(files)
        with tarfile.open(archive, "r|gz") as tar:
            for member in tar:
                destination = pending.pop(member.name.removeprefix("./"), None)
                if destination is None:
                    continue
                if not member.isfile():
                    raise RuntimeError(f"Expected a regular file: {member.name}")
                staging = Path(temp) / destination.name
                with tar.extractfile(member) as source, staging.open("wb") as output:
                    shutil.copyfileobj(source, output, 2**20)
                staging.replace(destination)
        if pending:
            raise RuntimeError(f"Files missing from {layer['digest']}: {', '.join(pending)}")


def install_assets(runtime, comfy):
    import requests

    app = runtime / "app"
    app.mkdir(exist_ok=True)
    registry = f"https://registry-1.docker.io/v2/{IMAGE}"
    with requests.Session() as session:
        auth = session.get("https://auth.docker.io/token", params={
            "service": "registry.docker.io", "scope": f"repository:{IMAGE}:pull",
        }, timeout=30)
        auth.raise_for_status()
        session.headers["Authorization"] = "Bearer " + auth.json()["token"]
        response = session.get(f"{registry}/manifests/{MANIFEST}", headers={
            "Accept": "application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json",
        }, timeout=30)
        response.raise_for_status()
        if "sha256:" + hashlib.sha256(response.content).hexdigest() != MANIFEST:
            raise RuntimeError("Unexpected PersonaCard manifest")
        layers = response.json()["layers"]
        custom_nodes = comfy / "custom_nodes"
        sources = {
            8: {f"opt/ComfyUI/custom_nodes/{n}": custom_nodes / n for n in ("api_nodes.py", "fast_qwen21.py")},
            9: {"tmp/te_bf16.patch": runtime / "te_bf16.patch"},
            12: {f"app/{n}": app / n for n in (
                "api_store.py", "headroom.py", "face_detection_yunet_2023mar.onnx", "u2netp.onnx",
            )},
            18: {"app/api.py": app / "api.py"},
        }
        for index, files in sources.items():
            extract_layer(session, registry, layers[index], files)
        for index, (name, expected_hash) in WEIGHTS.items():
            target = runtime / "models" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file() and sha256(target) == expected_hash:
                continue
            print(f"Installing {name} ({layers[index]['size'] / 2**30:.2f} GiB download)", flush=True)
            extract_layer(session, registry, layers[index], {f"opt/ComfyUI/models/{name}": target})

    api = app / "api.py"
    source = api.read_text(encoding="utf-8")
    api.write_text(source.replace('ROOT = "/opt/ComfyUI"',
        'ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "ComfyUI"))'
    ).replace('host="0.0.0.0"', 'host="127.0.0.1"'), encoding="utf-8")
    nodes = comfy / "custom_nodes/api_nodes.py"
    nodes.write_text(nodes.read_text(encoding="utf-8").replace('sys.path.insert(0, "/app")', ''), encoding="utf-8")
    (comfy / "extra_model_paths.yaml").write_text(
        "eme_persona:\n  base_path: ../models\n  diffusion_models: diffusion_models\n"
        "  text_encoders: text_encoders\n  vae: vae\n", encoding="utf-8")
    patch = ["git", "-C", str(comfy), "apply", "-p0"]
    patch_file = str(runtime / "te_bf16.patch")
    if subprocess.run([*patch, "--reverse", "--check", patch_file], capture_output=True).returncode:
        subprocess.run([*patch, patch_file], check=True)


def install(runtime, uv):
    runtime.mkdir(parents=True, exist_ok=True)
    comfy = runtime / "ComfyUI"
    if not (comfy / ".git").exists():
        subprocess.run(["git", "init", str(comfy)], check=True)
    git = ["git", "-C", str(comfy)]
    head = subprocess.run([*git, "rev-parse", "--verify", "HEAD"], capture_output=True, text=True)
    if head.returncode:
        subprocess.run([*git, "fetch", "--depth=1", "https://github.com/Comfy-Org/ComfyUI.git", COMFY_REV], check=True)
        subprocess.run([*git, "checkout", "--detach", COMFY_REV], check=True)
    elif head.stdout.strip() != COMFY_REV:
        raise SystemExit("Choose a dedicated runtime folder. Its ComfyUI checkout has another revision.")
    env_dir = runtime / "gpu-env"
    python = env_dir / "Scripts/python.exe"
    if not python.exists():
        subprocess.run([uv, "venv", "--python", sys.executable, str(env_dir)], check=True)
    pip = [uv, "pip", "install", "--python", str(python)]
    subprocess.run([*pip, "torch==2.14.0", "torchvision", "torchaudio",
                    "--index-url", "https://download.pytorch.org/whl/cu130"], check=True)
    subprocess.run([*pip, "-r", str(comfy / "requirements.txt"), "opencv-python-headless==4.12.0.88"], check=True)
    install_assets(runtime, comfy)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "serve"))
    parser.add_argument("runtime", type=Path, help="dedicated directory for the native runtime and models")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--uv", default="uv", help="uv executable used during installation")
    args = parser.parse_args()
    runtime = args.runtime.resolve()
    if args.action == "install":
        install(runtime, args.uv)
        return
    python = runtime / "gpu-env/Scripts/python.exe"
    api = runtime / "app/api.py"
    if not python.exists() or not api.exists():
        parser.error(f"Install the native runtime in {runtime} first.")
    env = dict(os.environ, CLIP_MODEL=CLIP, PORT=str(args.port), GEN_TIMEOUT_S="400", HF_HUB_OFFLINE="1")
    try:
        raise SystemExit(subprocess.call([str(python), str(api)], cwd=runtime, env=env))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
