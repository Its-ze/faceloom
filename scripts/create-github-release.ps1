param(
  [string]$Owner = "Its-ze",
  [string]$Repo = "faceloom",
  [string]$Version = ""
)

$ErrorActionPreference = "Stop"

function ConvertFrom-SecureToken {
  param([securestring]$SecureToken)
  $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureToken)
  try {
    [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
  } finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
  }
}

function Get-GitHubToken {
  $envToken = [Environment]::GetEnvironmentVariable("GITHUB_TOKEN")
  if (-not [string]::IsNullOrWhiteSpace($envToken)) {
    return $envToken
  }
  $tokenFile = [Environment]::GetEnvironmentVariable("GITHUB_TOKEN_FILE")
  if ([string]::IsNullOrWhiteSpace($tokenFile)) {
    $tokenFile = Join-Path (Split-Path -Parent $PSScriptRoot) ".secrets\github-token.clixml"
  }
  $storedToken = Import-Clixml -LiteralPath $tokenFile
  if ($storedToken -isnot [securestring]) {
    throw "Stored GitHub token is not a secure string."
  }
  return ConvertFrom-SecureToken $storedToken
}

function Invoke-Git {
  param([string[]]$Arguments)
  & git @Arguments
  if ($LASTEXITCODE -ne 0) {
    throw "git $($Arguments -join ' ') failed with exit code $LASTEXITCODE"
  }
}

function Invoke-GitPushWithToken {
  param([string]$Token, [switch]$Tags)
  $askPassCmd = Join-Path ([System.IO.Path]::GetTempPath()) "faceloom-git-askpass-$PID.cmd"
  $askPassPs1 = Join-Path ([System.IO.Path]::GetTempPath()) "faceloom-git-askpass-$PID.ps1"
@'
param([string]$Prompt)
if ($Prompt -match "Username") {
  [Console]::Out.WriteLine("x-access-token")
} else {
  [Console]::Out.WriteLine($env:FACELOOM_GITHUB_TOKEN)
}
'@ | Set-Content -LiteralPath $askPassPs1 -Encoding UTF8
@"
@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$askPassPs1" "%~1"
"@ | Set-Content -LiteralPath $askPassCmd -Encoding ASCII
  $oldAskPass = [Environment]::GetEnvironmentVariable("GIT_ASKPASS", "Process")
  $oldPrompt = [Environment]::GetEnvironmentVariable("GIT_TERMINAL_PROMPT", "Process")
  $oldToken = [Environment]::GetEnvironmentVariable("FACELOOM_GITHUB_TOKEN", "Process")
  try {
    [Environment]::SetEnvironmentVariable("GIT_ASKPASS", $askPassCmd, "Process")
    [Environment]::SetEnvironmentVariable("GIT_TERMINAL_PROMPT", "0", "Process")
    [Environment]::SetEnvironmentVariable("FACELOOM_GITHUB_TOKEN", $Token, "Process")
    if ($Tags) {
      Invoke-Git @("push", "origin", "--tags")
    } else {
      Invoke-Git @("push")
    }
  } finally {
    [Environment]::SetEnvironmentVariable("GIT_ASKPASS", $oldAskPass, "Process")
    [Environment]::SetEnvironmentVariable("GIT_TERMINAL_PROMPT", $oldPrompt, "Process")
    [Environment]::SetEnvironmentVariable("FACELOOM_GITHUB_TOKEN", $oldToken, "Process")
    Remove-Item -LiteralPath $askPassCmd -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $askPassPs1 -Force -ErrorAction SilentlyContinue
  }
}

function Upload-ReleaseAsset {
  param(
    [hashtable]$Headers,
    [string]$UploadUrl,
    [string]$Path,
    [string]$ContentType = "application/octet-stream"
  )
  $name = [System.IO.Path]::GetFileName($Path)
  $uri = ($UploadUrl -replace "\{\?name,label\}", "") + "?name=$([uri]::EscapeDataString($name))"
  Invoke-RestMethod -Headers $Headers -Uri $uri -Method Post -InFile $Path -ContentType $ContentType | Out-Null
}

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
  if ([string]::IsNullOrWhiteSpace($Version)) {
    $Version = (Get-Content -LiteralPath (Join-Path $Root "VERSION") -Raw).Trim()
  }
  $tag = "v$Version"
  & $PSScriptRoot\build-release.ps1 -Version $Version | Out-Host
  $token = Get-GitHubToken

  $headers = @{
    Authorization = "Bearer $token"
    Accept = "application/vnd.github+json"
    "X-GitHub-Api-Version" = "2022-11-28"
  }
  $releaseBody = @{
    tag_name = $tag
    name = "FaceLoom $tag"
    body = "Initial FaceLoom release with local face detection, SFace clustering, export sorting, GitHub update checks, and Windows in-place ZIP updates."
    draft = $false
    prerelease = $false
  } | ConvertTo-Json
  try {
    $release = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/$Owner/$Repo/releases" -Method Post -Body $releaseBody -ContentType "application/json"
  } catch {
    $statusCode = $_.Exception.Response.StatusCode.value__
    if ($statusCode -ne 422) {
      throw
    }
    $release = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/$Owner/$Repo/releases/tags/$tag"
  }
  $assetNames = @("faceloom-v$Version.zip", "faceloom-windows-latest.zip", "checksums.txt")
  foreach ($asset in @($release.assets)) {
    if ($assetNames -contains $asset.name) {
      Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/$Owner/$Repo/releases/assets/$($asset.id)" -Method Delete | Out-Null
    }
  }
  Upload-ReleaseAsset -Headers $headers -UploadUrl $release.upload_url -Path (Join-Path $Root "dist\faceloom-v$Version.zip") -ContentType "application/zip"
  Upload-ReleaseAsset -Headers $headers -UploadUrl $release.upload_url -Path (Join-Path $Root "dist\faceloom-windows-latest.zip") -ContentType "application/zip"
  Upload-ReleaseAsset -Headers $headers -UploadUrl $release.upload_url -Path (Join-Path $Root "dist\checksums.txt") -ContentType "text/plain"
  Write-Host "Release: $($release.html_url)"
} finally {
  Pop-Location
}
