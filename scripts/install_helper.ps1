#Requires -Version 5.1
<#
.SYNOPSIS
    Installs (or uninstalls) the ChildSafe AVT Local Helper Service on Windows (no admin required).
.PARAMETER ModalUrl
    Upstream Modal/cloudflared/loopback URL.
.PARAMETER Port
    Local loopback port (1024..65535, default 8000).
.PARAMETER DemoCode
    Optional demo access code (stored in user-only helper.env, never echoed).
.PARAMETER Uninstall
    Removes the Startup launcher, stops any running local_helper.py process, and deletes helper.env.
#>
[CmdletBinding()]
param(
    [string]$ModalUrl = "https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run",
    [int]$Port = 8000,
    [string]$DemoCode = "",
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"

$ConfigDir = Join-Path $env:LOCALAPPDATA "ChildSafeAVT"
$EnvFile = Join-Path $ConfigDir "helper.env"
$LogFile = Join-Path $ConfigDir "helper.log"
$RunnerScript = Join-Path $ConfigDir "run_helper.ps1"
$StartupDir = [Environment]::GetFolderPath("Startup")
$StartupVbs = Join-Path $StartupDir "ChildSafeHelper.vbs"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

function Stop-HelperProcesses {
    $procs = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%' OR Name = 'uv.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine -like "*local_helper.py*" }
    foreach ($p in $procs) {
        try {
            Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop
            Write-Host "Stopped helper process PID $($p.ProcessId)."
        } catch {
            Write-Warning "Could not stop PID $($p.ProcessId): $_"
        }
    }
}

if ($Uninstall) {
    Stop-HelperProcesses
    if (Test-Path $StartupVbs) {
        Remove-Item -Path $StartupVbs -Force
        Write-Host "Removed Startup launcher: $StartupVbs"
    }
    if (Test-Path $RunnerScript) {
        Remove-Item -Path $RunnerScript -Force
        Write-Host "Removed runner script: $RunnerScript"
    }
    if (Test-Path $EnvFile) {
        Remove-Item -Path $EnvFile -Force
        Write-Host "Removed config file: $EnvFile"
    }
    if (Test-Path $LogFile) {
        Remove-Item -Path $LogFile -Force
        Write-Host "Removed log file: $LogFile"
    }
    Write-Host "ChildSafe Local Helper uninstalled."
    exit 0
}

# Validate Port
if ($Port -lt 1024 -or $Port -gt 65535) {
    throw "Port must be between 1024 and 65535 (got $Port)."
}

# Validate ModalUrl (https://*.modal.run, https://*.trycloudflare.com, or http://127.0.0.1:<port>)
$uri = $null
if (-not [Uri]::TryCreate($ModalUrl.Trim(), [UriKind]::Absolute, [ref]$uri)) {
    throw "Invalid -ModalUrl: $ModalUrl"
}
if ($uri.UserInfo) {
    throw "-ModalUrl must not contain embedded credentials."
}
if ($uri.AbsolutePath -ne "/" -or $uri.Query -or $uri.Fragment) {
    throw "-ModalUrl must not contain a path, query, or fragment."
}
$hostLower = $uri.Host.ToLowerInvariant()
if ($uri.Scheme -eq "https") {
    if (-not ($hostLower.EndsWith(".modal.run") -or $hostLower.EndsWith(".trycloudflare.com"))) {
        throw "HTTPS -ModalUrl host must end with .modal.run or .trycloudflare.com."
    }
} elseif ($uri.Scheme -eq "http") {
    if ($hostLower -notin @("127.0.0.1", "localhost", "::1")) {
        throw "HTTP -ModalUrl is allowed only for loopback hosts."
    }
} else {
    throw "-ModalUrl scheme must be https or http (loopback only)."
}
$NormalizedModalUrl = $ModalUrl.Trim().TrimEnd("/")

# Check prerequisites
if (-not (Get-Command "uv" -ErrorAction SilentlyContinue)) {
    throw "uv is not installed. Install via: powershell -ExecutionPolicy ByPass -c `"irm https://astral.sh/uv/install.ps1 | iex`""
}
if (-not (Get-Command "ffmpeg" -ErrorAction SilentlyContinue)) {
    throw "ffmpeg is not installed. Install via: winget install Gyan.FFmpeg"
}

# Install Python helper dependencies
Write-Host "Syncing Python helper dependencies with uv..."
Push-Location $RepoRoot
try {
    & uv sync --extra helper
    if ($LASTEXITCODE -ne 0) {
        throw "uv sync --extra helper failed with exit code $LASTEXITCODE"
    }
} finally {
    Pop-Location
}

# Create config dir and helper.env with user-only ACL
if (-not (Test-Path $ConfigDir)) {
    New-Item -ItemType Directory -Path $ConfigDir -Force | Out-Null
}

$envLines = @(
    "CHILDSAFE_MODAL_URL=$NormalizedModalUrl",
    "CHILDSAFE_HELPER_PORT=$Port"
)
if (-not [string]::IsNullOrEmpty($DemoCode)) {
    $envLines += "CHILDSAFE_DEMO_ACCESS_CODE=$DemoCode"
}
Set-Content -Path $EnvFile -Value $envLines -Encoding UTF8

# Restrict ACL on helper.env to current user only (no admin / SeSecurityPrivilege required)
$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls $EnvFile /inheritance:r /grant:r "${currentUser}:(F)" | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Warning "Could not tighten ACL on $EnvFile (exit code $LASTEXITCODE); continuing."
}

# Write PowerShell runner script that loads helper.env and starts local_helper.py
$runnerContent = @"
`$ErrorActionPreference = 'Stop'
`$envFile = '$EnvFile'
`$logFile = '$LogFile'
if ((Test-Path -LiteralPath `$logFile) -and ((Get-Item -LiteralPath `$logFile).Length -gt 2097152)) {
    Clear-Content -LiteralPath `$logFile
}
if (Test-Path `$envFile) {
    Get-Content `$envFile | ForEach-Object {
        if (`$_ -match '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
            Set-Item -Path "Env:`$(`$Matches[1])" -Value `$Matches[2]
        }
    }
}
Add-Content -LiteralPath `$logFile -Value "=== Starting ChildSafe Local Helper `$(Get-Date -Format o) ===" -Encoding UTF8
Set-Location -LiteralPath '$RepoRoot'
`$ErrorActionPreference = 'Continue'
`$venvPython = Join-Path '$RepoRoot' '.venv\Scripts\python.exe'
if (Test-Path -LiteralPath `$venvPython) {
    & `$venvPython scripts/local_helper.py 2>&1 | ForEach-Object { "`$_" } | Out-File -LiteralPath `$logFile -Append -Encoding UTF8
} else {
    & uv run --extra helper python scripts/local_helper.py 2>&1 | ForEach-Object { "`$_" } | Out-File -LiteralPath `$logFile -Append -Encoding UTF8
}
"@
Set-Content -Path $RunnerScript -Value $runnerContent -Encoding UTF8

# Create hidden Startup launcher (.vbs) so no terminal window flashes on login
$vbsContent = @"
Set WshShell = CreateObject("WScript.Shell")
WshShell.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""$RunnerScript""", 0, False
"@
Set-Content -Path $StartupVbs -Value $vbsContent -Encoding ASCII

# Restart immediately so Chrome can use the helper right away
Stop-HelperProcesses
Start-Process -FilePath "wscript.exe" -ArgumentList "`"$StartupVbs`"" -WindowStyle Hidden

Write-Host "ChildSafe Local Helper installed and started on http://127.0.0.1:$Port"
Write-Host "Config saved (user-only ACL): $EnvFile"
Write-Host "Auto-start launcher: $StartupVbs"
Write-Host "Log file: $LogFile"
