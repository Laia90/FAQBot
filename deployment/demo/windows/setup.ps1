[CmdletBinding()]
param(
    [switch]$InstallOllama,
    [switch]$PullModels,
    [switch]$InitializeFaq,
    [switch]$RunEval
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProjectRoot = $PSScriptRoot
Push-Location $ProjectRoot

function Invoke-WithProgress {
    param(
        [string]$Activity,
        [string]$Executable,
        [string[]]$Arguments,
        [string]$FailureMessage
    )

    $SerializedArguments = ConvertTo-Json -InputObject @($Arguments) -Compress
    $Job = Start-Job -ArgumentList $Executable, $SerializedArguments, $ProjectRoot -ScriptBlock {
        param($Command, $ArgumentsJson, $WorkingDirectory)
        Set-Location -LiteralPath $WorkingDirectory
        $CommandArguments = @(ConvertFrom-Json -InputObject $ArgumentsJson)
        & $Command @CommandArguments 2>&1
        [pscustomobject]@{ ProgressExitCode = $LASTEXITCODE }
    }
    $Timer = [System.Diagnostics.Stopwatch]::StartNew()
    $ExitCode = $null

    try {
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
    $BasePython = $null
    foreach ($Candidate in @('python', 'python3', 'py')) {
        $Cmd = Get-Command $Candidate -ErrorAction SilentlyContinue
        if ($Cmd) { $BasePython = $Cmd.Source; break }
    }
    if (-not $BasePython) {
        throw 'Kein Python gefunden. Installiere Python 3.x und stelle sicher, dass es im PATH liegt.'
    }

    & $BasePython --version
    if ($LASTEXITCODE -ne 0) {
        throw "Python unter $BasePython ist nicht ausführbar."
    }

    $Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path $Python)) {
        & $BasePython -m venv .venv
        if ($LASTEXITCODE -ne 0) {
            throw 'Could not create the virtual environment.'
        }
    }

    Invoke-WithProgress -Activity 'Python-Abhängigkeiten installieren' `
        -Executable $Python -Arguments @('-m', 'pip', 'install', '-r', 'requirements.txt') `
        -FailureMessage 'Installing Python dependencies failed.'

    if (-not (Test-Path '.env')) {
        Copy-Item '.env.example' '.env'
        Write-Host 'Created .env from .env.example.'
    } else {
        Write-Host 'Kept existing .env.'
    }

    New-Item -ItemType Directory -Path '.\data' -Force | Out-Null

    # -----------------------------------------------
    # Update statt Neuinstallation: Seed-Run-DB nur uebernehmen, wenn
    # lokal noch keine runs.db existiert; danach den Installationsstand
    # pruefen (Run-DB-Schema migrieren, Chroma-Index gegen die Quelle).
    # -----------------------------------------------
    if (-not (Test-Path 'eval\output\runs.db') -and (Test-Path 'eval\output\runs.seed.db')) {
        New-Item -ItemType Directory -Path 'eval\output' -Force | Out-Null
        Copy-Item 'eval\output\runs.seed.db' 'eval\output\runs.db'
        Write-Host 'Seed-Run-DB uebernommen: eval/output/runs.seed.db -> eval/output/runs.db'
    }

    $StateOutput = & $Python install_state.py 2>&1
    $StateExit = $LASTEXITCODE
    $StateOutput | ForEach-Object { Write-Host $_ }
    if ($StateExit -eq 3) {
        throw 'Die vorhandene eval/output/runs.db hat ein neueres Schema als dieses Paket. Bitte das Paket in einer Version verwenden, die dieses Schema kennt (Downgrade wird nicht unterstuetzt).'
    }
    if ($StateExit -eq 2) {
        Write-Host 'Hinweis: Chroma-Index nicht aktuell. Nach dem Setup (mit laufendem Ollama) -InitializeFaq ausfuehren — der Import ist inkrementell.'
    }

    $OllamaCommand = Get-Command ollama -ErrorAction SilentlyContinue
    $OllamaPath = if ($OllamaCommand) { $OllamaCommand.Source } else { $null }
    if ($InstallOllama -and -not $OllamaPath) {
        $Winget = Get-Command winget -ErrorAction SilentlyContinue
        if (-not $Winget) {
            throw 'winget was not found. Install Ollama manually, then rerun setup.ps1.'
        }

        Invoke-WithProgress -Activity 'Ollama installieren' `
            -Executable $Winget.Source `
            -Arguments @('install', '--id', 'Ollama.Ollama', '--exact', '--accept-package-agreements', '--accept-source-agreements') `
            -FailureMessage 'Ollama installation failed or was cancelled.'

        $OllamaCommand = Get-Command ollama -ErrorAction SilentlyContinue
        $OllamaPath = if ($OllamaCommand) { $OllamaCommand.Source } else { $null }
        if (-not $OllamaPath) {
            $Candidates = @(
                (Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'),
                (Join-Path $env:ProgramFiles 'Ollama\ollama.exe')
            )
            $OllamaPath = $Candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
        }

        if (-not $OllamaPath) {
            throw 'Ollama was installed. Open or restart Ollama, then rerun setup.ps1 -PullModels -InitializeFaq.'
        }
    }

    if ($PullModels -or $InitializeFaq -or $RunEval) {
        if (-not $OllamaPath) {
            throw 'Ollama is not installed. Install it, then rerun setup.ps1 -PullModels -InitializeFaq.'
        }
    }

    if ($PullModels) {
        # Embedding-Modell fuer Chroma + Zentroiden (in .env.example konfiguriert).
        Invoke-WithProgress -Activity 'Embedding-Modell herunterladen' `
            -Executable $OllamaPath -Arguments @('pull', 'qwen3-embedding:latest') `
            -FailureMessage 'Downloading the qwen3-embedding model failed. Make sure Ollama is running, then retry.'
        # Decision-Model: im Demo-Standard aus (DECISION_MODEL_WEIGHTS=[0,0,0,0]).
        # Wer die DM-Features aktiviert, zieht zusaetzlich:
        #   ollama pull laya:322m-multilingual-bf16
    }

    if ($RunEval -and -not ($InitializeFaq -or (Test-Path '.\data\chroma'))) {
        throw '-RunEval needs an indexed FAQ first: run setup.ps1 -InitializeFaq (with Ollama running).'
    }

    if ($InitializeFaq) {
        $ImportCommand = 'import asyncio; from app.dependencies.db_update import update_service; asyncio.run(update_service.update_database())'
        Invoke-WithProgress -Activity 'FAQ indexieren' `
            -Executable $Python -Arguments @('-c', $ImportCommand) `
            -FailureMessage 'FAQ indexing failed. Check that Ollama is running and both models are available.'
    }

    if ($RunEval) {
        # Eigener Eval-Lauf auf der lokalen Installation: haengt den Run an die
        # lokale runs.db (bzw. erstellt sie) und aktualisiert damit das Dashboard.
        Invoke-WithProgress -Activity 'Quality-Evaluation ausführen' `
            -Executable $Python -Arguments @('-m', 'evaluation.evaluate', '--mode', 'quality') `
            -FailureMessage 'Evaluation failed. Check that Ollama is running and the embedding model is available.'
    }

    Write-Host ''
    Write-Host 'Setup complete. Start the local demo with .\start.ps1.'
    if (-not $OllamaPath) {
        Write-Host 'Ollama is not installed. Install it, then run .\setup.ps1 -PullModels -InitializeFaq.'
    } elseif (-not $PullModels -or -not $InitializeFaq) {
        Write-Host 'After starting Ollama, run .\setup.ps1 -PullModels -InitializeFaq to download models and index the demo FAQ.'
    }
    if (-not $RunEval) {
        Write-Host 'Optional: .\setup.ps1 -RunEval adds a fresh evaluation run to the local runs.db (dashboard data).'
    }
} finally {
    Pop-Location
}
