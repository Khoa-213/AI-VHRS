"""InkSight's files: one pinned revision, downloaded once and checked byte for byte.

The revision goes into every result, so a stroke order can always be traced to the exact model that gave it. To move to
another revision change REVISION and FILES together, here and in the backend's setting of the same name.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Callable

import httpx

MODEL = "Derendering/InkSight-Small-p"
REVISION = "8514f237f318b83fe3d27c49989daaa4de9dabb9"
FILES = {                            # path -> (bytes, sha256)
    "saved_model.pb": (24949990, "e536fbfaa201c8d94fe8fa8a0cf581d4932721f388fc5df1677ec051109134fc"),
    "fingerprint.pb": (55, "3fb630ce5adb60e011dd38714c7303c70f3c25c6efff01cd072c43ea3129cb91"),
    "variables/variables.index": (4252, "0a1e095cc572adcb69234240bdf18e99d0d2ab5d19480799e2586d7790e4d3f4"),   # own sum: Hugging Face shows none
    "variables/variables.data-00000-of-00001": (667135882, "d49ad29b459a1f8caf633c31f1fdd1975b15f80333497f070793db46774de848"),
}


class WeightsError(RuntimeError):
    pass


def default_dir() -> Path:
    base = os.environ.get("VHRS_STROKE_MODELS") or Path.home() / ".cache" / "vhrs-stroke-worker"
    return Path(base) / f"inksight-small-p-{REVISION[:12]}"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def problem(path: Path, size: int, digest: str | None) -> str | None:
    if not path.is_file():
        return "missing"
    if path.stat().st_size != size:
        return f"has {path.stat().st_size} bytes instead of {size}"
    if digest and sha256(path) != digest:
        return "differs from the pinned file"
    return None


def check(folder: Path) -> None:
    bad = [f"{name} {why}" for name, (size, digest) in FILES.items() if (why := problem(folder / name, size, digest))]
    if bad:
        raise WeightsError(f"{folder}: {'; '.join(bad)}. Run: python -m vhrs_strokes download")


def download(folder: Path, *, transport: httpx.BaseTransport | None = None, say: Callable[[str], None] = print) -> Path:
    """Fetch what is missing or damaged. A file appears under its name only when it is whole and correct."""
    with httpx.Client(follow_redirects=True, timeout=60.0, transport=transport) as http:
        for name, (size, digest) in FILES.items():
            path = folder / name
            if problem(path, size, digest) is None:
                say(f"{name}: already here")
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(path.name + ".part")
            say(f"{name}: downloading {size / 1e6:.0f} MB")
            with http.stream("GET", f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}") as r, part.open("wb") as f:
                r.raise_for_status()
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
            if why := problem(part, size, digest):
                part.unlink()
                raise WeightsError(f"{name}: the downloaded file {why}")
            part.replace(path)
    return folder
