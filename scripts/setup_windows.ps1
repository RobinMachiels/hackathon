[CmdletBinding()]
param(
    [string]$AcCarsDir = ""
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path (Join-Path $VenvDir "Scripts") "python.exe"
$RequirementsPath = Join-Path $RepoRoot "requirements.txt"
$EnvPath = Join-Path $RepoRoot ".env"
$ServerPath = Join-Path (Join-Path (Join-Path $RepoRoot "src") "mcp_server") "server.py"
$SmokeTestPath = Join-Path $PSScriptRoot "test_mcp_stdio.py"

function Write-Step {
    param([string]$Message)
    Write-Host "`n==> $Message" -ForegroundColor Cyan
}

function Find-Python310Plus {
    $candidates = @(
        @{ Exe = "py"; PrefixArgs = @("-3") },
        @{ Exe = "python"; PrefixArgs = @() },
        @{ Exe = "python3"; PrefixArgs = @() }
    )

    foreach ($cand in $candidates) {
        $cmd = Get-Command $cand.Exe -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }

        try {
            $versionArgs = $cand.PrefixArgs + @(
                "-c",
                "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}|{sys.executable}')"
            )
            $out = & $cand.Exe @versionArgs 2>$null
            if ($LASTEXITCODE -ne 0 -or -not $out) { continue }

            $line = ($out | Select-Object -First 1).ToString().Trim()
            $parts = $line.Split("|", 2)
            $verParts = $parts[0].Split(".")
            $major = [int]$verParts[0]
            $minor = [int]$verParts[1]
            if (($major -gt 3) -or ($major -eq 3 -and $minor -ge 10)) {
                return @{
                    Exe = $parts[1]
                    Version = $parts[0]
                }
            }
        }
        catch {
            continue
        }
    }

    return $null
}

function Find-AssettoCorsaCarsDir {
    $steamRoots = New-Object System.Collections.Generic.List[string]

    # 1. Query Steam registry locations
    $regChecks = @(
        @{ Path = "HKCU:\Software\Valve\Steam"; Name = "SteamPath" },
        @{ Path = "HKLM:\SOFTWARE\WOW6432Node\Valve\Steam"; Name = "InstallPath" },
        @{ Path = "HKLM:\SOFTWARE\Valve\Steam"; Name = "InstallPath" }
    )
    foreach ($reg in $regChecks) {
        try {
            if (Test-Path $reg.Path) {
                $val = (Get-ItemProperty -Path $reg.Path -ErrorAction SilentlyContinue).($reg.Name)
                if ($val) {
                    $normalized = $val.ToString().Replace("/", "\").TrimEnd("\")
                    if (-not $steamRoots.Contains($normalized)) {
                        $steamRoots.Add($normalized)
                    }
                }
            }
        }
        catch {
            # Ignore inaccessible registry keys
        }
    }

    # 2. Common default Steam library roots
    $commonRoots = @(
        "C:\Program Files (x86)\Steam",
        "C:\Program Files\Steam",
        "D:\SteamLibrary",
        "E:\SteamLibrary",
        "F:\SteamLibrary",
        "D:\Steam",
        "E:\Steam"
    )
    foreach ($root in $commonRoots) {
        if (-not $steamRoots.Contains($root)) {
            $steamRoots.Add($root)
        }
    }

    # 3. Parse libraryfolders.vdf from any discovered Steam root
    $allLibraryRoots = New-Object System.Collections.Generic.List[string]
    foreach ($root in $steamRoots) {
        if (-not $allLibraryRoots.Contains($root)) {
            $allLibraryRoots.Add($root)
        }
        $vdfPath = [System.IO.Path]::Combine($root, "steamapps", "libraryfolders.vdf")
        if (Test-Path $vdfPath) {
            try {
                $vdfContent = Get-Content -Path $vdfPath -Raw -Encoding UTF8
                $vdfMatches = [regex]::Matches($vdfContent, '"path"\s+"([^"]+)"')
                foreach ($m in $vdfMatches) {
                    $libPath = $m.Groups[1].Value.Replace("\\", "\").TrimEnd("\")
                    if ($libPath -and -not $allLibraryRoots.Contains($libPath)) {
                        $allLibraryRoots.Add($libPath)
                    }
                }
            }
            catch {
                # Ignore malformed VDF
            }
        }
    }

    # 4. Return first matching Assetto Corsa content\cars path
    foreach ($libRoot in $allLibraryRoots) {
        $candidate = [System.IO.Path]::Combine(
            $libRoot, "steamapps", "common", "assettocorsa", "content", "cars"
        )
        if (Test-Path -Path $candidate -PathType Container) {
            return $candidate
        }
    }

    return ""
}

Write-Step "Checking Python 3.10+"
$pyInfo = Find-Python310Plus
if (-not $pyInfo) {
    Write-Error "Python 3.10 or newer was not found on PATH. Install Python 3.10+ from https://www.python.org/downloads/ and re-run."
    exit 1
}
Write-Host "Found Python $($pyInfo.Version) at $($pyInfo.Exe)" -ForegroundColor Green

Write-Step "Creating virtual environment at $VenvDir"
if (-not (Test-Path $VenvPython)) {
    & $pyInfo.Exe -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Failed to create virtual environment."
        exit 1
    }
}
else {
    Write-Host "Using existing .venv at $VenvDir"
}

Write-Step "Installing dependencies from requirements.txt"
if (-not (Test-Path $RequirementsPath)) {
    Write-Error "requirements.txt not found at $RequirementsPath"
    exit 1
}
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r $RequirementsPath
if ($LASTEXITCODE -ne 0) {
    Write-Error "Failed to install Python dependencies."
    exit 1
}

Write-Step "Resolving Assetto Corsa content\cars directory"
$ResolvedAcCarsDir = ""
if ($AcCarsDir -and $AcCarsDir.Trim() -ne "") {
    $ResolvedAcCarsDir = $AcCarsDir.Trim()
    if (-not (Test-Path -Path $ResolvedAcCarsDir -PathType Container)) {
        Write-Warning "Provided -AcCarsDir does not exist yet: $ResolvedAcCarsDir"
    }
    else {
        Write-Host "Using provided AC_CARS_DIR: $ResolvedAcCarsDir" -ForegroundColor Green
    }
}
else {
    $detected = Find-AssettoCorsaCarsDir
    if ($detected) {
        $ResolvedAcCarsDir = $detected
        Write-Host "Auto-detected Assetto Corsa cars folder: $ResolvedAcCarsDir" -ForegroundColor Green
    }
    else {
        Write-Warning "Could not auto-detect Assetto Corsa content\cars across Steam libraries."
        Write-Warning "Writing empty AC_CARS_DIR to .env (server will use .local_ac_cars fallback until configured)."
        Write-Warning "Re-run with: .\scripts\setup_windows.ps1 -AcCarsDir 'C:\path\to\assettocorsa\content\cars'"
    }
}

Write-Step "Writing $EnvPath"
$envContent = "AC_CARS_DIR=$ResolvedAcCarsDir`r`n"
[System.IO.File]::WriteAllText($EnvPath, $envContent, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "Wrote .env with AC_CARS_DIR=$ResolvedAcCarsDir"

Write-Step "Running STDIO MCP smoke test"
Push-Location $RepoRoot
try {
    & $VenvPython $SmokeTestPath
    if ($LASTEXITCODE -ne 0) {
        Write-Error "STDIO MCP smoke test failed with exit code $LASTEXITCODE."
        exit $LASTEXITCODE
    }
}
finally {
    Pop-Location
}

$EnvBlock = @{}
if ($ResolvedAcCarsDir) {
    $EnvBlock["AC_CARS_DIR"] = $ResolvedAcCarsDir
}
else {
    $EnvBlock["AC_CARS_DIR"] = "C:\Program Files (x86)\Steam\steamapps\common\assettocorsa\content\cars"
}

$McpConfigObj = @{
    mcpServers = @{
        "ac-livery" = @{
            command = $VenvPython
            args    = @($ServerPath)
            env     = $EnvBlock
        }
    }
}
$McpConfigJson = $McpConfigObj | ConvertTo-Json -Depth 5

Write-Step "Setup complete! Ready-to-paste MCP configs"
Write-Host "Claude Desktop config (%APPDATA%\Claude\claude_desktop_config.json):" -ForegroundColor Yellow
Write-Host $McpConfigJson
Write-Host "`nAntigravity MCP config (paste into mcpServers in your Antigravity MCP settings):" -ForegroundColor Yellow
Write-Host $McpConfigJson
