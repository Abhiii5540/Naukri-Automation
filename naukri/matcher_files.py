"""Provision the optional, isolated Windows scorer. No downloads at run time."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from .storage import LocalStore

PROJECT = Path(__file__).resolve().parents[1]
MODEL = "all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
ONNX = "model_quint8_avx2.onnx"
ASSETS = {
    ONNX: ("onnx/" + ONNX, 23046789, "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"),
    "tokenizer.json": ("tokenizer.json", 466247, "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"),
}


def verified(folder: Path, name: str) -> bytes:
    _, size, digest = ASSETS[name]
    path = folder / name
    if path.resolve() != path or path.stat().st_size != size:
        raise ValueError("Invalid model file.")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Wrong model fingerprint.")
    return data


def interpreter(root: Path) -> Path:
    relative = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    return root / "private" / "matcher-env" / relative


def install():
    """Explicit setup only. The browser worker and offline scorer never call this."""
    import subprocess
    import urllib.request
    import venv

    store = LocalStore(PROJECT / "private" / "matcher")
    python = interpreter(PROJECT)
    if not python.exists():
        venv.create(python.parents[1], with_pip=True)
    subprocess.run([str(python), "-I", "-m", "pip", "install", "--disable-pip-version-check", "--only-binary=:all:",
                    "-r", str(PROJECT / "requirements-matching.txt")], check=True)
    for name, (remote, size, digest) in ASSETS.items():
        try:
            verified(store.root, name)
        except (OSError, ValueError):
            url = f"https://huggingface.co/sentence-transformers/{MODEL}/resolve/{REVISION}/{remote}"
            with urllib.request.urlopen(url, timeout=90) as response:
                data = response.read(size + 1)
            if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("Model download failed verification.")
            store.put(name, data)
    subprocess.run([str(python), "-E", "-s", "-B", "-m", "naukri.embedding_worker", "--check"],
                   cwd=PROJECT, check=True, timeout=60)
    store.put("enabled", b"Comparison only\n")
    print("Local match comparison enabled. Application settings unchanged.")


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Install local score comparison without starting a job search.")
    parser.add_argument("--disable", action="store_true",
                        help="Stop future comparisons. Keep downloaded files and saved reports.")
    args = parser.parse_args()
    if args.disable:
        (PROJECT / "private" / "matcher" / "enabled").unlink(missing_ok=True)
        print("Score comparison disabled. Application settings unchanged.")
    else:
        install()


if __name__ == "__main__":
    main()
