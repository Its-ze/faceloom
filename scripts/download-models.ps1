param()

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
@'
from faceloom.models import ensure_models
for row in ensure_models(print):
    print(f"{row['status']}: {row['name']} ({row['bytes']} bytes)")
'@ | python -
} finally {
  Pop-Location
}
