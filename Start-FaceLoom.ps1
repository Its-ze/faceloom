param(
  [switch]$NoOpen,
  [int]$Port = 8766
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $VenvPython)) {
  python -m venv (Join-Path $Root ".venv")
}

& $VenvPython -m pip install --upgrade pip | Out-Host
& $VenvPython -m pip install -r (Join-Path $Root "requirements.txt") | Out-Host

$argsList = @((Join-Path $Root "faceloom.py"), "--port", "$Port")
if (-not $NoOpen) {
  $argsList += "--open"
}

& $VenvPython @argsList
