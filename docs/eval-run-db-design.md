# Design: Evaluations-Run-DB (`runs.db`)

Stand: 2026-11-26 (Überarbeitung nach Rückmeldung). **Umsetzung abgeschlossen
(26.11., Commit `f39b320` + Backfill `82dfaca`):** `evaluation/run_db.py`
(Runs, Detaildaten, Cache-Archiv, Incumbents, KPI-/Health-Snapshots; alles
fehlertolerant), Schema-Bump mit `inputs_hash` + DB-Restore in
`eval_lib.load_cache`, Tuner-Hook, App-Version-Bump-Konvention
(`app/config/settings.py`, 0.2.0), Tests in `tests/Unit/test_run_db.py`.
Dieses Dokument bleibt als Design-Referenz erhalten. Entstanden
aus den Tuning-Erfahrungen vom 26.11.
(TPE-Optimum 0.8969 lag unter dem Inkumbenten 0.9255; nur der feste
Inkumbent-Enqueue rettete die Aussagekraft des Laufs — siehe
`evaluation/parameter_tuning/search.py`).

## 1. Ziel

Eine gemeinsame Datenbank für **alle** Evaluations-, Tuning- und
Health-Check-Läufe, die drei Dinge kann:

1. **Läufe vergleichen** — „Welche Konfiguration erreichte welches F0.5 /
   welchen P95?" über Wochen hinweg, verknüpfbar über Fingerprints
   (Quality ↔ Latenz) **und über App-Versionen**.
2. **Ergebnisse primär speichern** — die Detaildaten, die heute in
   CSV/JSON-Dateien landen (Case-Ergebnisse, Loadtest-Messungen, KPI- und
   Health-Check-Reports), wandern in die DB; Dateien bleiben als
   Export-/Interoperabilitäts-Ebene erhalten. Ein späteres Evaluation-
   Dashboard liest die DB und kann Vergleiche direkt darauf aufbauen —
   dafür braucht es keine Datei-Globs mehr.
3. **Nichtdeterminismus dokumentieren** — mehrere Läufe mit identischen
   Rohdaten (Cache-Rebuilds mit DM-Jitter) werden paarweise abgelegt;
   die Streuung ihrer Ergebnisse ist abfragbar statt anekdotisch.

## 2. Festlegungen (aus den Rückmeldungen vom 26.11.)

| Frage | Entscheidung |
|---|---|
| Umfang Runde 1 | Erst Design (dieses Dokument), keine Implementation |
| Versionierung | **Nicht** über den Git-Commit — der ändert sich auch bei Dok-Commits. Stattdessen die bestehende, bislang ungenutzte `app_version` (settings) als Pflichtfeld mit Bump-Konvention (siehe §3) |
| Detaildaten | **In die DB** statt „nur indexieren" (siehe §1/§5) — Dateien bleiben optionaler Export |
| Incumbent-Quelle | Bei Erstellung der DB wird der bisherige Inkumbent (.env-Stand) eingepflegt; danach gilt: bester DB-Lauf = Incumbent |
| `inputs_hash` | Sauberer Schema-Bump auf `CACHE_SCHEMA = 3`: Cache-Dateien tragen den `inputs_hash` als Feld. Migrationskosten: einmal `--refresh-cache` |
| Health-Checks | Werden mit gespeichert, **inkl. Collection-Name und Collection-Stand** (siehe §6) |
| Case-Cache | Bleibt Datei im Hot-Path, aber jeder Build wird in der DB **als Werte archiviert** + DB-Restore statt Rebuild, wenn möglich (siehe §9) |

## 3. Versionsverständnis: `app_version` statt Git-Commit

**Problem:** Der Git-Commit ist kein Verhaltensmaßstab — ein reiner
Dok-Commit ändert ihn,dirty Working Trees verschleiern ihn, und zwei
Läufe mit identischem Verhalten können verschiedene Commits tragen.

**Lösung:** `app/config/settings.py` führt bereits das Feld
`app_version: str = "0.1.0"` — es ist bislang ungenutzt. Es wird zur
verbindlichen Version:

- **Bump-Konvention** (dokumentiert als Kommentar in `app/config/settings.py`
  und in der `.env`; der `.env`-Wert überschreibt den Code-Default):
  - MAJOR: gebrochenes Daten-/Vertragsverhalten (Migration nötig)
  - MINOR: qualitätsrelevantes Verhalten geändert (Reranker, Features,
    Gate, Prompts, Embedding-Handling) — **vor** dem nächsten
    Tuning-/Eval-Lauf erhöhen
  - PATCH: Fixes ohne Verhaltensänderung, Doku, Refactoring
- **Join-Semantik:** Latenz- und Qualitätsläufe derselben `app_version`
  + `config_hash` gehören zusammen. Ein Versionssprung trennt Vergleichs-
  reihen.
- **Sicherheitsnetz:** zusätzlich informativ eine Spalte `code_digest`
  (sha256 über die relevanten `app/**/*.py`-Quellen). Ändert sich der
  Digest, ohne dass `app_version` gestiegen ist, kann Dashboard/Script
  warnen („Version vergessen zu erhöhen?"). Der Digest ist **kein**
  Join-Schlüssel — auch ein reiner Kommentar in einer `.py`-Datei verändert ihn,
  ohne das Verhalten zu ändern.
- `git_commit`/`git_dirty` bleiben als informative Spalten (Forensik),
  nicht als Verknüpfung.

## 4. Fingerprints — die Verknüpfungslogik

| Fingerprint | Hash über | Wozu |
|---|---|---|
| `app_version` (kein Hash, Feld) | — | Verhaltensversion (§3) |
| `golden_hash` | sha256 der Golden-CSV (bytegenau) | Welcher Datensatz |
| `inputs_hash` | sha256 über die **Rohdaten der Case-Matrizen** (`base`, `intent_*`, `keyword` je Normalisierung, `dm`, Centroid-States) aus dem Cache | Welche tatsächlichen Zahlenwerte liegen dem Lauf zugrunde |
| `config_hash` | sha256 über effektive Gewichte + Gate-Thresholds + Feature-Settings + `CHROMA_COLLECTION` + `CENTROID_DM_FALLBACK` | Welche Konfiguration wurde bemessen |

Semantik von `inputs_hash`:

- Identische Hard-Signals bei erneutem Cache-Build ⇒ **anderer**
  `inputs_hash`, falls der DM-Jitter die Werte verschiebt. Genau das ist
  gewollt: Läufe auf „wortgleichen" Rohdaten sind deterministisch, Läufe
  in derselben *Familie* quantifizieren den Jitter.
- „Bisher beste Konfiguration für **diese** Inputs" keyt auf
  `inputs_hash`; „war diese Konfiguration auch auf anderen
  Cache-Builds gut?" keyt auf die Familie (gleicher `golden_hash`
  + `app_version` + `config_hash`).

## 5. Schema — die DB als primärer Speicher

```sql
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);

-- Eine Zeile pro Tool-Lauf (niemals updaten — immer inserten).
CREATE TABLE IF NOT EXISTS runs (
    run_id        TEXT PRIMARY KEY,          -- uuid4
    kind          TEXT NOT NULL,             -- tuning | quality | loadtest | kpi | health_check
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    status        TEXT NOT NULL DEFAULT 'running',  -- running | done | failed
    app_version   TEXT NOT NULL,             -- §3, Pflichtfeld
    code_digest   TEXT,                      -- §3, informativ
    git_commit    TEXT,                      -- informativ
    git_dirty     INTEGER,                   -- informativ
    golden_hash   TEXT,
    inputs_hash   TEXT,                      -- CACHE_SCHEMA 3
    config_hash   TEXT,
    collection_name TEXT,                    -- CHROMA_COLLECTION zum Laufzeitpunkt
    seed          INTEGER,
    notes         TEXT
);

-- Detaildaten des Quality-Runs: alle Zeile des heutigen results-CSV.
-- Volume: ~138 Zeilen/Eval-Lauf — vernachlässigbar, ein Jahr Betrieb = wenige MB.
CREATE TABLE IF NOT EXISTS case_results (
    run_id        TEXT NOT NULL REFERENCES runs(run_id),
    case_index    INTEGER NOT NULL,
    question      TEXT, category TEXT,
    expected      TEXT, predicted TEXT,      -- bare FAQ-IDs
    score REAL, second_score REAL, margin REAL,
    chroma_top_score REAL, chroma_entry_id TEXT, chroma_margin REAL,
    chroma_top_3 INTEGER, chroma_top_5 INTEGER, chroma_top_10 INTEGER,
    reranker_top_score REAL, reranker_entry_id TEXT, reranker_margin REAL,
    gate_chroma_confidence REAL, gate_chroma_accepted INTEGER,
    gate_chroma_reason TEXT,
    gate_reranker_confidence REAL, gate_reranker_accepted INTEGER,
    gate_reranker_reason TEXT,
    retrieval_verdict TEXT, reranker_verdict TEXT,
    gate_chroma_verdict TEXT, gate_reranker_verdict TEXT,
    overall_verdict TEXT
);
CREATE INDEX idx_case_results_run ON case_results(run_id);

-- Detaildaten des Loadtests: Zeile aller Request-Messungen (~220/lauf).
CREATE TABLE IF NOT EXISTS loadtest_requests (
    run_id      TEXT NOT NULL REFERENCES runs(run_id),
    seq         INTEGER NOT NULL,
    started_at  TEXT,
    duration_ms REAL,
    status      TEXT,                         -- ok | error …
    case_id     TEXT,                         -- Schema 4: Workload-Case
    endpoint    TEXT,                         -- Schema 4: gemessener Endpunkt
    error_type  TEXT                          -- Schema 4: Fehlerart (Timeout/HTTP …)
);
CREATE INDEX idx_loadtest_run ON loadtest_requests(run_id);

-- Abgeleiteter KPI-Report (das heutige kpis.json als JSON-Snapshot).
CREATE TABLE IF NOT EXISTS kpi_reports (
    run_id   TEXT PRIMARY KEY REFERENCES runs(run_id),
    report   TEXT NOT NULL                   -- JSON, exakt das heutige Format
);

-- Verfeinerung für Tuning-Läufe (0..1 pro runs-Zeile)
CREATE TABLE IF NOT EXISTS tuning_runs (
    run_id              TEXT PRIMARY KEY REFERENCES runs(run_id),
    study_name          TEXT,
    n_trials            INTEGER,
    best_trial          INTEGER,
    best_f05            REAL,
    incumbent_source    TEXT,                -- env | db | cache_snapshot
    recommended_settings TEXT,               -- JSON
    boundary_warnings   TEXT,                -- JSON-Liste
    calibration_passed  INTEGER
);

-- Aggregate je Quality-Run (komfortabel statt über case_results aggregieren);
-- Redundanz bewusst: schnelle Vergleichs-Queries ohne GROUP-BY.
CREATE TABLE IF NOT EXISTS quality_runs (
    run_id   TEXT PRIMARY KEY REFERENCES runs(run_id),
    tp INTEGER, fp INTEGER, fn INTEGER, wrong INTEGER, tn INTEGER,
    f05 REAL, precision REAL,
    p95_ms REAL,                            -- falls Loadtest-Kontext bekannt
    weights_used TEXT                       -- JSON: effektive Gewichte
);
```

Health-Checks (siehe §6):

```sql
CREATE TABLE IF NOT EXISTS health_checks (
    run_id        TEXT PRIMARY KEY REFERENCES runs(run_id),
    collection_name TEXT NOT NULL,
    collection_fingerprint TEXT,            -- §6: Inhalt der Collection
    collection_changed_at  TEXT,            -- §6: Zeitnäherung (mtime)
    n_docs        INTEGER,
    status        TEXT,
    duplicate_pairs INTEGER,
    affected_entries INTEGER,
    low_margin_entries INTEGER,
    avg_margin    REAL,
    report        TEXT                       -- JSON, exakt das heutige Format
);
```

Relation zu den Dateien: `save_kpis`/CSV-Schreiber bleiben bestehen
(PowerShell-Spreadsheet-Workflows), werden aber zu **Export nebenbei**;
Quelle der Wahrheit ist die DB. `calculate_kpis` kann in einer späteren
Runde direkt aus `case_results`/`loadtest_requests` aggregieren statt
CSV-Globs zu lesen — die Query-Ergebnisse sind dann logisch identisch
mit der heutigen CSV-Auswertung.

## 6. Health-Checks mit Collection-Stand

**Frage:** Kann man das Datum der letzten Änderung einer Chroma-Collection
abrufen? — **Nativ: nein.** ChromaDB stellt kein Änderungsdatum bereit. Zwei
Praktiken, beides implementierbar und beide werden gespeichert:

1. **`collection_fingerprint` (exakt):** `get(include=["metadatas"])` über
   die Collection (bei ~50 FAQ-Docs trivial billig), dann sha256 über die
   sortierten `(id, version_key)`-Paare. Versionsschlüssel ändern sich bei
   jedem Content-Update (FAQ-Schlüssel = `ID:Hash`) ⇒ der Fingerprint
   unterscheidet jeden inhaltlichen Stand, egal wann Chroma schrieb.
2. **`collection_changed_at` (Zeitnäherung):** mtime der Chroma-Datenbank
   (`<DB_PATH>/chroma.sqlite3`, `DB_PATH` aus settings — derzeit
   `../data/chroma`). Eine Zeitangabe, keine Präzisionsgarantie (jeder
   Schreibzugriff aktualisiert sie; gut genug für „Stand etwa vom …").
3. Zusätzlich `n_docs` als dritte, sofort lesbare Größe — ein Rückgang ist
   fast immer ein Import-Vorfall.

Damit kann ein Health-Check-Verlauf beantworten: „Gab es seit dem letzten
Health-Check eine Wissensbank-Änderung?" (Fingerprint-Vergleich) und
„wann war das ungefähr?" (mtime).

## 7. Incumbent-Fluss

1. **DB-Erstellung (Seed-Migration):** beim ersten Lauf wird der aktuelle
   Inkumbent (Snapshot-Gewichte des Caches = `.env`-Stand des Cache-Builds
   + Gate-Thresholds aus `.env`, getaggt mit `incumbent_source='env'` und
   der dann aktuellen `app_version`) eingepflegt.
2. **Danach:** Incumbent = beste `tuning_runs`/`quality_runs`-Zeile für
   den aktuellen `inputs_hash` (Fallback: beste Zeile der Familie). Die
   Suche speist ihn als Fixed-Params-Trial ein (`enqueue_trial`).
3. **Versions-Wächter:** Läufe mit geändertem `code_digest` bei unver-
   änderter `app_version` erzeugen eine Warnung (§3).
4. Der **e2e-Validierungspfad** bleibt der Ausschlaggeber: ein Tuning-Best
   wird erst durch einen `quality_runs`-Eintrag (evaluate_rag) „bestätigt";
   die Compare-Queries zeigen beide Werte nebeneinander.

## 8. Cache-Bump auf SCHEMA 3

`evaluation/eval_lib.py`:

- `CACHE_SCHEMA = 3`; `build_cache`/`save_cache` schreiben zusätzlich
  `meta.inputs_hash` (Hash über die serialisierten Rohmatrizen).
- `load_cache` akzeptiert Schema 2 **nicht mehr**: alte Datei ⇒ Hinweis
  „schema bump; einmal --refresh-cache" ⇒ Rebuild (kein On-the-fly-Hash,
  um Doppel-Logik zu vermeiden).
- Kosten: genau ein Cache-Neubau (Embedding + DM-Calls), danach normaler
  Betrieb.

## 9. Case-Cache: Datei bleibt heiß, DB archiviert die Versionen

Bisheriger Stand: der Case-Cache blieb bewusst eine JSON-Datei
(`eval/output/cache/golden_case_cache.json`), getrennt von der runs.db.
Mit dem Anspruch „Werte statt Dateien" wird das präzisiert, denn die
bisherige Architektur hat eine Lücke: **nach jedem `--refresh-cache` sind
die alten Rohmatrizen verloren** — alte `inputs_hash`-Einträge in `runs`
verweisen dann auf nicht mehr reproduzierbare Inputs, und die
„identischer-Input"-Vergleiche (§4) lassen sich rückwirkend nicht mehr
fortsetzen.

- **Hot-Path bleibt Datei:** Tuning und evaluate_rag lesen weiterhin die
  Arbeitskopie — kein Umbau der Tools, kein Overhead pro Zugriff.
- **Neu — Tabelle `cache_builds`** in der runs.db:

  ```sql
  CREATE TABLE IF NOT EXISTS cache_builds (
      inputs_hash    TEXT PRIMARY KEY,
      built_at       TEXT NOT NULL,
      app_version    TEXT,
      schema_version INTEGER NOT NULL,
      hard_signals   TEXT NOT NULL,  -- JSON: Embedding-Modell, Collection,
                                     -- Prompt-Digest, DM-Fallback, …
      raw            TEXT NOT NULL   -- JSON-Blob: exakt der Cache-Dateiinhalt
  );
  ```

  Jeder `--refresh-cache`-Build archiviert den kompletten Cache (aktuell
  ~544 KB je Build — auch über Monate unkritisch). Damit bleiben auch
  alte DM-Jitter-Familien dauerhaft vergleich- und re-tunierbar.
- **DB-Restore statt Rebuild:** Wenn `load_cache` die Datei als veraltet
  oder fehlend meldet und in `cache_builds` ein Eintrag mit passendem
  `schema_version` **und** identischen Hard-Signals existiert, wird der
  Cache aus der DB wiederhergestellt — statt Embedding-/DM-Calls neu zu
  rechnen. Ein echter Rebuild passiert nur, wenn auch die DB nichts
  Passendes hat.
- **Abgrenzung zum Append-Log:** Die runs.db ist ein Ereignisprotokoll
  (niemals updaten); der Cache ist ein veränderlicher Arbeitsstand. Die
  Trennung bleibt: Datei = heißer Zustand, DB = unveränderliche Builds.

## 10. Integration in die Runner

| Tool | Hook | Runde |
|---|---|---|
| `parameter_tuning` | Optuna-Storage `sqlite:///…/runs.db`, Study-Name = `inputs_hash`; Enqueue: DB-Incumbent (+ Snapshot-Incumbent bleibt); Abschluss-Insert in `runs`+`tuning_runs` | 1 |
| `evaluate_rag` | Detaildaten nach `case_results` + Aggregat nach `quality_runs` (zusammen mit dem CSV-Export) | 1 |
| `request_looper` | Messungen nach `loadtest_requests` | 1 |
| Cache-Archiv (in eval_lib) | Nach `--refresh-cache`: Build nach `cache_builds` archivieren; bei veralteter/fehlender Datei: Restore aus der DB statt Rebuild (§9) | 1 |
| `calculate_kpis` | KPI-Report nach `kpi_reports`; Runde 2: Aggregation direkt aus der DB statt CSV-Globs | 2 |
| Health-Check (`app/tools/faq_health_check.py`) | Report nach `health_checks` inkl. Collection-Fingerprint/-mtime | 1 |
| Dashboard/Web | Liest `runs` + Tabellen; Vergleichsansichten (F0.5↔P95, Jitter-Familien, Health-Verlauf) | später |

Alle Inserts kurz und fehlertolerant (DB-Ausfall darf eine Evaluation
nicht scheitern lassen — `except sqlite3.Error: warn`).

## 11. Beispiel-Queries (die eigentliche Ausbeute)

```sql
-- Läufe auf identischen Rohdaten (Jitter-/Determinismus-Check)
SELECT r.run_id, r.app_version, t.best_f05, r.started_at
FROM tuning_runs t JOIN runs r USING (run_id)
WHERE r.inputs_hash = :h ORDER BY r.started_at;

-- Qualität je Konfiguration + Version über alle Cache-Builds hinweg
SELECT r.app_version, r.config_hash,
       COUNT(*) AS n, MIN(q.f05), MAX(q.f05)
FROM quality_runs q JOIN runs r USING (run_id)
GROUP BY r.app_version, r.config_hash ORDER BY q.f05 DESC;

-- F0.5 ↔ P95 derselben Konfiguration UND derselben App-Version
SELECT q.f05, q.p95_ms, r.started_at
FROM quality_runs q
JOIN runs r ON r.run_id = q.run_id
WHERE r.app_version = :v AND r.config_hash = :cfg
  AND r.run_id IN (SELECT run_id FROM runs WHERE kind = 'loadtest');
```

*Anm.: Sollen Latenz- und Qualitätslauf unbedingt im selben Prozess
stammen (wie heute im evaluate.py-Full-Run), oder genügt
Konfigurations-Gleichheit? Empfehlung: beide verlinken — über
`config_hash`-Gleichheit und über explizite Group-RUN_ID anläufe des
evaluate.py-Runners (`group_id`-Spalte in `runs`, die Full-Run
vergeben kann).*

Per Helper in `evaluation/run_db.py` verpackt (`best_for_inputs()`,
`compare_configs()`, `jitter_spread()`, `health_history()`), kein eigenes
CLI nötig.

## 12. Risiken / Notizen

- **OneDrive:** `runs.db` liegt im OneDrive-Ordner. SQLite + Cloud-Sync
  ist grundsätzlich heikel (Datei-Locks); im Einzelbetrieb mit kurzen
  Transaktionen und WAL akzeptabel. Bei korrupter DB: löschen und neu
  seeden — die Detaildaten jedes Laufs sind in der DB selbst, unter
  Umständen geht nur Metadaten-Geschichte verloren; die
  Export-Dateien bleiben vollständig erhalten.
- **Wachstum:** case_results ~138 Zeilen je Eval, loadtest_requests
  ~220 je Loadtest — mengenmäßig irrelevant; Optuna-Trials sammeln
  sich an, unter 100k unkritisch.
- **Kein Pflicht-Backfill:** Altbestand (CSVs/JSONs) bleibt Dateien;
  optionaler Importer (deshalb „Runde 2" weiter verfügbar) kann sie
  als `kind`-Läufe mit `app_version=NULL`/`legacy` einlesen, kann aber
  Fingerprints nicht zuverlässig rekonstruieren.
- **Zeitzonen:** started_at/finished_at als lokale ISO 8601 wie heute
  üblich (konsistent zu `recommended_settings.json`).

## 13. Umsetzungsplan (wenn es losgeht)

1. `evaluation/run_db.py`: Schema, Insert-Helper, Fingerprint-Funktionen
   (`collection_fingerprint` inklusive), Seed-Migration (Inkumbent
   einpflegen, `app_version` setzen).
2. `eval_lib.py`: CACHE_SCHEMA 3 + `inputs_hash` schreiben/lesen;
   Cache-Archivierung nach `cache_builds` + DB-Restore-Pfad (§9).
3. `settings.py`: Bump-Konvention dokumentieren (Doc-Text) + `code_digest`-Helper.
4. `parameter_tuning/__main__.py`: Optuna-Storage + DB-Enqueue + Insert.
5. `evaluate_rag.py` / `request_looper.py` / Health-Check: Inserts.
6. `calculate_kpis.py`: JSON-Report nach `kpi_reports`; danach (Runde 2)
   Aggregation aus der DB umstellen.
7. Tests: Fingerprint-Stabilität, Incumbent-Auswahl, Schema-Bump-Rebuild,
   health_checks-Fingerprint-Logik.

## 14. Umsetzung (abgeschlossen 26.11.)

Der Plan aus §13 ist umgesetzt; Abweichungen und Entscheidungen:

- **`evaluation/run_db.py`** — Schema (9 Tabellen inkl. `schema_version`),
  Insert-Helper, `code_digest`, `collection_fingerprint` (über FAQ-Entry-IDs,
  die den Content-Hash tragen — exakt ohne mtime), `collection_changed_at`
  als mtime-Näherung. `RUNS_DB` per Env-Var `EVAL_RUNS_DB` umlenkbar; alle
  Helper fehlertolerant (Warnung statt Exception).
- **`eval_lib.py`** — CACHE_SCHEMA 3: `inputs_hash` über die Rohmatrizen je
  Case (`inputs_hash_for_raw_cases`), Archivierung jedes Builds in
  `cache_builds`, Restore-Pfad in `load_cache` (Datei ungültig → DB-Archiv
  bei identischem Schema + Hard-Signalen → zurückschreiben in die Datei).
  `cache_inputs_hash()` / `LAST_CACHE_META` liefern den Hash an die Runner.
- **Tuning (`parameter_tuning/__main__.py` + `search.py`)** — Study-Name =
  `inputs_hash`, Storage default `sqlite:///{RUNS_DB}`, `evaluate_params()`
  für Seed-Migration (bei leerer DB wird der Env-Inkumbent als
  `incumbent_source='seed_env'` eingetragen), DB-Incumbent (`best_incumbent`
  → `trial_params`, gefiltert auf aktive Gruppen und **identische
  Tuning-Gruppen-Aktivierung** — Schema 2, Spalte `tuning_groups`:
  `best_f05` ist nur innerhalb derselben Feature-Konstellation vergleichbar;
  Einträge vor Schema 2 liefern keine Anker) als zusätzlicher
  Enqueue-Anker; Abschluss-Insert mit `best_trial_params` +
  `tuning_groups`-Signatur. `jitter_spread` filtert analog (R4.3-Streuung
  ohne Konfigurationsmischmasch).
- **Runner** — `evaluate_rag` (quality + case_results), `request_looper`
  (loadtest + Zeilen aus der Profiler-CSV), `faq_health_check` (health_check
  mit Fingerprint + mtime-Näherung, Import-guarded für Deployments ohne
  `evaluation/`), `calculate_kpis` (kpi + JSON-Report).
- **Versionierung** — `APP_VERSION` in settings.py UND `.env` auf 0.2.0
  gesetzt (`.env` überschreibt den Default; nicht vergessen beim nächsten
  Bump). `code_digest` als Warnnetz gegen gleich_Version_anderer_Code.
- **Tests** — `tests/Unit/test_run_db.py`; autouse-Fixture `isolated_runs_db`
  in `tests/Unit/conftest.py` lenkt `RUNS_DB` pro Test auf `tmp_path`
  (Tests fassen die reale DB nie an). 116 Unit-Tests grün.
- **Migration des Alt-Caches** — bestehender Schema-2-Cache wurde
  deterministisch migriert (Rohmatrizen unverändert, `schema=3`,
  `inputs_hash` ergänzt) und archiviert; kein Rebuild nötig.

## 15. Quelldatei-Versionierung (ergänzt zum Design)

Der Health-Check prüft die **Quelldatei** (`Tabelle_Chatbotfragen.csv`), nicht
die Live-Collection — Leute sollen nachbessern können, bevor die DB aktualisiert
wird. Damit nachvollziehbar bleibt, ob der geprüfte Stand auch der importierte
ist:

- **Version = Inhalts-Fingerprint, kein mtime.** Reines Öffnen ändert die mtime
  nicht, aber Speichern ohne inhaltliche Änderung und OneDrive-Sync tun es —
  mtime ist also kein brauchbares Versionsmerkmal. Stattdessen fingerprinten
  wir die Entry-IDs (`ID:content-hash`): `FAQImporter.source_fingerprint()`
  (app-seitig, bitidentisch zu `run_db.collection_fingerprint`).
- **Live-Import stempelt:** `FAQImporter.import_data()` schreibt nach dem
  Sync `faq_source_fingerprint` / `faq_source_updated_at` / `faq_source_file`
  in die Chroma-Collection-Metadaten (neue API
  `VectorStore.set_collection_metadata`, Chroma-Override merge-t) und loggt
  einen Run `collection_update` mit `runs.collection_fingerprint` in die
  Run-DB. Der Health-Check-Temp-Import stempelt **nicht**
  (`stamp_source=False`).
- **Health-Check vergleicht:** Der Report (und der `health_checks`-Snapshot)
  enthält `source_fingerprint` (geprüfte Datei), `last_import_fingerprint`
  (letzter `collection_update`-Run) und `source_matches_last_import`.
  `False` ⇒ „Quelldatei wurde nach dem letzten DB-Import geändert — bitte
  prüfen/importieren“ oder umgekehrt.
- **Migration:** `runs.collection_fingerprint` wird per `ALTER TABLE` ergänzt
  (idempotent in `init_db`).

## 16. Cache-Bump auf SCHEMA 4 — Instruktions-Features (R7, 30.11.)

- **Neu:** `CACHE_SCHEMA = 4` in `evaluation/eval_lib.py`; der Cache
  hält zusätzlich die Roh-Cosines der Instruktions-Features
  (`aspect_instructions`: Query-Embedding mit Aspekt-Instruktion gegen
  fixe, uninstruierte Kandidaten-Embeddings).
- **Trigger:** ein nicht-leeres `embedding_aspect_instructions`
  (content_config.yaml) oder eine Änderung der Instruktions-Texte ist
  ein Hard Signal → Rebuild. Die Kandidaten-Embeddings sind
  instruktionsunabhängig → kein DB-/Centroid-Rebuild.
- **Kompatibilität:** `load_cache` akzeptiert Schema 3 → 4 nicht
  on-the-fly; Rebuild via `--refresh-cache` (baut die DM-Rohmatrix
  live mit, Kosten einmalig je Instruktions-Satz). Alte Caches bleiben
  über das `cache_builds`-Archiv der Run-DB wiederherstellbar, solange
  die Hard-Signaturen unverändert bleiben.

## 17. Schema 3 — `runs.description` (Lauf-Beschreibung)

- **Neu:** Spalte `runs.description TEXT` (per `ALTER TABLE` migriert,
  idempotent in `init_db`; `SCHEMA_VERSION = 3`).
- **Zweck:** freitextliche Menschen-Lesbar-Erklärung „was war dieser Lauf?" —
  neben dem maschinellen `notes`-Tag (Profil, Study-Name). Während ein
  Experiment-Block läuft (Faktor-Arme, Re-Tunings) sonst nicht mehr
  rekonstruierbar, welcher Snapshot welche Fragestellung hatte.
- **Beschicken:** `evaluate.py --note "…"` → `EVAL_DESCRIPTION` →
  `evaluate_rag` / `parameter_tuning` schreiben sie in `start_run`.
  Compare-Sicht zeigt sie gekürzt (`note`-Spalte).
- **Migration:** Bestands-DBs erhalten die Spalte beim nächsten `_connect`
  automatisch; alte Zeilen haben `description = NULL`.

## 18. Schema 4 — Loadtest-Detaildaten um Case/Endpoint/Fehler erweitert (04.12.)

- **Neu:** Spalten `loadtest_requests.case_id`, `.endpoint`, `.error_type`
  (per `ALTER TABLE` migriert, idempotent in `init_db`;
  `SCHEMA_VERSION = 4`) — die rohen Profiler-CSV-Spalten
  (`Case ID`, `Endpoint`, `Error Type`), die zuvor beim Übernehmen
  verworfen wurden.
- **Zweck:** per-Case-Latenzanalyse (welche Workload-Fragen sind langsam?)
  und Fehlerart-Attribution aus der DB heraus — vorher nur über die
  Profiler-CSVs möglich, die der Looper mit Run-ID im Dateinamen schreibt
  und damit nicht stabil über `load-test-quick.csv` auffindbar waren.
- **Beschicken:** `request_looper.main()` liest nach `loop_requests` die
  Profiler-CSV(s) unter dem tatsächlichen Dateinamen
  (`stem-<run_id>.csv`, je Thread-Stufe eine eigene Datei) und
  `record_loadtest_requests` mappt die CSV-Spalten 1:1. Zusätzlich läuft
  `runs.description` (Arm-Beschreibung via `--note`/`EVAL_DESCRIPTION`)
  jetzt auch für Loadtest-Runs.
- **Migration:** Bestands-DBs erhalten die Spalten beim nächsten
  `_connect` automatisch; alte Zeilen haben `NULL`. Reiner Zusatz, keine
  bestehenden Keys geändert — Qualitäts-/Tuning-Runs unverändert.
- **Begleit-Fix:** der Readback-Pfad im Looper war bisher fix
  (`load-test-quick.csv`) und verfehlte die UUID-Dateien → seit dem
  UUID-Naming (12.11.) landeten keine Loadtest-Zeilen in der DB und Runs
  blieben auf `status='running'` stehen. Mit Schema 4 behoben.
