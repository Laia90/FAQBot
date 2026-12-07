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

    & $Python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) {
        throw 'Installing Python dependencies failed.'
    }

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

        & $Winget.Source install --id Ollama.Ollama --exact --accept-package-agreements --accept-source-agreements
        if ($LASTEXITCODE -ne 0) {
            throw 'Ollama installation failed or was cancelled.'
        }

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
        & $OllamaPath pull qwen3-embedding:latest
        if ($LASTEXITCODE -ne 0) {
            throw 'Downloading the qwen3-embedding model failed. Make sure Ollama is running, then retry.'
        }
        # Decision-Model: im Demo-Standard aus (DECISION_MODEL_WEIGHTS=[0,0,0,0]).
        # Wer die DM-Features aktiviert, zieht zusaetzlich:
        #   ollama pull laya:322m-multilingual-bf16
    }

    if ($RunEval -and -not ($InitializeFaq -or (Test-Path '.\data\chroma'))) {
        throw '-RunEval needs an indexed FAQ first: run setup.ps1 -InitializeFaq (with Ollama running).'
    }

    if ($InitializeFaq) {
        $ImportCommand = 'import asyncio; from app.dependencies.db_update import update_service; asyncio.run(update_service.update_database())'
        & $Python -c $ImportCommand
        if ($LASTEXITCODE -ne 0) {
            throw 'FAQ indexing failed. Check that Ollama is running and both models are available.'
        }
    }

    if ($RunEval) {
        # Eigener Eval-Lauf auf der lokalen Installation: haengt den Run an die
        # lokale runs.db (bzw. erstellt sie) und aktualisiert damit das Dashboard.
        Push-Location $ProjectRoot
        try {
            & $Python -m evaluation.evaluate --mode quality
            if ($LASTEXITCODE -ne 0) {
                throw 'Evaluation failed. Check that Ollama is running and the embedding model is available.'
            }
        } finally {
            Pop-Location
        }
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
