#Requires -Version 5.1
<#
.SYNOPSIS
    Installs, manages, or uninstalls the ChildSafe AVT Local Helper Service on Windows (no admin required).
.PARAMETER ModalUrl
    Upstream Modal/cloudflared/loopback URL.
.PARAMETER Port
    Local loopback port (1024..65535, default 8000).
.PARAMETER DemoCode
    Optional demo access code (stored in user-only helper.env, never echoed).
.PARAMETER ExtensionId
    Optional Chrome extension ID allowed to call the local helper.
.PARAMETER Stop
    Stops the Scheduled Task and helper processes for this workspace without removing config or task.
.PARAMETER Status
    Checks the Scheduled Task state and probes http://127.0.0.1:<Port>/healthz.
.PARAMETER Uninstall
    Stops the helper, unregisters the Scheduled Task, removes Startup shortcuts and legacy artifacts.
#>
[CmdletBinding()]
param(
    [string]$ModalUrl = "https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run",
    [int]$Port = 8000,
    [string]$DemoCode = "",
    [string]$ExtensionId = "",
    [switch]$Stop,
    [switch]$Status,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"

$TaskName = "ChildSafeAVT_LocalHelper"
$ConfigDir = Join-Path $env:LOCALAPPDATA "ChildSafeAVT"
$EnvFile = Join-Path $ConfigDir "helper.env"
$LogFile = Join-Path $ConfigDir "helper.log"
$StartupDir = [Environment]::GetFolderPath("Startup")
$StartupLnk = Join-Path $StartupDir "ChildSafeAVT Local Helper.lnk"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$LocalHelperScript = Join-Path $RepoRoot "scripts\local_helper.py"
$CurrentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name

function Assert-NoControlChars {
    param(
        [string]$Value,
        [string]$ParamName
    )
    if (-not [string]::IsNullOrEmpty($Value) -and ($Value -match '[\x00-\x1F\x7F]')) {
        throw "$ParamName must not contain control characters (e.g. CR, LF, NUL)."
    }
}

function Normalize-PathForMatch {
    param([string]$PathValue)
    if ([string]::IsNullOrEmpty($PathValue)) {
        return ""
    }
    return $PathValue.Replace("/", "\").TrimEnd("\")
}

function Test-PortListening {
    param([int]$TargetPort)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect("127.0.0.1", $TargetPort, $null, $null)
        $connected = $async.AsyncWaitHandle.WaitOne(500, $false)
        if ($connected -and $client.Connected) {
            $client.EndConnect($async)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
        $client.Dispose()
    }
}

function Get-ListeningPids {
    param([int]$TargetPort)
    try {
        $conns = Get-NetTCPConnection -LocalPort $TargetPort -State Listen -ErrorAction SilentlyContinue
        if ($conns) {
            return @($conns | Select-Object -ExpandProperty OwningProcess -Unique)
        }
    } catch {
        # NetTCPIP cmdlet may be unavailable in constrained environments.
    }
    return @()
}

function Get-HealthStatus {
    param([int]$TargetPort)
    try {
        return Invoke-RestMethod -Uri "http://127.0.0.1:$TargetPort/healthz" -Method Get -TimeoutSec 2 -ErrorAction Stop
    } catch {
        return $null
    }
}

function Test-IsOurHelper {
    param($HealthResponse)
    return ($null -ne $HealthResponse) -and ($HealthResponse.mode -eq "local_helper")
}

function Stop-HelperTask {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -ne $task) {
        if ($task.State -eq "Running") {
            try {
                Stop-ScheduledTask -TaskName $TaskName -ErrorAction Stop
                Write-Host "Stopped Scheduled Task: $TaskName"
            } catch {
                Write-Warning "Could not stop Scheduled Task '$TaskName': $_"
            }
        }
    }
}

function Stop-RepoHelperProcesses {
    $normalizedRoot = Normalize-PathForMatch $RepoRoot
    $procs = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%' OR Name = 'uv.exe'" -ErrorAction SilentlyContinue |
        Where-Object {
            if (-not $_.CommandLine) {
                return $false
            }
            $cmdNorm = $_.CommandLine.Replace("/", "\")
            $hasHelper = $cmdNorm.IndexOf("local_helper.py", [StringComparison]::OrdinalIgnoreCase) -ge 0
            $hasRepo = $cmdNorm.IndexOf($normalizedRoot, [StringComparison]::OrdinalIgnoreCase) -ge 0
            return $hasHelper -and $hasRepo
        }

    foreach ($p in $procs) {
        try {
            Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop
            Write-Host "Stopped helper process PID $($p.ProcessId)."
        } catch {
            Write-Warning "Could not stop PID $($p.ProcessId): $_"
        }
    }
}

function Remove-LegacyArtifacts {
    $legacyPaths = @(
        (Join-Path $StartupDir "ChildSafeHelper.vbs"),
        (Join-Path $ConfigDir "ChildSafeHelper.vbs"),
        (Join-Path $ConfigDir "run_helper.ps1")
    )
    foreach ($path in $legacyPaths) {
        if (Test-Path -LiteralPath $path) {
            try {
                Remove-Item -LiteralPath $path -Force -ErrorAction Stop
                Write-Host "Removed legacy artifact: $path"
            } catch {
                Write-Warning "Could not remove legacy artifact '$path': $_"
            }
        }
    }

    if (Test-Path -LiteralPath $StartupDir) {
        $lnkFiles = Get-ChildItem -LiteralPath $StartupDir -Filter "*.lnk" -ErrorAction SilentlyContinue
        if ($lnkFiles) {
            $shell = $null
            try {
                $shell = New-Object -ComObject WScript.Shell
                foreach ($lnk in $lnkFiles) {
                    $shortcut = $null
                    try {
                        $shortcut = $shell.CreateShortcut($lnk.FullName)
                        $target = [string]$shortcut.TargetPath
                        $argsText = [string]$shortcut.Arguments
                        $isLegacy = (
                            ($target -match 'ChildSafeHelper\.vbs|run_helper\.ps1') -or
                            ($argsText -match 'ChildSafeHelper\.vbs|run_helper\.ps1')
                        )
                        if ($isLegacy) {
                            Remove-Item -LiteralPath $lnk.FullName -Force -ErrorAction Stop
                            Write-Host "Removed legacy shortcut: $($lnk.FullName)"
                        }
                    } catch {
                        Write-Warning "Could not inspect/remove shortcut '$($lnk.FullName)': $_"
                    } finally {
                        if ($null -ne $shortcut) {
                            [System.Runtime.InteropServices.Marshal]::ReleaseComObject($shortcut) | Out-Null
                        }
                    }
                }
            } finally {
                if ($null -ne $shell) {
                    [System.Runtime.InteropServices.Marshal]::ReleaseComObject($shell) | Out-Null
                }
            }
        }
    }
}

function Protect-ConfigDir {
    if (-not (Test-Path -LiteralPath $ConfigDir)) {
        New-Item -ItemType Directory -Path $ConfigDir -Force | Out-Null
    }
    # Tighten ACL on config directory BEFORE writing secrets (no admin / SeSecurityPrivilege needed).
    & icacls $ConfigDir /inheritance:r /grant:r "${CurrentUser}:(OI)(CI)(F)" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to tighten ACL on '$ConfigDir' with icacls (exit code $LASTEXITCODE)."
    }
}

function Write-HelperEnvAtomic {
    param([string[]]$Lines)
    $tempFile = Join-Path $ConfigDir ("helper.env.tmp." + [Guid]::NewGuid().ToString("N"))
    $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
    $content = ($Lines -join "`n") + "`n"
    try {
        [System.IO.File]::WriteAllText($tempFile, $content, $utf8NoBom)
        Move-Item -LiteralPath $tempFile -Destination $EnvFile -Force
    } finally {
        if (Test-Path -LiteralPath $tempFile) {
            Remove-Item -LiteralPath $tempFile -Force -ErrorAction SilentlyContinue
        }
    }
}

function Validate-Port {
    param([int]$TargetPort)
    if ($TargetPort -lt 1024 -or $TargetPort -gt 65535) {
        throw "Port must be between 1024 and 65535 (got $TargetPort)."
    }
}

# Validate port for all operational modes that probe or bind it
Validate-Port -TargetPort $Port

if ($Status) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -ne $task) {
        Write-Host "Scheduled Task '$TaskName': $($task.State)"
    } else {
        Write-Host "Scheduled Task '$TaskName': Not registered"
    }

    $health = Get-HealthStatus -TargetPort $Port
    if (Test-IsOurHelper $health) {
        $pids = Get-ListeningPids -TargetPort $Port
        $pidText = if ($pids.Count -gt 0) { $pids -join ", " } else { "unknown" }
        Write-Host "Health check: HEALTHY on http://127.0.0.1:$Port/healthz (mode=$($health.mode), PID=$pidText)"
        exit 0
    }

    if (Test-PortListening -TargetPort $Port) {
        $pids = Get-ListeningPids -TargetPort $Port
        $pidText = if ($pids.Count -gt 0) { $pids -join ", " } else { "unknown" }
        Write-Host "Health check: UNHEALTHY (port $Port is occupied by a non-helper process, PID=$pidText)"
    } else {
        Write-Host "Health check: NOT RUNNING on http://127.0.0.1:$Port/healthz"
    }
    if (Test-Path -LiteralPath $LogFile) {
        Write-Host "Log file: $LogFile"
    }
    exit 1
}

if ($Stop) {
    Stop-HelperTask
    Stop-RepoHelperProcesses
    Write-Host "ChildSafe Local Helper stopped for workspace: $RepoRoot"
    Write-Host "Scheduled Task and config were kept intact."
    exit 0
}

if ($Uninstall) {
    Stop-HelperTask
    Stop-RepoHelperProcesses
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -ne $task) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Unregistered Scheduled Task: $TaskName"
    }
    if (Test-Path -LiteralPath $StartupLnk) {
        Remove-Item -LiteralPath $StartupLnk -Force
        Write-Host "Removed Startup shortcut: $StartupLnk"
    }
    Remove-LegacyArtifacts
    if (Test-Path -LiteralPath $ConfigDir) {
        Write-Host "Config and logs kept at: $ConfigDir (remove manually if no longer needed)."
    }
    Write-Host "ChildSafe Local Helper uninstalled."
    exit 0
}

# Strict input validation (S2)
Assert-NoControlChars -Value $ModalUrl -ParamName "-ModalUrl"
Assert-NoControlChars -Value $DemoCode -ParamName "-DemoCode"
Assert-NoControlChars -Value $ExtensionId -ParamName "-ExtensionId"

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

# Foreign port collision check (C5)
if (Test-PortListening -TargetPort $Port) {
    $existingHealth = Get-HealthStatus -TargetPort $Port
    if (Test-IsOurHelper $existingHealth) {
        Write-Host "Detected running ChildSafe Local Helper on port $Port; stopping it for update."
    } else {
        $pids = Get-ListeningPids -TargetPort $Port
        $pidInfo = if ($pids.Count -gt 0) { " (PID: $($pids -join ', '))" } else { "" }
        throw "Port $Port on 127.0.0.1 is already in use by another process$pidInfo. Stop that process or re-run with -Port <other>."
    }
}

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

# Select Python executable (prefer pythonw.exe to avoid console flash)
$venvPythonw = Join-Path $RepoRoot ".venv\Scripts\pythonw.exe"
$venvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (Test-Path -LiteralPath $venvPythonw) {
    $PythonExe = $venvPythonw
} elseif (Test-Path -LiteralPath $venvPython) {
    $PythonExe = $venvPython
    Write-Warning "pythonw.exe not found; falling back to python.exe."
} else {
    throw "Could not find Python executable in '$RepoRoot\.venv\Scripts\' after uv sync."
}

# Prevent ACL TOCTOU (S3): tighten config dir ACL BEFORE writing helper.env
Protect-ConfigDir

$envLines = @(
    "CHILDSAFE_MODAL_URL=$NormalizedModalUrl",
    "CHILDSAFE_HELPER_PORT=$Port"
)
if (-not [string]::IsNullOrEmpty($DemoCode)) {
    $envLines += "CHILDSAFE_DEMO_ACCESS_CODE=$DemoCode"
}
if (-not [string]::IsNullOrEmpty($ExtensionId)) {
    $envLines += "CHILDSAFE_ALLOWED_EXTENSION_ID=$ExtensionId"
}
Write-HelperEnvAtomic -Lines $envLines

# Stop existing task/processes and remove legacy .vbs / run_helper.ps1 artifacts
Stop-HelperTask
Stop-RepoHelperProcesses
Remove-LegacyArtifacts

# Build direct pythonw arguments (no intermediate .vbs or generated .ps1 wrapper)
$HelperArgs = "`"$LocalHelperScript`" --env-file `"$EnvFile`" --log-file `"$LogFile`""

# Register user-level Scheduled Task (no admin / -RunLevel Highest)
$LaunchMode = ""
try {
    $action = New-ScheduledTaskAction -Execute $PythonExe -Argument $HelperArgs -WorkingDirectory $RepoRoot
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $CurrentUser
    $settings = New-ScheduledTaskSettingsSet `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -MultipleInstances IgnoreNew `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -Priority 7

    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force -ErrorAction Stop | Out-Null

    # Remove Startup .lnk fallback if previously created so logon does not launch twice
    if (Test-Path -LiteralPath $StartupLnk) {
        Remove-Item -LiteralPath $StartupLnk -Force -ErrorAction SilentlyContinue
    }

    Start-ScheduledTask -TaskName $TaskName -ErrorAction Stop
    $LaunchMode = "Scheduled Task ($TaskName)"
} catch {
    Write-Warning "Could not register/start Scheduled Task '$TaskName': $_"
    Write-Warning "Falling back to Startup shortcut (.lnk) launching python directly."

    $shell = $null
    $shortcut = $null
    try {
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut($StartupLnk)
        $shortcut.TargetPath = $PythonExe
        $shortcut.Arguments = $HelperArgs
        $shortcut.WorkingDirectory = $RepoRoot
        $shortcut.Description = "ChildSafe AVT Local Helper"
        $shortcut.Save()
    } finally {
        if ($null -ne $shortcut) {
            [System.Runtime.InteropServices.Marshal]::ReleaseComObject($shortcut) | Out-Null
        }
        if ($null -ne $shell) {
            [System.Runtime.InteropServices.Marshal]::ReleaseComObject($shell) | Out-Null
        }
    }

    Start-Process -FilePath $PythonExe -ArgumentList $HelperArgs -WorkingDirectory $RepoRoot
    $LaunchMode = "Startup Shortcut ($StartupLnk)"
}

# Post-start /healthz verification (C1): poll every 0.5 s for up to 10 s (20 attempts)
$healthy = $false
for ($attempt = 1; $attempt -le 20; $attempt++) {
    Start-Sleep -Milliseconds 500
    $health = Get-HealthStatus -TargetPort $Port
    if (Test-IsOurHelper $health) {
        $healthy = $true
        break
    }
}

if (-not $healthy) {
    Write-Host "ERROR: ChildSafe Local Helper did not pass /healthz verification on http://127.0.0.1:$Port/healthz within 10 seconds." -ForegroundColor Red
    if (Test-Path -LiteralPath $LogFile) {
        Write-Host "--- Last 20 lines of $LogFile ---"
        Get-Content -LiteralPath $LogFile -Tail 20 | ForEach-Object { Write-Host $_ }
        Write-Host "---------------------------------"
    }
    exit 1
}

$pids = Get-ListeningPids -TargetPort $Port
$pidText = if ($pids.Count -gt 0) { $pids -join ", " } else { "unknown" }

Write-Host "ChildSafe Local Helper installed and healthy on http://127.0.0.1:$Port"
Write-Host "Launch mode: $LaunchMode"
Write-Host "Process PID: $pidText"
Write-Host "Config (user-only ACL): $EnvFile"
Write-Host "Log file: $LogFile"
Write-Host "Manage: .\scripts\install_helper.ps1 -Status | -Stop | -Uninstall"
