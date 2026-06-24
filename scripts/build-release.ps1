param(
  [string]$Version = ""
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($Version)) {
  $Version = (Get-Content -LiteralPath (Join-Path $Root "VERSION") -Raw).Trim()
}

$Dist = Join-Path $Root "dist"
$StageRoot = Join-Path $Dist "stage"
$Stage = Join-Path $StageRoot "FaceLoom"
Remove-Item -LiteralPath $StageRoot -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $Stage | Out-Null

$exclude = @(".git", ".venv", ".faceloom", "models", "dist", "__pycache__", ".pytest_cache")
Get-ChildItem -LiteralPath $Root -Force | ForEach-Object {
  if ($exclude -contains $_.Name) {
    return
  }
  Copy-Item -LiteralPath $_.FullName -Destination $Stage -Recurse -Force
}

New-Item -ItemType Directory -Force -Path $Dist | Out-Null
$Zip = Join-Path $Dist "faceloom-v$Version.zip"
$Latest = Join-Path $Dist "faceloom-windows-latest.zip"
Remove-Item -LiteralPath $Zip, $Latest -Force -ErrorAction SilentlyContinue
Compress-Archive -Path (Join-Path $Stage "*") -DestinationPath $Zip -Force
Copy-Item -LiteralPath $Zip -Destination $Latest -Force

$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Zip).Hash.ToLowerInvariant()
[System.IO.File]::WriteAllText((Join-Path $Dist "checksums.txt"), "$hash  faceloom-v$Version.zip`n", [System.Text.UTF8Encoding]::new($false))

"Built release:"
"  $Zip"
"  $Latest"
"  SHA256 $hash"
