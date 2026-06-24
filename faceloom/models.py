from __future__ import annotations

import urllib.request
from pathlib import Path

from .config import MODEL_DIR, MODEL_URLS


def model_paths() -> dict[str, Path]:
    return {name: MODEL_DIR / name for name in MODEL_URLS}


def models_ready() -> bool:
    return all(path.exists() and path.stat().st_size > 100_000 for path in model_paths().values())


def ensure_models(progress=None) -> list[dict[str, object]]:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    downloaded: list[dict[str, object]] = []
    for name, url in MODEL_URLS.items():
        target = MODEL_DIR / name
        if target.exists() and target.stat().st_size > 100_000:
            downloaded.append({"name": name, "path": str(target), "status": "cached", "bytes": target.stat().st_size})
            continue
        if progress:
            progress(f"Downloading {name}")
        tmp = target.with_suffix(target.suffix + ".download")
        with urllib.request.urlopen(url, timeout=120) as response, tmp.open("wb") as out:
            while True:
                chunk = response.read(1024 * 512)
                if not chunk:
                    break
                out.write(chunk)
        tmp.replace(target)
        downloaded.append({"name": name, "path": str(target), "status": "downloaded", "bytes": target.stat().st_size})
    return downloaded
