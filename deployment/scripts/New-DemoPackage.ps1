[CmdletBinding()]
param(
    [string]$Version = 'demo',
    [ValidateSet('windows', 'linux', 'all')]
    [string]$Target = 'windows',
    [switch]$IncludeKpi,
    [switch]$AutoSeedRun,
    [string[]]$IncludeRunId = @()
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$RepositoryParent = Join-Path $RepositoryRoot '\..\'
$DistributionDirectory = Join-Path $RepositoryParent 'dist'

# ============================================
# KPI-DATEI DEFINITION (Fallback des Dashboards, wenn keine Run-DB existiert)
# ============================================
$KpiMetricsSourceDir = Join-Path $RepositoryParent 'eval\output\KPIs'

# ============================================
# SEED-RUN-DB DEFINITION (Dashboard-Startwert)
# ============================================
# Standardmäßig wird eine leere Run-DB mit aktuellem Schema vorbereitet.
# AutoSeedRun übernimmt einen passenden abgeschlossenen Lauf aus der Dev-DB
# oder erstellt einen Kandidaten anhand der Paket-Standardkonfiguration.
# IncludeRunId übernimmt ausschließlich die ausgewählten abgeschlossenen
# Läufe. In allen Fällen wird die Datei als runs.seed.db ausgeliefert, damit
# ein Update die lokale Lauf-Historie nicht überschreibt.
$DevRunsDbSource = Join-Path $RepositoryParent 'eval\output\runs.db'
$GoldenDatasetSource = Join-Path $RepositoryParent 'eval\data\golden_dataset.csv'
$SeedRunDbHelper = Join-Path $RepositoryRoot 'deployment\tools\seed_run_db.py'
$SeedDbBuilder = Join-Path $PSScriptRoot 'Build-SeedDb.ps1'
$Python = Join-Path $RepositoryRoot '.venv\Scripts\python.exe'

if ($AutoSeedRun -and $IncludeRunId.Count -gt 0) {
    throw 'Use -AutoSeedRun or -IncludeRunId, not both.'
}

$Targets = if ($Target -eq 'all') { @('windows', 'linux') } else { @($Target) }

Write-Host "RepositoryRoot: $RepositoryRoot"
Write-Host "RepositoryParent: $RepositoryParent"
Write-Host "Targets: $($Targets -join ', ')"

if (-not (Test-Path $DistributionDirectory)) {
    New-Item -ItemType Directory -Path $DistributionDirectory | Out-Null
}
foreach ($PackageTarget in $Targets) {
    $ExistingArchive = Join-Path $DistributionDirectory "FAQ-Bot-$Version-$PackageTarget.zip"
    if (Test-Path $ExistingArchive) {
        throw "Package already exists: $ExistingArchive. Remove it or choose another -Version."
    }
}

function New-PackageForTarget {
    param([string]$PackageTarget)

    $PackageName = "FAQ-Bot-$Version-$PackageTarget"
    $TemporaryRoot = Join-Path ([System.IO.Path]::GetTempPath()) "$PackageName-$PID"
    $StageDirectory = Join-Path $TemporaryRoot $PackageName
    $ArchivePath = Join-Path $DistributionDirectory "$PackageName.zip"

    if (Test-Path $TemporaryRoot) {
        throw "Temporary staging path already exists: $TemporaryRoot"
    }
    if (Test-Path $ArchivePath) {
        throw "Package already exists: $ArchivePath. Remove it or choose another -Version."
    }

    New-Item -ItemType Directory -Path $StageDirectory -Force | Out-Null

    try {
        $ApplicationDirectory = Join-Path $RepositoryRoot 'app'
        $RuntimeExtensions = @('.py', '.html', '.css', '.js')
        Get-ChildItem -LiteralPath $ApplicationDirectory -Recurse -File |
            Where-Object {
                $RelativePath = $_.FullName.Substring($ApplicationDirectory.Length)
                $_.Extension.ToLowerInvariant() -in $RuntimeExtensions -and
                $RelativePath -notmatch '[\\/](tests|__pycache__)([\\/]|$)'
            } |
            ForEach-Object {
                $RelativePath = $_.FullName.Substring($ApplicationDirectory.Length).TrimStart('\', '/')
                $Destination = Join-Path $StageDirectory (Join-Path 'app' $RelativePath)
                New-Item -ItemType Directory -Path (Split-Path $Destination -Parent) -Force | Out-Null
                Copy-Item -LiteralPath $_.FullName -Destination $Destination
            }

        # ============================================
        # KPI-COPY (Fallback: dashboard-assets/kpis_latest.json)
        # ============================================
        if ($IncludeKpi) {
            $KpiMetricsSource = (Get-ChildItem -Path $KpiMetricsSourceDir -Filter "kpis_*.json" -ErrorAction SilentlyContinue |
                Sort-Object -Property LastWriteTime -Descending |
                Select-Object -First 1)
            if ($KpiMetricsSource) {
                $KpiMetricsDest = Join-Path $StageDirectory 'app\web\dashboard\dashboard-assets\kpis_latest.json'
                $KpiDashboardDir = Split-Path -Path $KpiMetricsDest -Parent
                New-Item -ItemType Directory -Path $KpiDashboardDir -Force | Out-Null
                Copy-Item -LiteralPath $KpiMetricsSource.FullName -Destination $KpiMetricsDest
                Write-Host "KPI-Daten kopiert: $($KpiMetricsSource.FullName) -> $KpiMetricsDest"
            }
            else {
                Write-Warning "Kein kpis_*.json gefunden bei $KpiMetricsSourceDir"
                Write-Warning "Dashboard-Fallback wird ohne KPI-Daten ausgeliefert."
            }
        }

        # ============================================
        # EVAL-CODE, GOLDEN-SET UND SEED-RUN-DB
        # ============================================
        # evaluation/ + tuning_config.yaml: ermoeglicht eigene Eval-/Tuning-Läufe
        # im Paket (optuna/numpy/pandas sind Teil von requirements.txt).
        $EvaluationDirectory = Join-Path $RepositoryRoot 'evaluation'
        $EvalExtensions = @('.py', '.yaml', '.env')
        Get-ChildItem -LiteralPath $EvaluationDirectory -Recurse -File |
            Where-Object {
                $RelativePath = $_.FullName.Substring($EvaluationDirectory.Length)
                $_.Extension.ToLowerInvariant() -in $EvalExtensions -and
                $RelativePath -notmatch '[\\/]__pycache__([\\/]|$)'
            } |
            ForEach-Object {
                $RelativePath = $_.FullName.Substring($EvaluationDirectory.Length).TrimStart('\', '/')
                $Destination = Join-Path $StageDirectory (Join-Path 'evaluation' $RelativePath)
                New-Item -ItemType Directory -Path (Split-Path $Destination -Parent) -Force | Out-Null
                Copy-Item -LiteralPath $_.FullName -Destination $Destination
            }
        Copy-Item -LiteralPath (Join-Path $RepositoryRoot 'tuning_config.yaml') -Destination (Join-Path $StageDirectory 'tuning_config.yaml')

        $GoldenDatasetDest = Join-Path $StageDirectory 'eval\data\golden_dataset.csv'
        if (-not (Test-Path -LiteralPath $GoldenDatasetSource)) {
            throw "Golden dataset is missing: $GoldenDatasetSource (Seed-Eval-Lauf erforderlich, siehe docs/evaluation.md)"
        }
        New-Item -ItemType Directory -Path (Split-Path $GoldenDatasetDest -Parent) -Force | Out-Null
        Copy-Item -LiteralPath $GoldenDatasetSource -Destination $GoldenDatasetDest

        $SeedRunsDbDest = Join-Path $StageDirectory 'eval\output\runs.seed.db'
        New-Item -ItemType Directory -Path (Split-Path $SeedRunsDbDest -Parent) -Force | Out-Null
        Copy-Item -LiteralPath $PreparedSeedDbSource -Destination $SeedRunsDbDest
        Write-Host "Seed-Run-DB kopiert: $PreparedSeedDbSource -> $SeedRunsDbDest"

        $RootFiles = @(
            'requirements.txt',
            'content_config.yaml',
            '.env.example'
        )
        foreach ($RelativePath in $RootFiles) {
            $Source = Join-Path $RepositoryRoot $RelativePath
            if (-not (Test-Path $Source)) {
                throw "Required release input is missing: $RelativePath"
            }
            Copy-Item -LiteralPath $Source -Destination (Join-Path $StageDirectory $RelativePath)
        }

        # Installations-/Update-Statuspruefung (Update statt Neuinstallation):
        # liegt im Paket-Root, die Setup-Skripte rufen sie dort auf.
        $InstallStateSource = Join-Path $RepositoryRoot 'deployment\tools\install_state.py'
        if (-not (Test-Path -LiteralPath $InstallStateSource)) {
            throw "Required release input is missing: deployment\tools\install_state.py"
        }
        Copy-Item -LiteralPath $InstallStateSource -Destination (Join-Path $StageDirectory 'install_state.py')

        $PackageData = Join-Path $StageDirectory 'data'
        New-Item -ItemType Directory -Path $PackageData -Force | Out-Null
        Copy-Item -LiteralPath $PackageFaqSource -Destination (Join-Path $PackageData 'faq.csv')

        # ============================================
        # PLATTFORM-SKRIPTE (windows/ bzw. linux/) + gemeinsame READMEs
        # ============================================
        $DemoDirectory = Join-Path $RepositoryRoot 'deployment\demo'
        $PlatformScripts = if ($PackageTarget -eq 'windows') {
            @(
                @{ Source = 'windows\setup.ps1'; Destination = 'setup.ps1' },
                @{ Source = 'windows\start.ps1'; Destination = 'start.ps1' }
            )
        }
        else {
            @(
                @{ Source = 'linux\setup.sh'; Destination = 'setup.sh' },
                @{ Source = 'linux\start.sh'; Destination = 'start.sh' }
            )
        }
        foreach ($ScriptEntry in $PlatformScripts) {
            $ScriptSource = Join-Path $DemoDirectory $ScriptEntry.Source
            if (-not (Test-Path -LiteralPath $ScriptSource)) {
                throw "Platform script is missing: $ScriptSource"
            }
            Copy-Item -LiteralPath $ScriptSource -Destination (Join-Path $StageDirectory $ScriptEntry.Destination)
        }
        Copy-Item -LiteralPath (Join-Path $DemoDirectory 'README.md') -Destination (Join-Path $StageDirectory 'README.md')
        Copy-Item -LiteralPath (Join-Path $DemoDirectory 'README_DASHBOARD.md') -Destination (Join-Path $StageDirectory 'README_DASHBOARD.md')

        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [System.IO.Compression.ZipFile]::CreateFromDirectory(
            $StageDirectory,
            $ArchivePath,
            [System.IO.Compression.CompressionLevel]::Optimal,
            $false
        )

        Write-Host "Demo package created: $ArchivePath"
    }
    finally {
        Remove-Item -LiteralPath $TemporaryRoot -Recurse -Force
    }
}

$PackageInputRoot = Join-Path ([System.IO.Path]::GetTempPath()) "faqbot-package-input-$PID"
if (Test-Path $PackageInputRoot) {
    throw "Temporary package input path already exists: $PackageInputRoot"
}
New-Item -ItemType Directory -Path $PackageInputRoot | Out-Null

try {
    if (-not (Test-Path -LiteralPath $Python)) {
        throw "Repository-venv-Python nicht gefunden: $Python"
    }

    $EnvironmentFile = Join-Path $RepositoryRoot '.env'
    if (-not (Test-Path $EnvironmentFile)) {
        throw 'A local .env with FAQ_INPUT_FILE is required to build the demo package.'
    }
    $FaqInputLines = @(Get-Content -LiteralPath $EnvironmentFile | Where-Object { $_ -match '^\s*FAQ_INPUT_FILE\s*=' })
    if ($FaqInputLines.Count -ne 1) {
        throw 'Set exactly one FAQ_INPUT_FILE value in .env before building the demo package.'
    }

    $FaqSourceValue = ($FaqInputLines[0] -replace '^\s*FAQ_INPUT_FILE\s*=\s*', '').Trim()
    if (($FaqSourceValue.StartsWith('"') -and $FaqSourceValue.EndsWith('"')) -or
        ($FaqSourceValue.StartsWith("'") -and $FaqSourceValue.EndsWith("'"))) {
        $FaqSourceValue = $FaqSourceValue.Substring(1, $FaqSourceValue.Length - 2)
    }
    $FaqSourcePath = if ([System.IO.Path]::IsPathRooted($FaqSourceValue)) {
        $FaqSourceValue
    } else {
        Join-Path $RepositoryRoot $FaqSourceValue
    }
    if (-not (Test-Path -LiteralPath $FaqSourcePath -PathType Leaf)) {
        throw "FAQ_INPUT_FILE does not exist: $FaqSourcePath"
    }
    if (-not (Test-Path -LiteralPath $GoldenDatasetSource -PathType Leaf)) {
        throw "Golden dataset is missing: $GoldenDatasetSource"
    }

    $csvContent = Get-Content -LiteralPath $FaqSourcePath -Encoding UTF8 -Raw
    $FaqRows = @(ConvertFrom-Csv -InputObject $csvContent -Delimiter ';')
    if ($FaqRows.Count -eq 0) {
        throw "FAQ_INPUT_FILE contains no FAQ rows: $FaqSourcePath"
    }

    $FaqColumns = @($FaqRows[0].PSObject.Properties.Name)
    $RequiredFaqColumns = @('ID', 'Frage', 'Antwort', 'Themen', 'Fragetyp', 'Schlüsselwörter')
    $MissingFaqColumns = @($RequiredFaqColumns | Where-Object { $_ -notin $FaqColumns })
    if ($MissingFaqColumns.Count -gt 0) {
        throw "FAQ_INPUT_FILE is missing required columns: $($MissingFaqColumns -join ', ')"
    }

    $CredentialRows = @($FaqRows | Where-Object { $_.Frage -match '(?i)(w[-\s]?lan|wifi).*passwort' })
    $DemoFaqRows = @($FaqRows | Where-Object { $_.Frage -notmatch '(?i)(w[-\s]?lan|wifi).*passwort' })
    if ($CredentialRows.Count -gt 0) {
        Write-Host "Excluded $($CredentialRows.Count) FAQ row(s) asking for the actual WLAN password."
    }
    if ($DemoFaqRows.Count -eq 0) {
        throw 'No FAQ rows remain after excluding credential-related entries.'
    }

    $PackageFaqSource = Join-Path $PackageInputRoot 'faq.csv'
    $DemoFaqRows |
        Select-Object $RequiredFaqColumns |
        Export-Csv -LiteralPath $PackageFaqSource -Delimiter ';' -NoTypeInformation -Encoding UTF8

    $PreparedSeedDbSource = Join-Path $PackageInputRoot 'runs.seed.db'
    if ($IncludeRunId.Count -gt 0) {
        $CopyArgs = @('copy', '--source-db', $DevRunsDbSource,
            '--output', $PreparedSeedDbSource)
        foreach ($RunId in $IncludeRunId) {
            $CopyArgs += @('--run-id', $RunId)
        }
        & $Python $SeedRunDbHelper @CopyArgs
        if ($LASTEXITCODE -ne 0) {
            throw "Could not include the requested run(s) (exit $LASTEXITCODE)."
        }
    }
    elseif ($AutoSeedRun) {
        $AutoArgs = @('auto', '--source-db', $DevRunsDbSource,
            '--output', $PreparedSeedDbSource,
            '--config-file', (Join-Path $RepositoryRoot '.env.example'),
            '--golden-dataset', $GoldenDatasetSource,
            '--source-faq', $FaqSourcePath,
            '--package-faq', $PackageFaqSource)
        & $Python $SeedRunDbHelper @AutoArgs
        $AutoExitCode = $LASTEXITCODE
        if ($AutoExitCode -eq 3) {
            Write-Host 'Baue Seed-Run ohne Profil mit der Paket-Standardkonfiguration.'
            & $SeedDbBuilder -FaqSource $PackageFaqSource `
                -GoldenDataset $GoldenDatasetSource `
                -ConfigFile (Join-Path $RepositoryRoot '.env.example') `
                -OutPath $PreparedSeedDbSource -NoProfile
            if (-not $?) {
                throw 'Automatischer Seed-Build fehlgeschlagen.'
            }
        }
        elseif ($AutoExitCode -ne 0) {
            throw "Seed-Run-Prüfung fehlgeschlagen (exit $AutoExitCode)."
        }
    }
    else {
        & $Python $SeedRunDbHelper empty --output $PreparedSeedDbSource
        if ($LASTEXITCODE -ne 0) {
            throw "Leere Seed-Run-DB konnte nicht angelegt werden (exit $LASTEXITCODE)."
        }
        Write-Host 'Leere Seed-Run-DB für spätere Evaluationen vorbereitet.'
    }

    foreach ($PackageTarget in $Targets) {
        Write-Host
        Write-Host "=== Baue Paket fuer Ziel: $PackageTarget ==="
        New-PackageForTarget -PackageTarget $PackageTarget
    }
}
finally {
    Remove-Item -LiteralPath $PackageInputRoot -Recurse -Force
}
