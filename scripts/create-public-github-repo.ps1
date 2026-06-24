param(
  [string]$Owner = "Its-ze",
  [string]$Repo = "faceloom",
  [string]$Description = "Local face clustering and photo sorting for large personal image libraries.",
  [string]$DefaultBranch = "main"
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
  if (Test-Path -LiteralPath $tokenFile) {
    $storedToken = Import-Clixml -LiteralPath $tokenFile
    if ($storedToken -is [securestring]) {
      return ConvertFrom-SecureToken $storedToken
    }
  }
  throw "Set GITHUB_TOKEN or save a token at $tokenFile."
}

function Invoke-Git {
  param([string[]]$Arguments)
  & git @Arguments
  if ($LASTEXITCODE -ne 0) {
    throw "git $($Arguments -join ' ') failed with exit code $LASTEXITCODE"
  }
}

function Invoke-GitPushWithToken {
  param([string]$Token, [string]$Branch, [switch]$Tags)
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
      Invoke-Git @("push", "-u", "origin", $Branch)
    }
  } finally {
    [Environment]::SetEnvironmentVariable("GIT_ASKPASS", $oldAskPass, "Process")
    [Environment]::SetEnvironmentVariable("GIT_TERMINAL_PROMPT", $oldPrompt, "Process")
    [Environment]::SetEnvironmentVariable("FACELOOM_GITHUB_TOKEN", $oldToken, "Process")
    Remove-Item -LiteralPath $askPassCmd -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $askPassPs1 -Force -ErrorAction SilentlyContinue
  }
}

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
  $token = Get-GitHubToken
  $headers = @{
    Authorization = "Bearer $token"
    Accept = "application/vnd.github+json"
    "X-GitHub-Api-Version" = "2022-11-28"
  }
  $me = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/user"
  $body = @{
    name = $Repo
    description = $Description
    private = $false
    has_issues = $true
    has_projects = $false
    has_wiki = $false
    auto_init = $false
  } | ConvertTo-Json

  try {
    if ($Owner -eq $me.login) {
      $created = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/user/repos" -Method Post -Body $body -ContentType "application/json"
    } else {
      $created = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/orgs/$Owner/repos" -Method Post -Body $body -ContentType "application/json"
    }
  } catch {
    $statusCode = $_.Exception.Response.StatusCode.value__
    if ($statusCode -ne 422) {
      throw
    }
    Write-Warning "Repository $Owner/$Repo already exists. Reusing it."
    $created = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/$Owner/$Repo"
  }

  if (-not (Test-Path -LiteralPath ".git")) {
    Invoke-Git @("init", "-b", $DefaultBranch)
  } else {
    Invoke-Git @("branch", "-M", $DefaultBranch)
  }

  $gitUserName = (& git config user.name) 2>$null
  if ([string]::IsNullOrWhiteSpace($gitUserName)) {
    Invoke-Git @("config", "user.name", $me.login)
  }
  $gitUserEmail = (& git config user.email) 2>$null
  if ([string]::IsNullOrWhiteSpace($gitUserEmail)) {
    Invoke-Git @("config", "user.email", "$($me.id)+$($me.login)@users.noreply.github.com")
  }

  Invoke-Git @("add", ".")
  $pendingChanges = & git status --porcelain
  if ($pendingChanges) {
    Invoke-Git @("commit", "-m", "Create FaceLoom v0.1.0")
  }

  if ((& git remote) -contains "origin") {
    Invoke-Git @("remote", "set-url", "origin", $created.clone_url)
  } else {
    Invoke-Git @("remote", "add", "origin", $created.clone_url)
  }

  Invoke-GitPushWithToken -Token $token -Branch $DefaultBranch

  $pagesBody = @{ build_type = "workflow" } | ConvertTo-Json
  try {
    Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/$Owner/$Repo/pages" -Method Post -Body $pagesBody -ContentType "application/json" | Out-Null
    Write-Host "Enabled GitHub Pages with workflow deployments."
  } catch {
    Write-Warning "Could not enable Pages automatically: $($_.Exception.Message)"
  }

  Write-Host "Repository: $($created.html_url)"
} finally {
  Pop-Location
}
