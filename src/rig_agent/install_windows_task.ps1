<#
.SYNOPSIS
    Installs (or removes) a Windows Task Scheduler job that runs rig_agent at system startup.

.DESCRIPTION
    Configures rig_agent to run at startup ("Run whether user is logged on or not")
    with automatic restart on failure and no execution time limit, suitable for
    dedicated Assetto Corsa sim rigs.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\install_windows_task.ps1
    powershell -ExecutionPolicy Bypass -File .\install_windows_task.ps1 -TaskName "AC_Rig_Agent" -EnvFile "C:\ac-rig-agent\.env"
    powershell -ExecutionPolicy Bypass -File .\install_windows_task.ps1 -Uninstall
#>

[CmdletBinding()]
param(
    [string]$TaskName = "AC_Livery_Rig_Agent",
    [string]$PythonExe = "",
    [string]$WorkDir = "",
    [string]$EnvFile = "",
    [string]$UserId = "SYSTEM",
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"

if ($Uninstall) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $existing) {
        Write-Host "Scheduled task '$TaskName' does not exist."
        exit 0
    }
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Uninstalled scheduled task '$TaskName'."
    exit 0
}

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Resolve-Path (Join-Path $ScriptDir "..\..")

if ([string]::IsNullOrWhiteSpace($WorkDir)) {
    if (Test-Path (Join-Path $RepoRoot "src\rig_agent\rig_agent.py")) {
        $WorkDir = $RepoRoot.Path
    } else {
        $WorkDir = $ScriptDir
    }
}

if ([string]::IsNullOrWhiteSpace($PythonExe)) {
    $VenvPython = Join-Path $WorkDir ".venv\Scripts\python.exe"
    if (Test-Path $VenvPython) {
        $PythonExe = $VenvPython
    } else {
        $PythonCmd = Get-Command python -ErrorAction SilentlyContinue
        if ($null -eq $PythonCmd) {
            throw "Could not find python.exe. Pass -PythonExe explicitly or create .venv."
        }
        $PythonExe = $PythonCmd.Source
    }
}

if (-not (Test-Path $PythonExe)) {
    throw "Python executable not found at: $PythonExe"
}

if ([string]::IsNullOrWhiteSpace($EnvFile)) {
    $CandidateEnv = Join-Path $WorkDir ".env"
    if (Test-Path $CandidateEnv) {
        $EnvFile = $CandidateEnv
    } else {
        $LocalEnv = Join-Path $ScriptDir ".env"
        if (Test-Path $LocalEnv) {
            $EnvFile = $LocalEnv
        }
    }
}

if ([string]::IsNullOrWhiteSpace($EnvFile) -or -not (Test-Path $EnvFile)) {
    Write-Warning "No .env file found. Ensure MASTER_URL, RIG_TOKEN, and AC_CARS_DIR are configured before starting the task."
}

$EntryScript = Join-Path $ScriptDir "rig_agent.py"
if (Test-Path (Join-Path $WorkDir "src\rig_agent\__main__.py")) {
    $AgentArgs = "-m src.rig_agent"
} else {
    $AgentArgs = "`"$EntryScript`""
}

if (-not [string]::IsNullOrWhiteSpace($EnvFile)) {
    $AgentArgs = "$AgentArgs --env-file `"$EnvFile`""
}

$Action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument $AgentArgs `
    -WorkingDirectory $WorkDir

$Trigger = New-ScheduledTaskTrigger -AtStartup

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Days 0)

# "Run whether user is logged on or not": ServiceAccount for SYSTEM, S4U for named user
if ($UserId -eq "SYSTEM" -or $UserId -eq "NT AUTHORITY\SYSTEM") {
    $Principal = New-ScheduledTaskPrincipal `
        -UserId "NT AUTHORITY\SYSTEM" `
        -LogonType ServiceAccount `
        -RunLevel Highest
} else {
    $Principal = New-ScheduledTaskPrincipal `
        -UserId $UserId `
        -LogonType S4U `
        -RunLevel Highest
}

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Principal $Principal `
    -Description "Outbound-only Assetto Corsa multi-rig livery sync agent (rig_agent)." `
    -Force | Out-Null

Write-Host "Registered scheduled task '$TaskName':"
Write-Host "  Python:    $PythonExe"
Write-Host "  Args:      $AgentArgs"
Write-Host "  WorkDir:   $WorkDir"
Write-Host "  Principal: $UserId (Run whether user is logged on or not)"
Write-Host ""
Write-Host "To start immediately: Start-ScheduledTask -TaskName `"$TaskName`""
