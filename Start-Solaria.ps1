param(
    [ValidateSet("Auto", "Demo", "Model")]
    [string]$Mode = "Auto"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

try {
    $Host.UI.RawUI.WindowTitle = "Solaria Classroom Launcher"
} catch {
}

$RepoRoot = $PSScriptRoot
$AiDir = Join-Path $RepoRoot "SolariaAI"
$McDir = Join-Path $RepoRoot "SolariaMC"
$PythonExe = Join-Path $AiDir ".venv\Scripts\python.exe"
$ClassifierExe = Join-Path $AiDir ".venv\Scripts\solaria-classifier.exe"
$RunsDir = Join-Path $AiDir "runs"
$DataDir = Join-Path $AiDir "TrainingDataset"
$Gradlew = Join-Path $McDir "gradlew.bat"
$ConsoleUrl = "http://127.0.0.1:8000/"
$HealthUrl = "http://127.0.0.1:8000/v1/health"

function Get-JavaMajorVersion {
    param([string]$JavaExe)
    if (-not (Test-Path $JavaExe)) {
        return $null
    }
    try {
        $prevPref = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        $out = & $JavaExe -version 2>&1 | Out-String
        $ErrorActionPreference = $prevPref
        if ($out -match 'version\s+"(\d+)(?:\.\d+)?') {
            return [int]$Matches[1]
        }
        if ($out -match '\b(?:openjdk|java)\s+(\d+)\b') {
            return [int]$Matches[1]
        }
    } catch {
    }
    return $null
}

function Find-Java25Home {
    if ($env:JAVA_HOME) {
        $candidate = Join-Path $env:JAVA_HOME "bin\java.exe"
        if ((Get-JavaMajorVersion $candidate) -eq 25) {
            return $env:JAVA_HOME
        }
    }

    $cmd = Get-Command java -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -and ((Get-JavaMajorVersion $cmd.Source) -eq 25)) {
        return Split-Path (Split-Path $cmd.Source -Parent) -Parent
    }

    $roots = @()
    if ($env:USERPROFILE) {
        $roots += (Join-Path $env:USERPROFILE ".jdks\*")
    }
    if ($env:ProgramFiles) {
        $roots += (Join-Path $env:ProgramFiles "Eclipse Adoptium\jdk-25*")
        $roots += (Join-Path $env:ProgramFiles "Java\jdk-25*")
        $roots += (Join-Path $env:ProgramFiles "Microsoft\jdk-25*")
    }
    if ($env:LOCALAPPDATA) {
        $roots += (Join-Path $env:LOCALAPPDATA "Programs\Eclipse Adoptium\jdk-25*")
    }

    foreach ($pattern in $roots) {
        foreach ($dir in (Get-ChildItem -Path $pattern -Directory -ErrorAction SilentlyContinue)) {
            $exe = Join-Path $dir.FullName "bin\java.exe"
            if ((Get-JavaMajorVersion $exe) -eq 25) {
                return $dir.FullName
            }
        }
    }
    return $null
}

function Test-Port8000Busy {
    $tcp = $null
    try {
        $tcp = New-Object System.Net.Sockets.TcpClient
        $iar = $tcp.BeginConnect("127.0.0.1", 8000, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne(300, $false)) {
            $tcp.EndConnect($iar)
            return $true
        }
    } catch {
    } finally {
        if ($null -ne $tcp) {
            $tcp.Close()
        }
    }
    try {
        $listeners = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
        if ($listeners) {
            return $true
        }
    } catch {
    }
    return $false
}

function New-UrlSafeToken {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
    } finally {
        $rng.Dispose()
    }
    return [Convert]::ToBase64String($bytes).Replace("+", "-").Replace("/", "_").TrimEnd("=")
}

function Get-ClassroomModelReadiness {
    param(
        [string]$ModelPath,
        [string]$MetaPath
    )
    if (-not ((Test-Path $ModelPath) -and (Test-Path $MetaPath))) {
        return [pscustomobject]@{
            Exists = $false
            Tier = "not_ready"
            Label = "Not ready"
            Summary = "No trained classroom model found at SolariaAI\runs\classroom\model.onnx."
        }
    }
    try {
        $meta = Get-Content -Path $MetaPath -Raw -Encoding UTF8 | ConvertFrom-Json
        $testAcc = $meta.test_accuracy
        $testCount = $meta.test_count
        if ($null -eq $testAcc -or $null -eq $testCount -or ([int]$testCount) -le 0 -or ([double]$testAcc) -lt 0.20) {
            return [pscustomobject]@{
                Exists = $true
                Tier = "not_ready"
                Label = "Not ready"
                Summary = "Classroom model exists, but its test score is missing or below 20%."
            }
        }
        if (([int]$testCount) -ge 50 -and ([double]$testAcc) -ge 0.60) {
            $pct = [math]::Round(([double]$testAcc) * 100)
            return [pscustomobject]@{
                Exists = $true
                Tier = "ready"
                Label = "Ready"
                Summary = "Ready ($pct% on $testCount unseen drawings). Suggestions are usually right, and you still review every scan."
            }
        }
        $expPct = [math]::Round(([double]$testAcc) * 100)
        return [pscustomobject]@{
            Exists = $true
            Tier = "experimental"
            Label = "Experimental"
            Summary = "Experimental ($expPct% on $testCount unseen drawings). Expect to correct many scans."
        }
    } catch {
        return [pscustomobject]@{
            Exists = $true
            Tier = "not_ready"
            Label = "Not ready"
            Summary = "Classroom model metadata could not be read cleanly."
        }
    }
}

function Clear-TokenClipboardIfUnchanged {
    param([string]$TokenValue)
    try {
        $current = Get-Clipboard -Raw -ErrorAction Stop
        if ($null -ne $current -and $current.Trim() -eq $TokenValue) {
            try {
                Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
                [System.Windows.Forms.Clipboard]::Clear()
            } catch {
                cmd.exe /c "type nul | clip" | Out-Null
            }
            return $true
        }
    } catch {
    }
    return $false
}

Write-Host "=== Solaria Classroom Launcher ===" -ForegroundColor Cyan

# Prevent a stale shell token from shadowing SOLARIA_STARTUP_TOKEN_FILE.
Remove-Item Env:SOLARIA_STARTUP_TOKEN -ErrorAction SilentlyContinue

if (-not ((Test-Path $PythonExe) -and (Test-Path $ClassifierExe))) {
    Write-Host "[ERROR] Python environment not found at SolariaAI\.venv." -ForegroundColor Red
    Write-Host "Run Section 1 (First-Time Online Setup) in SolariaAI\TEACHER_GUIDE.md first."
    exit 1
}

if (-not (Test-Path $Gradlew)) {
    Write-Host "[ERROR] Minecraft launcher gradlew.bat not found under SolariaMC." -ForegroundColor Red
    exit 1
}

$java25Home = Find-Java25Home
if (-not $java25Home) {
    Write-Host "[ERROR] Java 25 was not found." -ForegroundColor Red
    Write-Host "Install Eclipse Adoptium JDK 25 (or set JAVA_HOME) and try again."
    exit 1
}
$env:JAVA_HOME = $java25Home
$env:Path = (Join-Path $java25Home "bin") + [IO.Path]::PathSeparator + $env:Path
Write-Host "[OK] Java 25 ready."

$torchHome = if ($env:TORCH_HOME) { $env:TORCH_HOME } else { Join-Path $env:USERPROFILE ".cache\torch" }
$ckptDir = Join-Path $torchHome "hub\checkpoints"
$cachedWeights = Get-ChildItem -Path $ckptDir -Filter "mobilenet_v3_small-*.pth" -ErrorAction SilentlyContinue | Where-Object { $_.Length -gt 0 }
if ($cachedWeights) {
    Write-Host "[OK] Offline weights (mobilenet_v3_small) cached."
} else {
    Write-Host "[WARN] Offline mobilenet_v3_small weights are not cached yet." -ForegroundColor Yellow
    Write-Host "       Scanning works offline. For offline training, run cache-weights while online."
}

if (Test-Port8000Busy) {
    Write-Host "[ERROR] Port 8000 is already in use by an earlier Solaria window or another app." -ForegroundColor Red
    Write-Host "Close any running Solaria window and run Start-Solaria.cmd again."
    exit 1
}

$tokenDir = Join-Path $env:LOCALAPPDATA "Solaria"
$tokenFile = Join-Path $tokenDir "startup-token.txt"
New-Item -ItemType Directory -Path $tokenDir -Force | Out-Null
$token = New-UrlSafeToken
[System.IO.File]::WriteAllText($tokenFile, ($token + "`n"), [System.Text.Encoding]::ASCII)

$currentIdentity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls.exe $tokenDir /inheritance:r /grant:r "${currentIdentity}:(OI)(CI)(F)" | Out-Null
& icacls.exe $tokenFile /inheritance:r /grant:r "${currentIdentity}:(F)" | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[WARN] Could not tighten ACL on startup-token.txt via icacls." -ForegroundColor Yellow
}
$env:SOLARIA_STARTUP_TOKEN_FILE = $tokenFile
Write-Host "[OK] Fresh startup token saved for this session."

$modelPath = Join-Path $RunsDir "classroom\model.onnx"
$metaPath = Join-Path $RunsDir "classroom\model.onnx.metadata.json"
$readiness = Get-ClassroomModelReadiness -ModelPath $modelPath -MetaPath $metaPath

$useMock = $true
if ($Mode -eq "Demo") {
    $useMock = $true
} elseif ($Mode -eq "Model") {
    if (-not $readiness.Exists) {
        Write-Host "[ERROR] -Mode Model requested, but SolariaAI\runs\classroom\model.onnx was not found." -ForegroundColor Red
        exit 1
    }
    $useMock = $false
} else {
    Write-Host "Model status: [$($readiness.Label)] $($readiness.Summary)"
    if (-not $readiness.Exists) {
        Write-Host "Recommendation: Start Demo mode (Demo mode: Synthetic result, not real recognition.)." -ForegroundColor Yellow
        $choice = Read-Host "Press Enter for Demo mode (Recommended), or type Q to quit"
        if ($choice -match '^[Qq]') {
            exit 0
        }
        $useMock = $true
    } elseif ($readiness.Tier -eq "not_ready") {
        Write-Host "Recommendation: Use Demo mode until you have a stronger model." -ForegroundColor Yellow
        Write-Host "  [1] Start Demo mode (Recommended)"
        Write-Host "  [2] Start with this Not ready model anyway"
        Write-Host "  [Q] Quit"
        $choice = Read-Host "Choose 1, 2, or Q (default 1)"
        if ($choice -match '^[Qq]') {
            exit 0
        }
        $useMock = ($choice -ne "2")
    } elseif ($readiness.Tier -eq "experimental") {
        Write-Host "  [1] Start with Experimental model (expect to correct many scans)"
        Write-Host "  [2] Start Demo mode instead"
        Write-Host "  [Q] Quit"
        $choice = Read-Host "Choose 1, 2, or Q (default 1)"
        if ($choice -match '^[Qq]') {
            exit 0
        }
        $useMock = ($choice -eq "2")
    } else {
        $useMock = $false
    }
}

$serveArgs = @(
    "serve",
    "--host", "127.0.0.1",
    "--port", "8000",
    "--runs-dir", $RunsDir,
    "--data-dir", $DataDir
)
if ($useMock) {
    $serveArgs += "--mock"
    Write-Host "Starting SolariaAI in Demo mode (Demo mode: Synthetic result, not real recognition.)..." -ForegroundColor Yellow
} else {
    $serveArgs += @("--model", $modelPath, "--metadata", $metaPath)
    Write-Host "Starting SolariaAI with classroom ONNX model..." -ForegroundColor Green
}

$serverProc = $null
$clipCleared = $false

try {
    $serverProc = Start-Process -FilePath $ClassifierExe -ArgumentList $serveArgs -WorkingDirectory $RepoRoot -WindowStyle Hidden -PassThru

    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        if ($serverProc.HasExited) {
            throw "SolariaAI stopped unexpectedly with exit code $($serverProc.ExitCode)."
        }
        try {
            $health = Invoke-RestMethod -Uri $HealthUrl -Headers @{ Authorization = "Bearer $token" } -TimeoutSec 2
            if ($health -and $health.status -eq "ok") {
                $ready = $true
                break
            }
        } catch {
        }
        Start-Sleep -Milliseconds 500
    }

    if (-not $ready) {
        throw "SolariaAI did not become ready on $HealthUrl within 30 seconds."
    }

    Set-Clipboard -Value $token
    $clipSetAt = Get-Date
    Write-Host "[OK] SolariaAI is ready on 127.0.0.1:8000." -ForegroundColor Green

    Start-Process $ConsoleUrl
    Write-Host ""
    Write-Host "1. Teacher Console opened at $ConsoleUrl" -ForegroundColor Cyan
    Write-Host "   Paste the startup token with Ctrl+V and click Connect (clipboard auto-clears in 60s)."
    Write-Host "2. Starting Minecraft (SolariaMC)..." -ForegroundColor Cyan
    Write-Host "   Keep this window open until class ends."
    Write-Host ""

    $mcProc = Start-Process -FilePath $Gradlew -ArgumentList @("-p", $McDir, "runClient") -WorkingDirectory $RepoRoot -NoNewWindow -PassThru
    while (-not $mcProc.HasExited) {
        if ((-not $clipCleared) -and (((Get-Date) - $clipSetAt).TotalSeconds -ge 60)) {
            if (Clear-TokenClipboardIfUnchanged -TokenValue $token) {
                Write-Host "[OK] Startup token cleared from clipboard after 60 seconds."
            }
            $clipCleared = $true
        }
        if ($serverProc.HasExited) {
            Write-Host "[WARN] SolariaAI stopped unexpectedly (exit code $($serverProc.ExitCode))." -ForegroundColor Red
            break
        }
        Start-Sleep -Seconds 1
    }

    if (-not $clipCleared) {
        if (Clear-TokenClipboardIfUnchanged -TokenValue $token) {
            Write-Host "[OK] Startup token cleared from clipboard."
        }
        $clipCleared = $true
    }

    if (-not $serverProc.HasExited) {
        Write-Host ""
        Read-Host "Minecraft exited. Press Enter to stop SolariaAI and close this window" | Out-Null
    }
} finally {
    if (-not $clipCleared) {
        [void](Clear-TokenClipboardIfUnchanged -TokenValue $token)
    }
    if ($null -ne $serverProc -and (-not $serverProc.HasExited)) {
        try {
            Stop-Process -Id $serverProc.Id -Force -ErrorAction SilentlyContinue
            Write-Host "SolariaAI stopped."
        } catch {
        }
    }
}
