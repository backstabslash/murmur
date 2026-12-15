import threading
import urllib.request
from pathlib import Path
from typing import Callable

from . import paths

REPO = "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX-timestamped/resolve/main"
MODELS = paths.CACHE / "models"
MODEL = MODELS / "onnx" / "model.onnx"
# the settings window fetches every voice for its sigils while a preview may fetch one of them
_fetching = threading.Lock()


def _fetch(url: str, dest: Path, progress: Callable[[float], None] | None = None):
    with _fetching:
        if not dest.exists():
            _download(url, dest, progress)


def _download(url: str, dest: Path, progress: Callable[[float], None] | None):
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=30) as r, open(part, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(done / total)
    part.rename(dest)


def model(progress: Callable[[float], None] | None = None) -> Path:
    if not MODEL.exists():
        _fetch(f"{REPO}/onnx/model.onnx", MODEL, progress)
    return MODEL


def voice(name: str) -> Path:
    path = MODELS / "voices" / f"{name}.bin"
    if not path.exists():
        _fetch(f"{REPO}/voices/{name}.bin", path)
    return path
