param()

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
  python -m compileall faceloom faceloom.py
@'
import os
from pathlib import Path
from faceloom.face_engine import FaceEngine

root = Path(os.environ.get("FACELOOM_VERIFY_ROOT", str(Path.home() / "Pictures")))
if not root.exists():
    print({"compile": "ok", "scan": "skipped", "reason": f"{root} does not exist"})
    raise SystemExit(0)

engine = FaceEngine()
result = engine.scan([str(root)], max_images=8, threshold=0.46)
print({"images": result["imageCount"], "faces": result["faceCount"], "clusters": result["clusterCount"]})
'@ | python -
} finally {
  Pop-Location
}
