# Evaluation und Hyperparameter-Tuning

Die automatische Evaluation dient dazu, Änderungen an Retrieval, Reranking und Answerability-Gate anhand fester Datensätze zu vergleichen. Sie ist von den Integration-Smoke-Tests getrennt.

**Scope-Notiz — was evaluiert wird (und was nicht):** Die Qualitäts-Evaluation
misst ausschließlich die RAG-Schicht (Chroma-Retrieval, Reranker,
Answerability-Gate) über `RagService.quick_retrieve` — ohne LLM, ohne
Konversationshistorie. Diese Schicht ist für alle Endpunkte identisch
(`/chat/quick` liefert den FAQ-Text direkt, `/chat` gibt denselben Kontext an
das generative Modell), daher gelten die Qualitäts-KPIs für beide Pfade.
**Nicht** evaluiert wird bislang die Generierung selbst: ob das LLM (z. B.
gemma) dem Retrieval-Kontext treu bleibt (Faithfulness), halluziniert oder
die FAQ-Antwort verwässert. Auch der generative Pfad selbst (Reranker +
Kontext-Gate) ist **nicht getunt und nicht evaluiert**: dessen Thresholds
(`RAG_CHAT_MIN_SCORE`/`RAG_CHAT_MIN_GAP`) tragen bis auf weiteres nur
konservative Platzhalter-Defaults und die Bewertung der bereitgestellten
Daten und der LLM-Antworten (Kontext-Hit-Rate, Antwortkorrektheit,
No-Answer-Ehrlichkeit) ist offen. Beides muss gebaut und durchgeführt
werden, bevor der generative Pfad in den Produktivbetrieb aufgenommen
wird (eigener Eval-Arm, z. B. LLM-as-judge über die generierten
Antworten). Latenz wird je Endpunkt im Loadtest getrennt
gemessen (siehe Latenz-Signatur/KPI-Assoziation unten).

## Voraussetzungen und Eingaben

- Aus dem Repository-Stamm `code` starten.
- Ollama muss laufen und die in `.env` eingestellten Chat-/Decision-Modelle sowie das Embedding-Modell bereitstellen.
- Der persistente Chroma-Index muss mit der zu evaluierenden FAQ-Version befüllt sein.
- Golden Dataset und synthetischer Lasttest liegen im übergeordneten `eval/data`:
  - `golden_dataset.csv` für fachliche RAG-Evaluation (Default; per
    `GOLDEN_DATASET_FILE` überschreibbar — Dateiname relativ zu `eval/data`
    oder absoluter Pfad, z. B. `golden_dataset_v2.csv` im R9-Profil)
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

- Freitext-Beschreibung „was war dieser Lauf?": `--note "…"` (landet in `runs.description`, Schema 3) — die Compare-Sicht zeigt sie gekürzt an.

- Optional lässt sich zu einem Profil eine Tuning-Gruppen-Config `evaluation/profiles/<name>.tuning.yaml` ablegen — der Tuning-Modus mit `--profile` nutzt dann diese Gruppen (z. B. nur Intent + Keyword für die Stripped-Baseline R3.0).
- Konventionen: Tuning immer **vor** der Eval und pro Variante frisch getunte Werte in die Profil-Datei (nicht `.env`); verglichen werden nur DB-KPI-Snapshots via `--mode compare`; keine zwei Qualitäts-Variablen pro Lauf ändern (siehe `docs/eval-runs.md`, Abschnitt „Konventionen").

## Run-DB (`eval/output/runs.db`)

Alle Evaluations-, Tuning-, Loadtest- und Health-Check-Läufe schreiben ihre Metadaten und Detaildaten in die Evaluations-Run-DB `eval/output/runs.db` (SQLite, außerhalb des Git-Repositories, neben den übrigen Output-Artefakten; Pfad-Logik in `evaluation/run_db.py`). Sie ist die primäre Vergleichsbasis:

- **`runs`** — ein Eintrag je Lauf: Art, Zeitraum, App-Version, Git-Stand, Seeds, `inputs_hash`/`config_hash`/Collection-Fingerprint, `notes` (u. a. der Profil-Tag aus `EVAL_PROFILE`) und `description` (Freitext, `--note`; Schema 3). Darauf aufgespielt: `quality_runs`, `tuning_runs` (inkl. `best_f05`, `best_trial_params`, `recommended_settings`, Kalibrierungsstatus), `case_results` (Detaildaten je Golden-Case), `loadtest_requests`, `kpi_reports` und `health_checks`.
- **`cache_builds`** — Archiv der Eval-Cache-Bauten: die Hard-Signaturen jedes Baus und die rohen Cache-Payloads, aus denen `eval_lib.load_cache` ältere Caches wiederherstellen kann, solange die Hard-Signale (Prompt-Wortlaut etc.) unverändert bleiben.
- **Optuna-Storage** — die Tuning-Studies leben in derselben DB (`storage = runs.db`, `study_name` = `inputs_hash` **plus Gruppen-Signatur** bei abweichender Tuning-Config, z. B. `…_I1_K1_D0_C0` für die Stripped-Baseline — Stripped- und Full-Config-Trials teilen sich keine Study, sonst würde der Finalize den Full-Config-Optimum-Trial in Stripped-Umrechnung empfehlen); der Tuner liest via `best_incumbent` die besten früheren Resultate als Enqueue-Anker — **gefiltert auf identische Tuning-Gruppen-Aktivierung** (`tuning_groups`, seit Schema 2): `best_f05` verschiedener Feature-Konstellationen ist nicht vergleichbar, ihre Param also keine gegenseitigen Anker. Läufe vor Schema 2 (ohne `tuning_groups`) liefern keine Anker mehr.

Vergleiche greifen bevorzugt auf die DB zu (`--mode compare --tag <Profil>`, Quality↔KPI-Verknüpfung über ±2-min-Zeitfenster), statt CSV/JSON-Globs zu lesen. Schema-Version: feste Bumps bei Strukturänderungen mit Migrationsnotiz. Design, Schema und Bump-Konvention: [Eval-Run-DB-Design](eval-run-db-design.md).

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

Direkt aufrufen lässt sich der Runner mit Endpunkt-/Last-Auswahl (Default: `quick`, 4 Threads, 10 Wiederholungen):

```powershell
python -m evaluation.request_looper --endpoint quick --threads 1-4 --repeats 10
```

`--endpoint` ist mehrfach angebbar (`chat`, `quick`, `stream`); generative Arme haben eigene Latenzprofile und werden nie dem Quick-Produktivpfad zugeordnet.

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

Die KPI-Auswahl verwendet für die Ergebnis-CSVs weiterhin die neueste (mtime-sortierte) passende Datei. Loadtest- und Health-Check-Zuordnung laufen dagegen **assoziativ** (siehe unten) — vermische dennoch keine Läufe unterschiedlicher Konfiguration in einem Ordner.

## KPI-Assoziation: Latenz-Signatur und KB-Fingerprint

Ein KPI-Report darf Metriken nur dann einem Quality-Run unterschieben, wenn sie nachweislich dazugehören. Zwei Assoziationen stellen das sicher:

**Latenz (Loadtest ↔ Quality-Run).** Jeder Loadtest-Run schreibt bei Start eine *Latenz-Signatur* in die Run-DB (`runs.notes` als JSON: Endpunkt + Signatur + Thread-Stufen). Die Signatur ist ein Hash über die *latenzrelevanten* Konfiguration: aktive Features (Intent/Keyword/DM/Zentroid/Instruktion — jeweils ≠ 0 oder nicht), das aktive DM-Prompt-Set, Embedding-Modell, Collection, `RAG_TOP_K`, `NUMBER_OF_TURNS`, `OLLAMA_MODEL`. Bewusst **nicht** enthalten: Gewichts-Magnituden, Bonus/Penalty-Werte, Gate-Thresholds, Query-Instruktion — sie ändern die Aufrufstruktur nicht. `calculate_kpis` wählt den Quick-Loadtest mit passender Signatur statt der neuesten Datei:

- `matched` — Signatur stimmt; Latenz-KPIs fließen ein.
- `unverifiziert` — Legacy-Loadtest ohne Signatur in der Run-DB; Daten werden genutzt, aber mit Warnung gekennzeichnet.
- `fehlt` — kein passender Loadtest; Latenz-KPIs entfallen, der Composite-Score wird auf die verbleibenden 70 Punkte (Qualität + Confidence) reskaliert. Ein Loadtest ist nur nötig, wenn sich latenzrelevante Konfiguration ändert.

**KB-Stand (Health-Check ↔ Quality-Run).** Health-Checks laufen legitim auch gegen Kandidaten-KBs (Health-Gate vor dem Import — ein Update wird erst nach bestandenem Check ingestet, was mehrere Checks brauchen kann). Die mtime der neuesten Check-Datei sagt daher nichts darüber, *welche* Collection geprüft wurde. Entscheidend ist der Inhalts-Fingerprint (`ID:content-hash` der Entry-IDs; im Health-Check-JSON als `chroma_collection` + `collection_fingerprint`, in der Run-DB pro Check). Quality-Runs pinnen ihren KB-Stand (`runs.collection_fingerprint`); `calculate_kpis` wählt den Check mit passendem Fingerprint:

- `matched` — Fingerprint stimmt. Warnung, wenn der Check `FAIL`/`WARNING` ist oder `source_matches_last_import=false` (KB älter als die CSV-Quelle).
- `unverifiziert` — Legacy-Check ohne Fingerprint in der Run-DB; Daten werden genutzt, aber mit Warnung.
- `fehlt` — nur Checks fremder Stände vorhanden (z. B. nicht ingesteter Kandidat); KB-KPIs entfallen, statt einer fremden KB zugeordnet zu werden.

Beide Assoziationen stehen im KPI-Report als `latency_association` bzw. `kb_association` (mit erwarteter/tatsächlicher Signatur/Fingerprint und Grund) und werden im Dashboard als Statuszeile gezeigt.

## Health-Check (Version 2)

Der Health-Check (`app/tools/faq_health_check/`, Modelle in `app/models/faq_health.py`) arbeitet seit v2 im **Cosine-Raum** (passend zum Produktiv-Index, `hnsw:space: cosine`): Duplikat-Schwelle 0.125 Cosine-Distanz, die Margin-Schwelle kommt aus `HEALTH_CHECK_MIN_MARGIN` (eigenen Schwellwert, bewusst entkoppelt vom getunten Produktiv-Gate `RAG_MIN_SCORE_GAP` — der Health-Check behält seine Analyse-Schwelle auch über Gate-Neukalibrierungen hinweg). Duplikat-, Cluster- und Embedding-Prüfung nutzen die in der Temp-Collection gespeicherten Vektoren (`TempChromaStore.get_embeddings()`) statt Neu-Embeddings. Neben den vier FAIL-fähigen Prüfungen (Self-Retrieval, Duplikate, Margins, Embedding-Gesundheit) gibt es drei reine WARN-Prüfungen, die den Status nur auf WARNING heben: **Frage-Cluster** (≥ 3 gegenseitig ähnliche Fragen, Merge-Kandidaten; Cosine ≥ 0.75, same-Fragetyp vermerkt), **Fragetyp-Mix** (Regex-Split-Kandidaten: eine Frage, mehrere Fragetypen) und **Keyword-Hygiene** (leere Felder, Tippfehler-/Fremdsprach-Verdacht mit fuzzy ≥ 0.8, Token < 4 Zeichen ausgenommen).

Reports cachen auf Report-Ebene: `HealthCheckReportStore.compute_config_fingerprint()` hasht die ~20 check-relevanten Settings; passt `source_fingerprint` + `config_fingerprint` zu einem Report unter `eval/output/Qualitätsevaluation/`, wird dieser mit `cache_hit=true` zurückgegeben, statt neu zu rechnen. Bewusst **nicht** umgesetzt (Entscheidung aus der KB-Revision): Embeddings unveränderter Einträge aus der Produktiv-DB übernehmen (Modell-Mischungsrisiko bei Modellwechsel, geringer Zusatznutzen, da der Duplicate-Check bereits gespeicherte Vektoren liest) und keine LLM-/Paraphrasen-Probes — der Check bleibt analytisch und kostenlos. Er ist auch **kein automatisches Gate** vor dem Update: „erst Health-Check, dann Update" ist eine Arbeitsregel (siehe `docs/faq-pflege-anleitung.md`, Abschnitt 3), nicht integrierte Logik.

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

1. **Case-Cache** (`evaluation/eval_lib.py`): Retrieval-, Embedding- und Decision-Rohscores werden einmal vorab berechnet und in `eval/output/cache/golden_case_cache.json` geteilt — Evaluation und Tuning nutzen denselben Cache. Harte Signale (Embedding-Modell, Chroma-Collection, DM-Modell, Prompt-/Facetten-Deklaration, Aspekt-Instruktionen, Floor/Margin, DM-Fallback, Query-Instruktion, content_config-Digest, Golden-Rows, Schema) erzwingen einen Neubau; reine Gewichtsänderungen werden aus den gecachten Rohscores nachgerechnet. Der Build ist bewusst gewichtsunabhängig: die DM-Rohmatrix wird auch bei DM-Gewicht 0 mitgeprimt, Zentroid-Match-States entstehen über Referenz-Features (bonus/penalty = 1.0), Instruktions-Roh-Cosines ebenso (ungeachtet der Schwellwert-Bänder) — auch Profil-Arme mit 0-Gewichten nutzen denselben Cache.
2. **Suche** (`search.py`): TPE variiert die Gewichte der in `tuning_config.yaml` aktivierten Gruppen (Intent, Keyword, Decision-Model, Zentroiden, Instruktions-Aspekte); deaktivierte Gruppen bleiben auf den Snapshot-Werten (`.env`-Stand) gepinnt. Der aktuelle `.env`-Stand wird als Inkumbent fest eingespeist, zusätzlich die besten früheren Resultate aus der Run-DB.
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
