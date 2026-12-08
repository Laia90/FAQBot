[CmdletBinding()]
param(
    # Quelldatei der Demo-KB (bereits gefiltert, wie sie data/faq.csv im
    # Paket entspricht — nicht die Development-Quelldatei).
    [Parameter(Mandatory = $true)]
    [string]$FaqSource,

    # Golden-Set für den Seed-Quality-Lauf (Demo-KB).
    [string]$GoldenDataset = '',

    # Loadtest-Workload-CSV (nur relevant mit -WithLoadtest).
    [string]$LoadtestCases = '',

    # Profil-Overlay für den Quality-Lauf (evaluation/profiles/<name>.env).
    [string]$Profile = 'R3.1',

    [string]$Tag = 'Seed',
    [string]$Note = 'Seed-Eval-Lauf (Dashboard-Startwert, Demo-KB)',

    # Ziel der neu gebauten Seed-DB. Default: runs.db.candidate neben der
    # bestehenden Seed-DB — die aktuelle demo-seed/runs.db wird bewusst
    # NICHT angefasst; Freigabe = manuell umbenennen/überschreiben.
    [string]$OutPath = '',

    # Optionalen Quick-Loadtest mit in die Seed-DB aufnehmen (startet den
    # Server temporär selbst; braucht laufendes Ollama).
    [switch]$WithLoadtest,
    [int]$LoadtestRepeats = 2,
    [int]$LoadtestThreads = 1,

    # Befehle nur anzeigen, nicht ausführen.
    [switch]$DryRun,

    # Referenz-Konfiguration der Kind-Prozesse (Default: .env.example = die
    # Konfiguration, die auch im Demo-Paket ankommt). Damit ist der Seed-
    # Lauf unabhängig von der Development-.env; die Steuervariablen dieses
    # Skripts (FAQ_INPUT_FILE, DB_PATH, EVAL_RUNS_DB, GOLDEN_DATASET_FILE,
    # LOADTEST_WORKLOAD_FILE) gewinnen trotzdem.
    [string]$ConfigFile = '',
    # Ohne Profil ausführen; für einen Seed passend zur Paket-.env.example.
    [switch]$NoProfile
)

# ============================================
# Build-SeedDb: Seed-Run-DB (Dashboard-Startwert) unabhängig vom
# Development-Stand neu bauen. Eingaben (Quelle, Golden-Set, Loadtest-
# Workload, Profil) sind Parameter — es wird nichts aus der lokalen .env
# des Developments übernommen. Die bestehende demo-seed/runs.db bleibt
# unberührt; das Ergebnis landet unter -OutPath.
# ============================================

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$EvalRoot = Join-Path $RepositoryRoot '..\eval'
$Python = Join-Path $RepositoryRoot '.venv\Scripts\python.exe'

if (-not (Test-Path $Python)) {
    throw "venv-Python nicht gefunden: $Python (Repository .venv erforderlich)"
}
if (-not (Test-Path -LiteralPath $FaqSource)) {
    throw "FAQ-Quelle nicht gefunden: $FaqSource"
}

if (-not $GoldenDataset) {
    $GoldenDataset = Join-Path $EvalRoot 'data\golden_dataset.csv'
}
if (-not (Test-Path -LiteralPath $GoldenDataset)) {
    throw "Golden-Set nicht gefunden: $GoldenDataset"
}

if (-not $OutPath) {
    $OutPath = Join-Path $EvalRoot 'output\demo-seed\runs.db.candidate'
}
$OutDirectory = Split-Path $OutPath -Parent
if (-not (Test-Path $OutDirectory)) {
    New-Item -ItemType Directory -Path $OutDirectory -Force | Out-Null
}
if (Test-Path -LiteralPath $OutPath) {
    throw "Ziel existiert bereits: $OutPath (erst entfernen oder anderen -OutPath wählen — die bestehende Seed-DB wird nicht überschrieben)."
}

if ($WithLoadtest) {
    if (-not $LoadtestCases) {
        $LoadtestCases = Join-Path $EvalRoot 'data\synthetic_load_workload.csv'
    }
    if (-not (Test-Path -LiteralPath $LoadtestCases)) {
        throw "Loadtest-Workload nicht gefunden: $LoadtestCases"
    }
}

if (-not $ConfigFile) {
    $ConfigFile = Join-Path $RepositoryRoot '.env.example'
}
if (-not (Test-Path -LiteralPath $ConfigFile)) {
    throw "Referenz-Konfiguration nicht gefunden: $ConfigFile"
}

# --------------------------------------------
# Isolierter Workspace: Chroma + Run-DB außerhalb des Developments.
# --------------------------------------------
$Workspace = Join-Path ([System.IO.Path]::GetTempPath()) "faqbot-seed-$PID"
New-Item -ItemType Directory -Path (Join-Path $Workspace 'chroma') -Force | Out-Null

# Kontrollebenvariablen dieses Skripts (überschreiben die Referenz-Konfig).
$ControlEnv = @{
    'FAQ_INPUT_FILE'        = (Resolve-Path -LiteralPath $FaqSource).Path
    'DB_PATH'               = (Join-Path $Workspace 'chroma')
    'EVAL_RUNS_DB'          = (Join-Path $Workspace 'runs.db')
    'GOLDEN_DATASET_FILE'   = (Resolve-Path -LiteralPath $GoldenDataset).Path
}

$SeedEnv = @{}
# 1. Referenz-Konfiguration zeilenweise übernehmen (KEY=VALUE, Kommentare
#    und Leerzeilen aus; Anführungszeichen um Werte entfernen).
foreach ($Line in Get-Content -LiteralPath $ConfigFile) {
    $Trimmed = $Line.Trim()
    if (-not $Trimmed -or $Trimmed.StartsWith('#') -or -not $Trimmed.Contains('=')) {
        continue
    }
    $SeparatorIndex = $Trimmed.IndexOf('=')
    $Key = $Trimmed.Substring(0, $SeparatorIndex).Trim()
    $Value = $Trimmed.Substring($SeparatorIndex + 1).Trim()
    if (($Value.StartsWith('"') -and $Value.EndsWith('"')) -or
        ($Value.StartsWith("'") -and $Value.EndsWith("'"))) {
        $Value = $Value.Substring(1, $Value.Length - 2)
    }
    if ($Key) {
        $SeedEnv[$Key] = $Value
    }
}
# 2. Kontrollebenvariablen haben Vorrang.
foreach ($Key in $ControlEnv.Keys) {
    $SeedEnv[$Key] = $ControlEnv[$Key]
}

$PreviousEnv = @{}
foreach ($Key in $SeedEnv.Keys) {
    $PreviousEnv[$Key] = [System.Environment]::GetEnvironmentVariable($Key)
    Set-Item -Path "env:$Key" -Value $SeedEnv[$Key]
}

function Write-Step {
    param([string]$Message)
    Write-Host ''
    Write-Host "=== $Message ==="
}

function Invoke-WithProgress {
    param(
        [string]$Activity,
        [string]$Executable,
        [string[]]$Arguments,
        [string]$FailureMessage
    )

    $SerializedArguments = ConvertTo-Json -InputObject @($Arguments) -Compress
    $Job = Start-Job -ArgumentList $Executable, $SerializedArguments, $RepositoryRoot -ScriptBlock {
        param($Command, $ArgumentsJson, $WorkingDirectory)
        Set-Location -LiteralPath $WorkingDirectory
        $CommandArguments = @(ConvertFrom-Json -InputObject $ArgumentsJson)
        & $Command @CommandArguments 2>&1
        [pscustomobject]@{ ProgressExitCode = $LASTEXITCODE }
    }
    $Timer = [System.Diagnostics.Stopwatch]::StartNew()
    $ExitCode = $null

    try {
        if ($NoProfile) {
            $Profile = ''
        }

        while ($Job.State -eq 'Running' -or $Job.HasMoreData) {
            foreach ($Output in Receive-Job -Job $Job) {
                if ($Output.PSObject.Properties['ProgressExitCode']) {
                    $ExitCode = [int]$Output.ProgressExitCode
                } else {
                    Write-Host $Output
                }
            }
            if ($Job.State -eq 'Running') {
                Write-Progress -Activity $Activity -Status ("läuft seit {0:hh\:mm\:ss}" -f $Timer.Elapsed)
                Start-Sleep -Milliseconds 500
            }
        }

        if ($Job.State -eq 'Failed') {
            Receive-Job -Job $Job -ErrorAction Stop | Out-Null
        }
        if ($null -eq $ExitCode) {
            throw "Der Prozess für '$Activity' hat keinen Exit-Code geliefert."
        }
    } finally {
        $Timer.Stop()
        Write-Progress -Activity $Activity -Completed
        if ($Job.State -eq 'Running') {
            Stop-Job -Job $Job
        }
        Remove-Job -Job $Job -Force
    }

    if ($ExitCode -ne 0) {
        throw $FailureMessage
    }
}

try {
    Write-Host "Workspace: $Workspace"
    Write-Host "Seed-DB (Ziel): $OutPath"
    Write-Host "Referenz-Konfig: $ConfigFile"
    Write-Host "Quelle: $($SeedEnv['FAQ_INPUT_FILE'])"
    Write-Host "Golden-Set: $($SeedEnv['GOLDEN_DATASET_FILE'])"
    Write-Host "Profil: $Profile"

    # --------------------------------------------
    # 1. Demo-KB indexieren (Chroma + Zentroiden; braucht laufendes Ollama)
    # --------------------------------------------
    Write-Step '1/3 FAQ indexieren'
    $ImportCommand = 'import asyncio; from app.dependencies.db_update import update_service; asyncio.run(update_service.update_database())'
    if ($DryRun) {
        Write-Host "  (dry-run) $Python -c `"$ImportCommand`""
    }
    else {
        Invoke-WithProgress -Activity 'FAQ indexieren' `
            -Executable $Python -Arguments @('-c', $ImportCommand) `
            -FailureMessage 'FAQ-Indexierung fehlgeschlagen (läuft Ollama mit dem Embedding-Modell?).'
    }

    # --------------------------------------------
    # 2. Quality-Eval auf der Demo-KB (Profil-Overlay, eigener Tag)
    # --------------------------------------------
    Write-Step '2/3 Quality-Eval'
    $EvalArgs = @('-m', 'evaluation.evaluate', '--mode', 'quality')
    if ($Profile) {
        $EvalArgs += @('--profile', $Profile)
    }
    $EvalArgs += @('--tag', $Tag, '--note', $Note)
    if ($DryRun) {
        Write-Host "  (dry-run) $Python $($EvalArgs -join ' ')"
    }
    else {
        Invoke-WithProgress -Activity 'Quality-Eval ausführen' `
            -Executable $Python -Arguments $EvalArgs `
            -FailureMessage 'Quality-Eval fehlgeschlagen.'
    }

    # --------------------------------------------
    # 3. Optional: Quick-Loadtest gegen temporär gestarteten Server
    # --------------------------------------------
    if ($WithLoadtest) {
        Write-Step '3/3 Quick-Loadtest'
        Set-Item -Path 'env:LOADTEST_WORKLOAD_FILE' -Value ((Resolve-Path -LiteralPath $LoadtestCases).Path)
        $PreviousEnv['LOADTEST_WORKLOAD_FILE'] = $null

        $ServerProcess = $null
        if (-not $DryRun) {
            Push-Location $RepositoryRoot
            try {
                $ServerProcess = Start-Process -FilePath $Python `
                    -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000') `
                    -PassThru -NoNewWindow
            }
            finally {
                Pop-Location
            }
            $Ready = $false
            foreach ($Attempt in 1..60) {
                Start-Sleep -Milliseconds 1000
                Write-Progress -Activity 'Lokalen Server starten' `
                    -Status ("Warte auf Port 8000 ({0}/60 s)" -f $Attempt) `
                    -PercentComplete ([int](100 * $Attempt / 60))
                if ($ServerProcess.HasExited) { break }
                $Probe = New-Object Net.Sockets.TcpClient
                try {
                    $Probe.ConnectAsync('127.0.0.1', 8000).Wait(500) | Out-Null
                    $Ready = $Probe.Connected
                }
                catch {
                    $Ready = $false
                }
                finally {
                    $Probe.Dispose()
                }
                if ($Ready) { break }
            }
            Write-Progress -Activity 'Lokalen Server starten' -Completed
            if (-not $Ready) {
                if (-not $ServerProcess.HasExited) { Stop-Process -Id $ServerProcess.Id -Force }
                throw 'Server wurde nicht rechtzeitig bereit (Port 8000).'
            }
        }

        try {
            $LoadtestOutput = Join-Path $Workspace 'eval-output\Loadtest'
            $LoopArgs = @('-m', 'evaluation.request_looper', '--endpoint', 'quick',
                '--threads', "$LoadtestThreads", '--repeats', "$LoadtestRepeats",
                '--output-dir', $LoadtestOutput)
            if ($DryRun) {
                Write-Host "  (dry-run) $Python $($LoopArgs -join ' ')"
            }
            else {
                Invoke-WithProgress -Activity 'Quick-Loadtest ausführen' `
                    -Executable $Python -Arguments $LoopArgs `
                    -FailureMessage 'Loadtest fehlgeschlagen.'
            }
        }
        finally {
            if ($ServerProcess -and -not $ServerProcess.HasExited) {
                Stop-Process -Id $ServerProcess.Id -Force -ErrorAction SilentlyContinue
            }
        }
    }
    else {
        Write-Step '3/3 Quick-Loadtest (übersprungen — ohne -WithLoadtest)'
    }

    # --------------------------------------------
    # Ergebnis sichern
    # --------------------------------------------
    Write-Step 'Seed-DB sichern'
    if ($DryRun) {
        Write-Host "  (dry-run) Copy-Item $($SeedEnv['EVAL_RUNS_DB']) -> $OutPath"
    }
    else {
        Copy-Item -LiteralPath $SeedEnv['EVAL_RUNS_DB'] -Destination $OutPath
        Write-Host "Seed-Kandidat geschrieben: $OutPath"
        Write-Host ''
        Write-Host 'Weiteres Vorgehen:'
        Write-Host "  1. Kandidat prüfen (Dashboard/compare --tag $Tag)."
        Write-Host '  2. Nach Freigabe manuell ersetzen:'
        Write-Host '     eval\output\demo-seed\runs.db <- Kandidat umbenennen'
        Write-Host '     (die bisherige Seed-DB wurde vom Skript nicht angefasst).'
        Write-Host '  3. Demo-Paket neu bauen (New-DemoPackage).'
    }
}
finally {
    foreach ($Key in $PreviousEnv.Keys) {
        if ($null -eq $PreviousEnv[$Key]) {
            Remove-Item -Path "env:$Key" -ErrorAction SilentlyContinue
        }
        else {
            Set-Item -Path "env:$Key" -Value $PreviousEnv[$Key]
        }
    }
    if (Test-Path $Workspace) {
        Remove-Item -LiteralPath $Workspace -Recurse -Force -ErrorAction SilentlyContinue
    }
}
