# Evaluation und Hyperparameter-Tuning

Die automatische Evaluation dient dazu, Änderungen an Retrieval, Reranking und Answerability-Gate anhand fester Datensätze zu vergleichen. Sie ist von den Integration-Smoke-Tests getrennt.

## Voraussetzungen und Eingaben

- Aus dem Repository-Stamm `code` starten.
- Ollama muss laufen und die in `.env` eingestellten Chat-/Decision-Modelle sowie das Embedding-Modell bereitstellen.
- Der persistente Chroma-Index muss mit der zu evaluierenden FAQ-Version befüllt sein.
- Golden Dataset und synthetischer Lasttest liegen im übergeordneten `eval/data`:
  - `golden_dataset.csv` für fachliche RAG-Evaluation
  - `synthetic_load_workload.csv` für Last-/Latenztests

Die Evaluationsdaten liegen außerhalb des Git-Repositories. Prüfe vor jedem Lauf, ob Datensatz und Chroma-Index zueinander passen. Bewertungsänderungen oder Datenänderungen können Resultate unvergleichbar machen.

## Run-Varianten über Profile (Eval-Harness)

Für A/B-Vergleiche (z. B. `docs/eval-runs.md`) setzt man Umgebungsvariablen pro Variante, ohne `.env` anzufassen. Profile liegen als Env-Overlay in `evaluation/profiles/<name>.env`; das Overlay wird über die Prozess-Umgebung gesetzt und schlägt damit `.env`-Werte:

```powershell
python -m evaluation.evaluate --mode quality --profile R3.0
python -m evaluation.evaluate --mode tuning  --profile R3.0
```

- Jeder Lauf wird mit `EVAL_PROFILE` in der Run-DB getaggt (`runs.notes`); der Vergleichsmodus liest nur die Run-DB:

```powershell
python -m evaluation.evaluate --mode compare --tag R3.0
```

- Optional lässt sich zu einem Profil eine Tuning-Gruppen-Config `evaluation/profiles/<name>.tuning.yaml` ablegen — der Tuning-Modus mit `--profile` nutzt dann diese Gruppen (z. B. nur Intent + Keyword für die Stripped-Baseline R3.0).
- Konventionen: Tuning immer **vor** der Eval und pro Variante frisch getunte Werte in die Profil-Datei (nicht `.env`); verglichen werden nur DB-KPI-Snapshots via `--mode compare`; keine zwei Qualitäts-Variablen pro Lauf ändern (siehe `docs/eval-runs.md`, Abschnitt „Konventionen").

## Qualitäts-Evaluation

```powershell
python -m evaluation.evaluate --mode quality
```

Der Runner startet `evaluation.evaluate_rag`, schreibt detaillierte Ergebnisse und berechnet anschließend KPIs. Ausgabe wird im übergeordneten `eval/output` abgelegt. Alternativ lässt sich die Einzelauswertung direkt starten:

```powershell
python -m evaluation.evaluate_rag --output ..\eval\output\quality-results.csv
```

Die Evaluation betrachtet Retrieval, Reranker, Answerability-Gate und Gesamtergebnis. Erwartete FAQ-IDs werden anhand der Golden-Dataset-Einträge verglichen.

## Lasttests und KPI-Berichte

Der Lasttest kann den lokalen Uvicorn-Prozess starten und wieder beenden. Er ist in `evaluation/request_looper.py` auf die Windows-`.venv`-Struktur ausgelegt:

```powershell
python -m evaluation.evaluate --mode latency
```

Nur vorhandene Berichte neu zusammenfassen:

```powershell
python -m evaluation.evaluate --mode kpis
```

Oder den KPI-Generator direkt aufrufen:

```powershell
python -m evaluation.calculate_kpis `
    --dir ..\eval\output `
    --output ..\eval\output\kpis-manual.json
```

Die KPI-Auswahl verwendet jeweils die **neueste** (mtime- sortierte) passende Ergebnisdatei im Eingabeordner. Vermische daher keine Läufe unterschiedlicher Konfiguration, wenn du Metriken vergleichen möchtest.

## Gesamtablauf

```powershell
python -m evaluation.evaluate --mode full
```

Der Modus führt Quality, Latency/Resources und KPI-Berechnung nacheinander aus. Er benötigt Ollama, einen passenden Index und funktionierende Windows-Prozessstarts. Bei Fehlersuche die Modi einzeln laufen lassen.

## Parameter-Tuning (Optuna)

```powershell
python -m evaluation.parameter_tuning
```

Der Sweep braucht einen erreichbaren Ollama-Dienst und einen passenden Chroma-Index und läuft über `evaluation/parameter_tuning/` (Optuna, TPE mit multivariatem Sampler):

```powershell
python -m evaluation.parameter_tuning --trials 5000
```

Ablauf in vier Phasen:

1. **Case-Cache** (`evaluation/eval_lib.py`): Retrieval-, Embedding- und Decision-Rohscores werden einmal vorab berechnet und in `eval/output/cache/golden_case_cache.json` geteilt — Evaluation und Tuning nutzen denselben Cache. Harte Signale (Embedding-Modell, Chroma-Collection, Prompt-/Facetten-Deklaration, Floor/Margin, DM-Fallback, Query-Instruktion, content_config-Digest, Golden-Rows, Schema) erzwingen einen Neubau; reine Gewichtsänderungen werden aus den gecachten Rohscores nachgerechnet.
2. **Suche** (`search.py`): TPE variiert die Gewichte der in `tuning_config.yaml` aktivierten Gruppen (Intent, Keyword, Decision-Model, Zentroiden); deaktivierte Gruppen bleiben auf den Snapshot-Werten (`.env`-Stand) gepinnt. Der aktuelle `.env`-Stand wird als Inkumbent fest eingespeist, zusätzlich die besten früheren Resultate aus der Run-DB.
3. **Landschaft** (`landscape.py`): Für jeden Parametersatz wird die volle (min_score, min_gap)-Konfusionslandschaft analytisch ausgewertet, inkl. Monte-Carlo-Jitter-Simulation des Decision-Models.
4. **Finalize** (`finalize.py`): Empfehlung nach robuster Plateau-Auswahl. Wichtig für die Interpretation: `best_f05` ist das **nominale Optimum** des besten Trials; die empfohlenen Thresholds (`f05_at_recommendation` in `eval/output/Tuning/recommended_settings.json`) liegen bewusst auf einer jitter-robusten Plateau-Stelle und können nominal niedriger ausfallen. Eine Quality-Eval mit den empfohlenen Werten muss daher `f05_at_recommendation` reproduzieren — nicht `best_f05`.

Die Zahl der Trials, nicht der Parametersatz-Kombinationen, bestimmt die Laufzeit. Bei Grenznahe-Ergebnissen meldet der Finalize `boundary_warnings` (Suchbereich zu eng). Details zur Run-DB: [Eval-Run-DB-Design](eval-run-db-design.md); geplante Läufe und Konventionen: [Eval-Runs](eval-runs.md).

## Interpretation und Reproduzierbarkeit

- **Retrieval** prüft, ob der erwartete FAQ-Eintrag in den Kandidaten vorkommt.
- **Reranker** prüft dessen Position nach Feature-Bewertung.
- **Gate** prüft, ob Score und Abstand eine Antwort zulassen.
- **Overall** bewertet die End-to-End-Entscheidung.
- `rag_relevance` prüft nur den grundlegenden Pipeline-Ausgang. Es ist kein Schwellen- oder Qualitätsbenchmark.
- Vergleiche Ergebnisse nur mit gleicher FAQ-Version, gleichem Golden Dataset, gleicher Ollama-Modellversion und dokumentierter Konfiguration.
- Berichte unter `..\eval\output` sind lokale Artefakte und kein automatischer Qualitätsnachweis für eine andere Umgebung.

Für das Dashboard siehe [Dashboard-Anleitung](../deployment/demo/README_DASHBOARD.md).
