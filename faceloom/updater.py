from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from .config import APP_REPO, APP_VERSION, ROOT, STATE_DIR


def parse_version(value: str) -> tuple[int, ...]:
    cleaned = value.strip().lower().removeprefix("v")
    parts: list[int] = []
    for part in cleaned.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple(parts)


def check_latest() -> dict[str, object]:
    url = f"https://api.github.com/repos/{APP_REPO}/releases/latest"
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            release = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        return {"ok": False, "current": APP_VERSION, "error": str(exc)}

    tag = str(release.get("tag_name", "v0.0.0"))
    assets = release.get("assets", [])
    asset = next((a for a in assets if a.get("name") == "faceloom-windows-latest.zip"), None)
    if asset is None:
        asset = next((a for a in assets if str(a.get("name", "")).startswith("faceloom-v") and str(a.get("name", "")).endswith(".zip")), None)
    newer = parse_version(tag) > parse_version(APP_VERSION)
    return {
        "ok": True,
        "current": APP_VERSION,
        "latest": tag.removeprefix("v"),
        "newer": newer,
        "htmlUrl": release.get("html_url", ""),
        "assetName": asset.get("name") if asset else "",
        "downloadUrl": asset.get("browser_download_url") if asset else "",
    }


def stage_update(download_url: str) -> dict[str, object]:
    if not download_url:
        raise RuntimeError("No release ZIP URL was provided.")
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    update_dir = STATE_DIR / "pending-update"
    if update_dir.exists():
        shutil.rmtree(update_dir)
    update_dir.mkdir(parents=True, exist_ok=True)
    zip_path = update_dir / "faceloom-update.zip"
    with urllib.request.urlopen(download_url, timeout=180) as response, zip_path.open("wb") as out:
        while True:
            chunk = response.read(1024 * 512)
            if not chunk:
                break
            out.write(chunk)
    extract_dir = update_dir / "extracted"
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(extract_dir)
    source_root = find_update_root(extract_dir)
    script_path = update_dir / "apply-update.ps1"
    write_apply_script(script_path, source_root)
    return {"zip": str(zip_path), "source": str(source_root), "script": str(script_path)}


def launch_update(download_url: str) -> dict[str, object]:
    staged = stage_update(download_url)
    script = staged["script"]
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            "-ProcessId",
            str(os.getpid()),
            "-InstallRoot",
            str(ROOT),
        ],
        cwd=str(ROOT),
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    return {"launched": True, **staged}


def find_update_root(extract_dir: Path) -> Path:
    candidates = [extract_dir] + [p for p in extract_dir.iterdir() if p.is_dir()]
    for candidate in candidates:
        if (candidate / "VERSION").exists() and (candidate / "faceloom.py").exists():
            return candidate
    raise RuntimeError("The release ZIP does not look like a FaceLoom package.")


def write_apply_script(path: Path, source_root: Path) -> None:
    script = f"""
param(
  [Parameter(Mandatory=$true)][int]$ProcessId,
  [Parameter(Mandatory=$true)][string]$InstallRoot
)

$ErrorActionPreference = "Stop"
$SourceRoot = "{str(source_root).replace('"', '""')}"
Start-Sleep -Seconds 2
try {{
  $proc = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
  if ($proc) {{
    Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 1
  }}
}} catch {{}}

$preserve = @(".git", ".venv", ".faceloom", "models", "dist")
Get-ChildItem -LiteralPath $InstallRoot -Force | ForEach-Object {{
  if ($preserve -contains $_.Name) {{
    return
  }}
  Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue
}}

Get-ChildItem -LiteralPath $SourceRoot -Force | ForEach-Object {{
  if ($preserve -contains $_.Name) {{
    return
  }}
  Copy-Item -LiteralPath $_.FullName -Destination $InstallRoot -Recurse -Force
}}

$starter = Join-Path $InstallRoot "Start-FaceLoom.ps1"
if (Test-Path -LiteralPath $starter) {{
  Start-Process powershell.exe -ArgumentList @("-NoProfile","-ExecutionPolicy","Bypass","-File",$starter) -WorkingDirectory $InstallRoot -WindowStyle Hidden
}}
"""
    path.write_text(script.strip() + "\n", encoding="utf-8")
