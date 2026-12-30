#Requires -Version 5.1
<#
.SYNOPSIS
    Installs, manages, or uninstalls the ChildSafe AVT Local Helper Service on Windows (no admin required).
.PARAMETER ModalUrl
    Upstream Modal/cloudflared/loopback URL.
.PARAMETER Port
    Local loopback port (1024..65535, default 8000).
.PARAMETER DemoCode
    Optional demo access code (stored in user-only helper.env, never echoed). Prefer -PromptDemoCode.
.PARAMETER PromptDemoCode
    Prompts securely for the demo access code via Read-Host -AsSecureString.
.PARAMETER ExtensionId
    Optional Chrome extension ID allowed to call the local helper.
.PARAMETER Stop
    Stops the Scheduled Task and helper processes for this workspace without removing config or task.
.PARAMETER Status
    Checks the Scheduled Task state and probes http://127.0.0.1:<Port>/healthz.
.PARAMETER Uninstall
    Stops the helper, unregisters the Scheduled Task, removes Startup shortcuts and legacy artifacts.
#>
[CmdletBinding(DefaultParameterSetName = 'Install', SupportsShouldProcess = $true, ConfirmImpact = 'Medium')]
param(
    [Parameter(ParameterSetName = 'Install')]
    [string]$ModalUrl = "https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run",

    [Parameter(ParameterSetName = 'Install')]
    [Parameter(ParameterSetName = 'Status')]
    [Parameter(ParameterSetName = 'Stop')]
    [Parameter(ParameterSetName = 'Uninstall')]
    [int]$Port = 8000,

    [Parameter(ParameterSetName = 'Install')]
    [string]$DemoCode = "",

    [Parameter(ParameterSetName = 'Install')]
    [switch]$PromptDemoCode,

    [Parameter(ParameterSetName = 'Install')]
    [string]$ExtensionId = "",

    [Parameter(ParameterSetName = 'Stop', Mandatory = $true)]
    [switch]$Stop,

    [Parameter(ParameterSetName = 'Status', Mandatory = $true)]
    [switch]$Status,

    [Parameter(ParameterSetName = 'Uninstall', Mandatory = $true)]
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$TaskName = "ChildSafeAVT_LocalHelper"
$ConfigDir = Join-Path $env:LOCALAPPDATA "ChildSafeAVT"
$EnvFile = Join-Path $ConfigDir "helper.env"
$LogFile = Join-Path $ConfigDir "helper.log"
$InstallLogFile = Join-Path $ConfigDir "install.log"
$StartupDir = [Environment]::GetFolderPath("Startup")
$StartupLnk = Join-Path $StartupDir "ChildSafeAVT Local Helper.lnk"
$RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
$LocalHelperScript = Join-Path $RepoRoot "scripts\local_helper.py"

$CurrentIdentity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$CurrentUser = $CurrentIdentity.Name
$CurrentUserSid = $CurrentIdentity.User.Value
$CurrentPrincipal = [System.Security.Principal.WindowsPrincipal]::new($CurrentIdentity)
if ($CurrentPrincipal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Warning "Running as Administrator is NOT required for ChildSafe Local Helper. Elevation under another account can install into the wrong user profile."
}

function Write-InstallLog {
    param(
        [string]$Message,
        [ValidateSet('INFO', 'WARN', 'ERROR')]
        [string]$Level = 'INFO'
    )
    if ($WhatIfPreference) {
        return
    }
    try {
        if (-not (Test-Path -LiteralPath $ConfigDir)) {
            [System.IO.Directory]::CreateDirectory($ConfigDir) | Out-Null
        }
        if (Test-Path -LiteralPath $InstallLogFile) {
            $info = [System.IO.FileInfo]::new($InstallLogFile)
            if ($info.Length -gt 524288) {
                $rotated = $InstallLogFile + ".1"
                Move-Item -LiteralPath $InstallLogFile -Destination $rotated -Force
            }
        }
        $ts = [DateTime]::UtcNow.ToString("o")
        $line = "[$ts] [$Level] $Message" + [Environment]::NewLine
        $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
        [System.IO.File]::AppendAllText($InstallLogFile, $line, $utf8NoBom)
    } catch {
        # Best-effort audit log; never block lifecycle operations if logging fails.
    }
}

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

function Get-ConfiguredPortFromEnv {
    if (-not (Test-Path -LiteralPath $EnvFile)) {
        return $null
    }
    try {
        $lines = Get-Content -LiteralPath $EnvFile -ErrorAction Stop
        foreach ($line in $lines) {
            if ($line -match '^\s*CHILDSAFE_HELPER_PORT\s*=\s*(\d+)\s*$') {
                $parsed = 0
                if ([int]::TryParse($Matches[1], [ref]$parsed) -and $parsed -ge 1024 -and $parsed -le 65535) {
                    return $parsed
                }
            }
        }
    } catch {
        # Ignore unreadable helper.env and fall back to default port.
    }
    return $null
}

function Read-SecureDemoCode {
    $sec = Read-Host "Enter Demo Access Code" -AsSecureString
    $bstr = [IntPtr]::Zero
    try {
        $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
        return [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    } finally {
        if ($bstr -ne [IntPtr]::Zero) {
            [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
    }
}

function Test-PortListening {
    param([int]$TargetPort)
    $client = New-Object System.Net.Sockets.TcpClient
    $async = $null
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
        if ($null -ne $async -and $null -ne $async.AsyncWaitHandle) {
            $async.AsyncWaitHandle.Close()
        }
        $client.Close()
        $client.Dispose()
    }
}

function Get-ListeningPids {
    param([int]$TargetPort)
    try {
        $conns = Get-NetTCPConnection -LocalPort $TargetPort -State Listen -ErrorAction SilentlyContinue
        if ($null -ne $conns) {
            return @($conns | Select-Object -ExpandProperty OwningProcess -Unique)
        }
    } catch {
        # NetTCPIP cmdlet may be unavailable in constrained environments.
    }
    return @()
}

function Get-HealthStatus {
    param([int]$TargetPort)
    $req = $null
    $resp = $null
    $stream = $null
    $reader = $null
    try {
        $req = [System.Net.HttpWebRequest]::Create("http://127.0.0.1:$TargetPort/healthz")
        $req.Method = "GET"
        $req.Proxy = $null
        $req.Timeout = 2000
        $req.ReadWriteTimeout = 2000
        $resp = $req.GetResponse()
        $stream = $resp.GetResponseStream()
        if ($null -eq $stream) {
            return $null
        }
        $reader = [System.IO.StreamReader]::new($stream, [System.Text.UTF8Encoding]::new($false))
        $body = $reader.ReadToEnd()
        if ([string]::IsNullOrWhiteSpace($body)) {
            return $null
        }
        return ($body | ConvertFrom-Json)
    } catch {
        return $null
    } finally {
        if ($null -ne $reader) { $reader.Close() }
        if ($null -ne $stream) { $stream.Close() }
        if ($null -ne $resp) { $resp.Close() }
    }
}

function Test-IsOurHelper {
    param($HealthResponse)
    return (
        ($null -ne $HealthResponse) -and
        ($null -ne $HealthResponse.PSObject.Properties['mode']) -and
        ($HealthResponse.mode -eq 'local_helper')
    )
}

function Stop-HelperTask {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -ne $task) {
        if ($task.State -eq "Running") {
            if ($PSCmdlet.ShouldProcess($TaskName, "Stop Scheduled Task")) {
                try {
                    Stop-ScheduledTask -TaskName $TaskName -ErrorAction Stop
                    Write-Host "Stopped Scheduled Task: $TaskName"
                    Write-InstallLog -Message "Stopped Scheduled Task: $TaskName"
                } catch {
                    Write-Warning "Could not stop Scheduled Task '$TaskName': $_"
                    Write-InstallLog -Level WARN -Message "Could not stop Scheduled Task '$TaskName': $_"
                }
            }
        }
    }
}

function Stop-RepoHelperProcesses {
    $normalizedRoot = Normalize-PathForMatch $RepoRoot
    $procs = @(Get-CimInstance Win32_Process -Filter "Name LIKE 'python%' OR Name = 'uv.exe'" -ErrorAction SilentlyContinue |
        Where-Object {
            if (-not $_.CommandLine) {
                return $false
            }
            $cmdNorm = $_.CommandLine.Replace("/", "\")
            $hasHelper = $cmdNorm.IndexOf("local_helper.py", [StringComparison]::OrdinalIgnoreCase) -ge 0
            $hasRepo = $cmdNorm.IndexOf($normalizedRoot, [StringComparison]::OrdinalIgnoreCase) -ge 0
            return $hasHelper -and $hasRepo
        })

    foreach ($p in $procs) {
        if ($PSCmdlet.ShouldProcess("PID $($p.ProcessId)", "Stop helper process")) {
            try {
                Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop
                Write-Host "Stopped helper process PID $($p.ProcessId)."
                Write-InstallLog -Message "Stopped helper process PID $($p.ProcessId)."
            } catch {
                Write-Warning "Could not stop PID $($p.ProcessId): $_"
                Write-InstallLog -Level WARN -Message "Could not stop PID $($p.ProcessId): $_"
            }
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
            if ($PSCmdlet.ShouldProcess($path, "Remove legacy artifact")) {
                try {
                    Remove-Item -LiteralPath $path -Force -ErrorAction Stop
                    Write-Host "Removed legacy artifact: $path"
                    Write-InstallLog -Message "Removed legacy artifact: $path"
                } catch {
                    Write-Warning "Could not remove legacy artifact '$path': $_"
                    Write-InstallLog -Level WARN -Message "Could not remove legacy artifact '$path': $_"
                }
            }
        }
    }

    if (Test-Path -LiteralPath $StartupDir) {
        $lnkFiles = @(Get-ChildItem -LiteralPath $StartupDir -Filter "*.lnk" -ErrorAction SilentlyContinue)
        if ($lnkFiles.Count -gt 0) {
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
                            if ($PSCmdlet.ShouldProcess($lnk.FullName, "Remove legacy shortcut")) {
                                Remove-Item -LiteralPath $lnk.FullName -Force -ErrorAction Stop
                                Write-Host "Removed legacy shortcut: $($lnk.FullName)"
                                Write-InstallLog -Message "Removed legacy shortcut: $($lnk.FullName)"
                            }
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
    if ($PSCmdlet.ShouldProcess($ConfigDir, "Create config directory and tighten user-only SID ACL")) {
        [System.IO.Directory]::CreateDirectory($ConfigDir) | Out-Null
        # Tighten ACL on config directory BEFORE writing secrets (no admin / SeSecurityPrivilege needed).
        $global:LASTEXITCODE = 0
        $icaclsOut = & icacls $ConfigDir /inheritance:r /grant:r "*${CurrentUserSid}:(OI)(CI)(F)" 2>&1
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to tighten ACL on '$ConfigDir' with icacls (exit code $LASTEXITCODE): $icaclsOut"
        }
    }
}

function Write-HelperEnvAtomic {
    param([string[]]$Lines)
    if (-not $PSCmdlet.ShouldProcess($EnvFile, "Write helper environment file atomically")) {
        return
    }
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

# For Status, Stop, and Uninstall, auto-read configured port from helper.env if -Port was not explicitly passed.
if (($PSCmdlet.ParameterSetName -in @('Status', 'Stop', 'Uninstall')) -and (-not $PSBoundParameters.ContainsKey('Port'))) {
    $configuredPort = Get-ConfiguredPortFromEnv
    if ($null -ne $configuredPort) {
        $Port = $configuredPort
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
        $listeningPids = @(Get-ListeningPids -TargetPort $Port)
        $pidText = if ($listeningPids.Count -gt 0) { $listeningPids -join ", " } else { "unknown" }
        Write-Host "Health check: HEALTHY on http://127.0.0.1:$Port/healthz (mode=$($health.mode), PID=$pidText)"
        exit 0
    }

    if (Test-PortListening -TargetPort $Port) {
        $listeningPids = @(Get-ListeningPids -TargetPort $Port)
        $pidText = if ($listeningPids.Count -gt 0) { $listeningPids -join ", " } else { "unknown" }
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
    Write-InstallLog -Message "Stop completed for workspace: $RepoRoot (port=$Port)"
    Write-Host "ChildSafe Local Helper stopped for workspace: $RepoRoot"
    Write-Host "Scheduled Task and config were kept intact."
    exit 0
}

if ($Uninstall) {
    Stop-HelperTask
    Stop-RepoHelperProcesses
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -ne $task) {
        if ($PSCmdlet.ShouldProcess($TaskName, "Unregister Scheduled Task")) {
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
            Write-Host "Unregistered Scheduled Task: $TaskName"
            Write-InstallLog -Message "Unregistered Scheduled Task: $TaskName"
        }
    }
    if (Test-Path -LiteralPath $StartupLnk) {
        if ($PSCmdlet.ShouldProcess($StartupLnk, "Remove Startup shortcut")) {
            Remove-Item -LiteralPath $StartupLnk -Force
            Write-Host "Removed Startup shortcut: $StartupLnk"
            Write-InstallLog -Message "Removed Startup shortcut: $StartupLnk"
        }
    }
    Remove-LegacyArtifacts
    if (Test-Path -LiteralPath $ConfigDir) {
        Write-Host "Config and logs kept at: $ConfigDir (remove manually if no longer needed)."
    }
    Write-InstallLog -Message "Uninstall completed for workspace: $RepoRoot (port=$Port)"
    Write-Host "ChildSafe Local Helper uninstalled."
    exit 0
}

# Handle DemoCode input hygiene
if ($PSBoundParameters.ContainsKey('DemoCode') -and $PromptDemoCode) {
    throw "Specify either -DemoCode or -PromptDemoCode, not both."
}
if ($PSBoundParameters.ContainsKey('DemoCode') -and (-not [string]::IsNullOrEmpty($DemoCode))) {
    Write-Warning "Passing -DemoCode on the command line may save it to PSReadLine history; prefer -PromptDemoCode."
}
if ($PromptDemoCode) {
    $DemoCode = Read-SecureDemoCode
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
        $listeningPids = @(Get-ListeningPids -TargetPort $Port)
        $pidInfo = if ($listeningPids.Count -gt 0) { " (PID: $($listeningPids -join ', '))" } else { "" }
        throw "Port $Port on 127.0.0.1 is already in use by another process$pidInfo. Stop that process or re-run with -Port <other>."
    }
}

# Check prerequisites
if (-not (Get-Command "uv" -ErrorAction SilentlyContinue)) {
    throw "uv is not installed. Install via: winget install --id=astral-sh.uv -e (see https://docs.astral.sh/uv/)"
}
if (-not (Get-Command "ffmpeg" -ErrorAction SilentlyContinue)) {
    throw "ffmpeg is not installed. Install via: winget install Gyan.FFmpeg"
}

Write-InstallLog -Message "Install started (port=$Port, modal_url=$NormalizedModalUrl, has_demo_code=$(-not [string]::IsNullOrEmpty($DemoCode)))"

# Install Python helper dependencies
Write-Host "Syncing Python helper dependencies with uv..."
if ($PSCmdlet.ShouldProcess($RepoRoot, "Run uv sync --extra helper")) {
    Push-Location -LiteralPath $RepoRoot
    try {
        $global:LASTEXITCODE = 0
        & uv sync --extra helper
        if ($LASTEXITCODE -ne 0) {
            Write-InstallLog -Level ERROR -Message "uv sync --extra helper failed with exit code $LASTEXITCODE"
            throw "uv sync --extra helper failed with exit code $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
}

# Select Python executable (prefer pythonw.exe to avoid console flash)
$venvPythonw = Join-Path $RepoRoot ".venv\Scripts\pythonw.exe"
$venvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (Test-Path -LiteralPath $venvPythonw) {
    $PythonExe = $venvPythonw
} elseif (Test-Path -LiteralPath $venvPython) {
    $PythonExe = $venvPython
    Write-Warning "pythonw.exe not found; falling back to python.exe."
} elseif ($WhatIfPreference) {
    $PythonExe = $venvPythonw
    Write-Host "WhatIf: Using expected Python path $PythonExe"
} else {
    Write-InstallLog -Level ERROR -Message "Could not find Python executable in '$RepoRoot\.venv\Scripts\' after uv sync."
    throw "Could not find Python executable in '$RepoRoot\.venv\Scripts\' after uv sync."
}

# Prevent ACL TOCTOU (S3): tighten config dir ACL BEFORE writing helper.env
Protect-ConfigDir

$envLines = [System.Collections.Generic.List[string]]::new()
$envLines.Add("CHILDSAFE_MODAL_URL=$NormalizedModalUrl")
$envLines.Add("CHILDSAFE_HELPER_PORT=$Port")
if (-not [string]::IsNullOrEmpty($DemoCode)) {
    $envLines.Add("CHILDSAFE_DEMO_ACCESS_CODE=$DemoCode")
}
if (-not [string]::IsNullOrEmpty($ExtensionId)) {
    $envLines.Add("CHILDSAFE_ALLOWED_EXTENSION_ID=$ExtensionId")
}
Write-HelperEnvAtomic -Lines $envLines.ToArray()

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
        -StartWhenAvailable `
        -MultipleInstances IgnoreNew `
        -RestartCount 10 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -Priority 7

    if ($PSCmdlet.ShouldProcess($TaskName, "Register Scheduled Task")) {
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force -ErrorAction Stop | Out-Null
    }

    # Remove Startup .lnk fallback if previously created so logon does not launch twice
    if (Test-Path -LiteralPath $StartupLnk) {
        if ($PSCmdlet.ShouldProcess($StartupLnk, "Remove obsolete Startup shortcut fallback")) {
            Remove-Item -LiteralPath $StartupLnk -Force -ErrorAction SilentlyContinue
        }
    }

    if ($PSCmdlet.ShouldProcess($TaskName, "Start Scheduled Task")) {
        Start-ScheduledTask -TaskName $TaskName -ErrorAction Stop
    }
    $LaunchMode = "Scheduled Task ($TaskName)"
} catch {
    Write-Warning "Could not register/start Scheduled Task '$TaskName': $_"
    Write-Warning "Falling back to Startup shortcut (.lnk) launching python directly."
    Write-InstallLog -Level WARN -Message "Scheduled Task failed ($TaskName): $_; falling back to Startup shortcut."

    if ($PSCmdlet.ShouldProcess($StartupLnk, "Create Startup shortcut fallback")) {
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
    }

    if ($PSCmdlet.ShouldProcess($PythonExe, "Start helper process directly")) {
        Start-Process -FilePath $PythonExe -ArgumentList $HelperArgs -WorkingDirectory $RepoRoot
    }
    $LaunchMode = "Startup Shortcut ($StartupLnk)"
}

if ($WhatIfPreference) {
    Write-Host "WhatIf: Skipping /healthz verification polling loop (dry run)."
    Write-Host "Planned launch mode: $LaunchMode"
    Write-Host "Planned config (user-only ACL): $EnvFile"
    Write-Host "Planned log file: $LogFile"
    exit 0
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
    Write-InstallLog -Level ERROR -Message "Helper failed /healthz verification on http://127.0.0.1:$Port/healthz within 10 seconds."
    Write-Host "ERROR: ChildSafe Local Helper did not pass /healthz verification on http://127.0.0.1:$Port/healthz within 10 seconds." -ForegroundColor Red
    if (Test-Path -LiteralPath $LogFile) {
        Write-Host "--- Last 20 lines of $LogFile ---"
        Get-Content -LiteralPath $LogFile -Tail 20 | ForEach-Object { Write-Host $_ }
        Write-Host "---------------------------------"
    }
    exit 1
}

$listeningPids = @(Get-ListeningPids -TargetPort $Port)
$pidText = if ($listeningPids.Count -gt 0) { $listeningPids -join ", " } else { "unknown" }

Write-InstallLog -Message "Install succeeded (port=$Port, mode=$LaunchMode, PID=$pidText)"

Write-Host "ChildSafe Local Helper installed and healthy on http://127.0.0.1:$Port"
Write-Host "Launch mode: $LaunchMode"
Write-Host "Process PID: $pidText"
Write-Host "Config (user-only ACL): $EnvFile"
Write-Host "Log file: $LogFile"
Write-Host "Manage: .\scripts\install_helper.ps1 -Status | -Stop | -Uninstall"
