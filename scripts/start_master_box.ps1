<#
.SYNOPSIS
    One-click launcher for the Multi-Rig AC Livery Master Box on Sim Rig #1 (Windows).
#>
[CmdletBinding()]
param(
    [switch]$NoFrontend,
    [switch]$NoRigAgent,
    [ValidateRange(1, 65535)]
    [int]$Port = 8000,
    [ValidateRange(1, 65535)]
    [int]$FrontendPort = 4200,
    [switch]$Help
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ($Help) {
    Write-Host @"
Usage: start_master_box.ps1 [options]

Options:
  -NoFrontend            Do not start the Angular dev dashboard
  -NoRigAgent            Do not start the local rig_agent process
  -Port <port>           FastAPI/uvicorn port (default: 8000)
  -FrontendPort <port>   Angular dev server port (default: 4200)
  -Help                  Show this help message
"@
    exit 0
}

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$VenvUvicorn = Join-Path $VenvDir "Scripts\uvicorn.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Python virtualenv not found at '$VenvDir'. Create it and install requirements.txt first:`n  cd `"$RepoRoot`"; python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt"
    exit 1
}
if (-not (Test-Path $VenvUvicorn)) {
    Write-Error "uvicorn.exe not found at '$VenvUvicorn'. Install requirements.txt first:`n  cd `"$RepoRoot`"; .\.venv\Scripts\pip install -r requirements.txt"
    exit 1
}

# Default MASTER_COOKIE_SECURE=false for plain LAN HTTP unless already set in env or .env.
$RootEnvFile = Join-Path $RepoRoot ".env"
$HasCookieInEnvFile = $false
if (Test-Path $RootEnvFile) {
    $HasCookieInEnvFile = [bool](Select-String -Path $RootEnvFile -Pattern '^\s*MASTER_COOKIE_SECURE=' -Quiet)
}
if ([string]::IsNullOrWhiteSpace($env:MASTER_COOKIE_SECURE) -and -not $HasCookieInEnvFile) {
    $env:MASTER_COOKIE_SECURE = "false"
}

$StartedProcesses = New-Object System.Collections.Generic.List[System.Diagnostics.Process]
$TempProxyFile = $null

function Stop-ProcessTree {
    param([System.Diagnostics.Process]$Process)
    if ($null -eq $Process) {
        return
    }
    try {
        if (-not $Process.HasExited) {
            & taskkill.exe /PID $Process.Id /T /F *> $null
            if ($LASTEXITCODE -ne 0 -and -not $Process.HasExited) {
                Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue
            }
        }
    }
    catch {
        # Ignore cleanup races when process already exited.
    }
}

function Get-LanIPv4 {
    try {
        $addrs = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop |
            Where-Object {
                $_.IPAddress -notlike "127.*" -and
                $_.IPAddress -notlike "169.254.*" -and
                $_.AddressState -eq "Preferred"
            } |
            Sort-Object -Property InterfaceMetric
        if ($addrs) {
            return ($addrs | Select-Object -First 1).IPAddress
        }
    }
    catch {
        # Fallback below
    }

    try {
        $sock = New-Object System.Net.Sockets.Socket(
            [System.Net.Sockets.AddressFamily]::InterNetwork,
            [System.Net.Sockets.SocketType]::Dgram,
            [System.Net.Sockets.ProtocolType]::Udp
        )
        $sock.Connect("8.8.8.8", 80)
        $ip = ([System.Net.IPEndPoint]$sock.LocalEndPoint).Address.ToString()
        $sock.Close()
        return $ip
    }
    catch {
        return "127.0.0.1"
    }
}

Push-Location $RepoRoot
try {
    Write-Host "==> Seeding Master Box database (idempotent)..."
    & $VenvPython -m src.master.seed
    if ($LASTEXITCODE -ne 0) {
        throw "Database seeding failed with exit code $LASTEXITCODE"
    }

    Write-Host "==> Starting Master Box API on 0.0.0.0:$Port..."
    $UvicornProc = Start-Process `
        -FilePath $VenvUvicorn `
        -ArgumentList @("src.master.app:app", "--host", "0.0.0.0", "--port", "$Port") `
        -WorkingDirectory $RepoRoot `
        -NoNewWindow `
        -PassThru
    $StartedProcesses.Add($UvicornProc)

    $HealthUrl = "http://127.0.0.1:$Port/api/v1/health"
    Write-Host "==> Waiting for API health at $HealthUrl..."
    $Ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        if ($UvicornProc.HasExited) {
            throw "Master Box API exited prematurely with code $($UvicornProc.ExitCode)."
        }
        try {
            $Resp = Invoke-WebRequest -Uri $HealthUrl -UseBasicParsing -TimeoutSec 2
            if ($Resp.StatusCode -eq 200) {
                $Ready = $true
                break
            }
        }
        catch {
            Start-Sleep -Milliseconds 500
        }
    }

    if (-not $Ready) {
        throw "Master Box API did not become healthy within 30s at $HealthUrl."
    }
    Write-Host "==> Master Box API is ready."

    if (-not $NoFrontend) {
        $FrontendDir = Join-Path $RepoRoot "frontend_wesley"
        $NpmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
        if (-not $NpmCmd) {
            $NpmCmd = Get-Command npm -ErrorAction SilentlyContinue
        }
        if (-not $NpmCmd) {
            throw "npm not found on PATH. Install Node.js/npm or pass -NoFrontend."
        }
        if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
            throw "'$FrontendDir\node_modules' not found. Run 'npm install' in frontend_wesley\ or pass -NoFrontend."
        }

        $FrontendArgs = @("start", "--", "--host", "0.0.0.0", "--port", "$FrontendPort")
        if ($Port -ne 8000) {
            $TempProxyFile = Join-Path ([System.IO.Path]::GetTempPath()) ("ac_livery_proxy_" + [System.Guid]::NewGuid().ToString("N") + ".json")
            @{
                "/api" = @{
                    target       = "http://127.0.0.1:$Port"
                    secure       = $false
                    changeOrigin = $true
                }
            } | ConvertTo-Json -Depth 4 | Set-Content -Path $TempProxyFile -Encoding UTF8
            $FrontendArgs += @("--proxy-config", $TempProxyFile)
            Write-Host "==> Using temporary Angular proxy config targeting http://127.0.0.1:$Port (default proxy.conf.json uses :8000)"
        }

        Write-Host "==> Starting Angular Dashboard on 0.0.0.0:$FrontendPort..."
        $FrontendProc = Start-Process `
            -FilePath $NpmCmd.Source `
            -ArgumentList $FrontendArgs `
            -WorkingDirectory $FrontendDir `
            -NoNewWindow `
            -PassThru
        $StartedProcesses.Add($FrontendProc)
    }

    if (-not $NoRigAgent) {
        $RigEnvFile = Join-Path $RepoRoot "src\rig_agent\.env"
        $RigEnvExample = Join-Path $RepoRoot "src\rig_agent\.env.example"
        if (Test-Path $RigEnvFile) {
            Write-Host "==> Starting local rig_agent using $RigEnvFile..."
            $RigProc = Start-Process `
                -FilePath $VenvPython `
                -ArgumentList @("-m", "src.rig_agent", "--env-file", $RigEnvFile) `
                -WorkingDirectory $RepoRoot `
                -NoNewWindow `
                -PassThru
            $StartedProcesses.Add($RigProc)
        }
        else {
            Write-Host "Note: Local rig_agent skipped because '$RigEnvFile' does not exist."
            Write-Host "      To enable Rig #1 sync on this machine, copy the example and configure RIG_TOKEN / MASTER_URL / AC_CARS_DIR:"
            Write-Host "        Copy-Item `"$RigEnvExample`" `"$RigEnvFile`""
        }
    }

    $LanIp = Get-LanIPv4
    Write-Host ""
    Write-Host "============================================================"
    Write-Host " Master Box Running"
    Write-Host "------------------------------------------------------------"
    if (-not $NoFrontend) {
        Write-Host " Dashboard (Local): http://127.0.0.1:$FrontendPort"
        Write-Host " Dashboard (LAN):   http://${LanIp}:$FrontendPort"
    }
    Write-Host " API Docs (Local):  http://127.0.0.1:${Port}/api/v1/docs"
    Write-Host " API Docs (LAN):    http://${LanIp}:${Port}/api/v1/docs"
    Write-Host "============================================================"
    Write-Host "Press Ctrl+C to stop all services."
    Write-Host ""

    while (-not $UvicornProc.HasExited) {
        Start-Sleep -Milliseconds 500
    }
    if ($UvicornProc.ExitCode -ne 0) {
        throw "Master Box API exited with code $($UvicornProc.ExitCode)."
    }
}
finally {
    if ($StartedProcesses.Count -gt 0) {
        Write-Host ""
        Write-Host "Shutting down Master Box services..."
        for ($i = $StartedProcesses.Count - 1; $i -ge 0; $i--) {
            Stop-ProcessTree -Process $StartedProcesses[$i]
        }
    }
    if ($TempProxyFile -and (Test-Path $TempProxyFile)) {
        Remove-Item -Path $TempProxyFile -Force -ErrorAction SilentlyContinue
    }
    Pop-Location
}
