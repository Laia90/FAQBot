# TODO / Roadmap — FAQ-Bot

Stand: 2026-12-03. Kurzfristige Arbeitspakete und mittlere Roadmap-Items
(Teams, Auth, Golden-Dataset-Automatisierung) in einem Dokument; ausstehende
Punkte aus der laufenden Session oben, Roadmap unten. Geplante/bewertete
Eval-Läufe leben in `docs/eval-runs.md` — dieses Dokument verweist nur
dorthin, statt eigene Run-Pläne zu duplizieren. §4 listet die rein externen
Abschluss-Schritte nach Go (je Schritt: welcher Live-Test danach läuft),
§5 die Punkte, die an Entscheidungen (u. a. Datenschutz) hängen.

---

## 1. Kurzfristig (laufende Session)

- [ ] **Quelle v3 + Golden v2: Review ausstehend** — `data/DB-Input/Tabelle_Chatbotfragen_v3.csv`
      (63 Einträge: A-Cluster-Merges 21+24a+43+47a / 23+47b, Split 24b
      „Wer muss das Urlaubsformular unterschreiben?", Split 53a/53b,
      13 ohne `pause`-KW, 30 geschärft, Keyword-Fixes 38/5/8/14/26/29/55/46,
      timetracking aus 21 entfernt) und `eval/data/golden_dataset_v2.csv`
      (158 Cases, Remaps 43→21/24→42/53a+b, neue Coverage-Cases für
      früher leere Einträge + 24 + 66, drei mehrdeutig-Cases 46/6/42)
      sind geschrieben und warten auf manuelle Durchsicht. Nach GO:
      Server mit neuer Collection starten → Update → ID-Mapping-Check →
      Tuning + Quality-Eval (R9) im Hintergrund; Ergebnisse bestimmen,
      ob weitere Läufe (schärfere Thresholds, abweichende Konfig)
      auf der neuen KB lohnen.

      Stand 03.12. (Abend): Vorbereitung abgeschlossen — Collection
      `faq-bot-v3` + DB `../data/chroma-v3` per Server-Update gebaut
      (65 Docs verifiziert), ID-Mapping-Check: 36 Golden-Cases auf die
      aktuellen v3-Antworttexte synchronisiert, 0 Abweichungen.
      Health-Check v6: WARNING-frei bis auf Cluster-Paare (Merge-/Split-
      Kandidaten, siehe eval-runs). Erster R9-Start wurde abgebrochen
      (Feierabend, Tuning bräuchte ~30–35 Min: Cache-Rebuild ~20 Min
      bei ~8 Cases/Min, Trials ~10 Min, Quality aus Cache ~5 Min) —
      **Neustart morgen auf GO**, komplette Zeit neu anfallen (Cache
      baut bei den geänderten Inputs ohnehin von vorn), nicht wiederholt
      abbrechen. Restart-Kommando (cwd `code`):
      `./.venv/Scripts/python.exe -X utf8 -m evaluation.evaluate --mode
      tuning --profile R9 --tag R9 --trials 5000 && … --mode quality
      --profile R9 --tag R9`, Ollama muss laufen.
- [x] **Health-Check v2** — erledigt (03.12.): Cosine-Raum passend zum
      Produktiv-Index (Duplikate 0.125 Distanz, Margin-Schwelle jetzt aus
      `RAG_MIN_SCORE_GAP` statt hartcodierter 0.1 aus L2-Zeiten);
      Duplikat-/Cluster-/Embedding-Prüfung nutzen gespeicherte Vektoren
      (`TempChromaStore.get_embeddings()`) statt Neu-Embeddings; drei neue
      WARN-Prüfungen: Frage-Cluster (≥ 3 gegenseitig ähnliche Fragen),
      Fragetyp-Mix (eine Frage, mehrere Fragetypen → Split-Kandidaten),
      Keyword-Hygiene (leer/Tippfehler-/Fremdsprach-Verdacht, fuzzy ≥ 0.8);
      Report-Cache über `source_fingerprint` + `config_fingerprint`;
      bewusst NICHT: Paraphrasen-Probes, Gate vor dem Update (Arbeitsregel,
      nicht Code), Embeddings aus der Produktiv-DB. Tests: 17 grün.
      Doku: `docs/faq-pflege-anleitung.md` (Abschnitte 4.5–4.7),
      `docs/evaluation.md` (Health-Check v2).
- [x] **KB-Revision evaluiert (R8)** — erledigt (03.12.): überarbeitete
      CSV auf `test6-cosine-rev`, R3.1-Config; f05_at_recommendation
      0.9340 vs. R7.0 0.9363 — keine Verbesserung, KB-Überarbeitung
      allein zieht die Rest-FN nicht. Konsequenz: Cluster-Analyse der KB
      (manuell) → Quelle v3 + Golden v2 (siehe oben). Details in
      [Eval-Runs](eval-runs.md).
- [x] **Demo-Deployment umgebaut** — erledigt (03.12.): Skripte nach
      `deployment/` (windows/ bzw. linux/ je Skript-Paar);
      `deployment/scripts/New-DemoPackage.ps1` wählt Targets und baut
      je Target ein Paket mit passenden Skripten, Bash-Pendant
      `Build-DemoPackage.sh`; Seed-Run-DB im Paket statt JSON
      (Neuinstallation startet Eval-DB bei 0 — im Demo-README vermerkt;
      „Update statt Ersetzen" als Roadmap-Item §3.4); `.gitattributes`
      um `*.ps1 text eol=crlf` erweitert (UTF-8-BOM für Umlaute nötig);
      OLLAMA_MODEL zurück in `.env.example` (Endpunkte existieren).
- [x] ~~**`docs/eval-runs.md` lesbar machen**~~ — erledigt (03.12.):
      Lauf-Karten mit Ziel/Setup/Status statt chronologischem Anhang;
      R8 auf Ergebnis verdichtet, R9 als Planungs-Karte ergänzt;
      Konventionen/Metrik/Cache unverändert.
- [x] **`/admin/eval/production` 404 im Demo-Paket** — behoben (03.12.):
      zwei Bugs in `_weights_match` (app/services/eval_runs_service.py):
      (1) Centroid-Facetten-Gewichte wurden positionell verglichen, liegen
      im Run-Snapshot aber namentlich (`centroid_facet_weight_by_name`) —
      Vergleich auf die namenbasierte Form umgestellt; (2) inaktive Features
      sind doppelt codiert (leere Liste vs. lauter 0-Gewichte) und werden
      jetzt als gleich behandelt. Verifiziert: Live-Snapshot aus
      `.env.example`-Werten matcht den Seed-Run `3fdc2e09`. Demo-Pakete
      neu gebaut (`dist/FAQ-Bot-demo-5-windows|linux.zip`).

- [x] DM-Ersatz-Experimente (19.11.): DM=0 mit/ohne Zentroid-DM-Fallback
      getunt und bewertet — beide unter Baseline (F0.5 0.901 bzw. 0.859 vs.
      0.907 mit DM; e2e 101/138 vs. 110/138). `.env` zurück auf die
      Trial-1025-Werte (mit DM). Anleitung: `docs/konfiguration-ohne-decision-model.md`.
- [x] Zentroid-DM-Fallback = EIN Request für alle unsicheren Facetten
      (jede Facette eine Frage mit eigenem dm_prompt/Criteria statt
      Request pro Facette); Provider-Interface `decide()` auf per-Frage-Choices
      umgestellt; Label-Auswahl filtert jetzt auf Facetten-eigene Labels.
- [x] **Anderes Embedding-Modell testen** — abgeschlossen (26.11.):
      `EMBEDDING_MODEL=qwen3-embedding:latest` (0.6b), Chroma-Collection
      `test6` (49 Docs), Zentroide neu gebaut. e2e-Lauf 26.11. 08:14:
      TPR87/FP1/FN31/Falsch-0/TN19, F0.5 **0.9255**, Precision 98.9 %
      (vs. nomic-Referenz: 110/138 selbst, aber schlechteres
      Precision/Recall-Profil; Restfehler sitzen am Gate, nicht am
      Retrieval — siehe KPI-Kategorien `grenzfall_stichwoerter`,
      `grenzfall_mehrdeutig`). Tuning-Lauf 26.11. zeigte zusätzlich:
      das reine TPE-Optimum lag UNTER dem Inkumbenten (0.8969 vs.
      0.9255, gleiche Metrik) — deshalb sucht der Tuner jetzt mit
      festem Inkumbent-Enqueue + multivariatem TPE
      (`evaluation/parameter_tuning/search.py`).
- [x] **Geteilter Cache für Tuning und Evaluation** — umgesetzt über die
      gemeinsame Bibliothek `evaluation/eval_lib.py` (Golden-Loading,
      Service-Assemblierung, Case-Cache, Rekonstruktion). Beide Tools lesen
      und schreiben `eval/output/cache/golden_case_cache.json`. Bewährte
      Invalidierung: harte Signale (Embedding-Modell, Chroma-Collection,
      Prompt-/Facetten-Deklaration, Floor/Margin, DM-Fallback,
      content_config-Digest, Zentroid-mtime, Golden-Rows, Schema) erzwingen
      Neubau — reine Gewichtsänderungen werden stattdessen aus den gecachten
      Raw-Scores nachgerechnet. Dafür schreibt der Reranker jetzt auch
      0-Gewicht-Features mit ihrem (echten) Raw-Score in den Breakdown.
      Detail: Eval aus dem Cache arbeitet mit gepinnten DM-Werten
      (deterministisch, kein Jitter).
- [x] **Evaluations-Run-DB** — Design stand (2. Fassung, 26.11.):
      `docs/eval-run-db-design.md`. Umsetzung abgeschlossen (26.11.):
      `evaluation/run_db.py` (Runs, Detaildaten, Cache-Archiv, Incumbents,
      KPI-/Health-Snapshots; alles fehlertolerant), Schema-Bump 3 mit
      `inputs_hash` + DB-Restore in `eval_lib.load_cache`, Tuner-Hook
      (`study_name = inputs_hash`, Storage = runs.db, DB-Incumbent als
      Enqueue-Anker, Seed-Migration), Quality-/Loadtest-/Health-/KPI-Hooks,
      `app_version`-Bump-Konvention dokumentiert (settings.py, 0.2.0),
      Tests in `tests/Unit/test_run_db.py` (17 Stück) + autouse
      `isolated_runs_db`-Fixture (Tests fassen die reale DB nie an).
      Restposten: erster reale Smoke über evaluate_rag + Tuning (§13).
- [x] **calculate_kpis: Retrieve Potentials sind harte Konstanten** — behoben
      (26.11.): `retrieval_top3/5/10_coverage` werden jetzt aus dem
      Results-CSV (`chroma_top_3/5/10`, normalisiert über answerable wie in
      `evaluate_rag`) berechnet statt auf nomic-Konstanten (0.9492/0.9746)
      gepinnt zu sein. Verifiziert: 98.31 % / 100 % für den Lauf 26.11.
- [x] **Cosine-Umstellung + Instruktions-Retrieval + Eval-Harness** (26.11.,
      insg. `e9004dd`, `0758057`, `9cc9152`): Chroma-Collections neu mit
      `hnsw:space: cosine` (Collection `test6-cosine`, rebuild via
      `evaluation/rebuild_collection.py`); Qwen3-Query-Instruktion
      (`EMBEDDING_QUERY_INSTRUCTION`, nur Query-seitig, kein DB-Rebuild,
      Eval-Cache-Hard-Signal); Eval-Harness mit Profil-Overlays
      (`evaluation/profiles/<name>.env`), Run-Tagging und
      `--mode tuning/compare` (Workflow + geplante Läufe: `docs/eval-runs.md`).
      Tuning auf Cosine durch (best_f05 0.9190 nominal → empfohlene robuste
      Plateau-Stelle f05 0.9109, von der Quality-Eval exakt reproduziert —
      Differenz zu `best_f05` ist by design, siehe `docs/evaluation.md`,
      Parameter-Tuning). Offene Frage in den geplanten Runs: Wert von laya
      (R3.0-Stripped-Baseline vs. G1-Vollkonfiguration).
- [x] **calculate_kpis: Results-Auswahl zeitsortiert** — behoben (26.11.):
      Auswahl der neuesten Results-Datei nach mtime statt lexikographisch
      (hat den 14:39er-Cosine-Lauf mit dem alten `tuned-de`-CSV verwechselt
      und fälschlicherweise f05 0.9337 statt 0.9109 gemeldet).
- [ ] **request_looper / Load-Profiler** — Latenzbilanz der aktuellen
      Quick-Config messen (DM inzwischen entwertet, Produktivpfad ist
      R7.0/R7.1: Instruktion × Zentroiden). Die Loadtest-Matrix auf der
      finalen Sieger-Config ist als **R4.1** in [Eval-Runs](eval-runs.md)
      geplant; die Latenz-Signatur/KPI-Assoziation (Commit `aac99ed`)
      stellt sicher, dass Loadtests nur bei latenzrelevanter Änderung
      nötig sind.
- [x] **Dokumentation heben** — erledigt (26.11.): `docs/konfiguration.md`
      (Cosine-Score-Skala, `EMBEDDING_MODEL`, `EMBEDDING_QUERY_INSTRUCTION`,
      `CENTROID_*`, `centroid_facets`, `DB_PATH` statt `CHROMA_PATH`),
      `docs/evaluation.md` (Eval-Harness: Profile, Tagging, Compare,
      Optuna-Tuning-Phasen inkl. `best_f05` vs. `f05_at_recommendation`),
      README-Architekturzeile. Tuning-README ist schon aktuell.
- [x] **Anwendungs-Anleitungen** ergänzt (2026-12-01) — rollenbasiert:
      - FAQ-Pflege: `docs/faq-pflege-anleitung.md` (nur
        Quelldatei pflegen + Health-Check-Deutung; komplett technikfrei —
        Auslöseweg Portal/Teams steht noch aus, Abschnitt ist als
        Platzhalter markiert)
      - IT normaler Betrieb: `docs/anleitung-it-betrieb.md`
        (Einrichtung, Update vorher/nachher, Backup, Fehlerbild-Leitfaden)
      - Qualität verbessern: `docs/anleitung-qualitaet.md`
        (Stellschrauben + Folgeaktionen, Qualitäts-Zyklus
        Tuning→Eval→Compare, KPI-Lesart, Do/Don't)
- [ ] **Codebase-Review** — DRY/YAGNI/Namenskonventionen, „test behaviour
      not implementation". Bekannte Kandidaten:
      - `app/dependencies/chat.py` baut ein `AnswerabilityGate`, übergibt aber
        `answerability_gate=None` (Altstand klären)
      - Feature-Muster-Uniformität: Intent-Regex (content_config
        `fragetyp_filter`) vs. Centroid-Facetten — Entscheidung treffen,
        ob/von wann ein Feature-Konzept das andere ersetzt
- [x] **`CENTROID_DM_FALLBACK=True` praktisch testen** — erledigt (02.12.,
      R4.2): entwertet — f05_at_recommendation 0.93625 ≈ R7.0/R3.1, der
      nominale best_f05 0.9412 trägt nicht (Intent wird vom Optimum
      faktisch auf 0 gefahren, FP↓/FN↑-Trade ohne F0.5-Fortschritt, dafür
      zusätzlicher laya-Call). Details in [Eval-Runs](eval-runs.md).
      R4.3 (Jitter, anderer Seed) bestätigte R7.0 als seed-stabil.
- [x] **Git-Commit** — erledigt: der Altbestand (parameter_tuning/,
      Zentroid-Module, Feature-Factory, Output-Umsortierung) ist seit dem
      19.11. thematisch eingecheckt; seither laufen Doku-/Eval-Arbeiten in
      kleinen Einzel-Commits.

## 2. Offene Auswertungen

- [x] ~~Tuning-Ergebnis der Centroid-Gruppe auswerten~~ — erledigt
      (01.12., R3.1: frisch getunt, f05 0.9363, einziger positiv
      getragener Einzelfaktor; Details in [Eval-Runs](eval-runs.md)).
- [x] ~~KB-Revision evaluiern (überarbeitete CSV)~~ — erledigt (03.12., R8):
      siehe Kurzfristig oben — 0.9340 vs. 0.9363, keine Verbesserung;
      Nachfolger ist die Quelle-v3-Reihe (R9).
- [ ] Intent-Regex vs. Centroid-fragetyp: Gewicht-0-Test im Tuning und
      Regex ggf. ablösen — über die Faktor-Reihe hinaus nicht mehr
      explizit geplant; nur noch sinnvoll, wenn R7.1 als Sieger-Setup
      steht und die Latenz-/Wartungsfrage neu aufgeht.
- [ ] B.I.-Bericht/Schulungsfolien aktualisieren — Zahlen liegen jetzt
      vor (R3.0 0.9321, R3.1 0.9363, R7.0 0.9363, R8 0.9340; DM entwertet).

## 2a. Pipeline-Verbesserungen — für später diskutiert (noch nicht geplant)

Ideen aus der Diskussion, bewusst zurückgestellt, bis die Run-Reihe
(R4/R5) abgeschlossen und ein Sieger-Setup festgezurrt ist. Jede Änderung
an Retrieval/Reranking ist ein eigener R8-Strang mit Cache-Hard-Signal.

- [ ] **BM25 / hybrides Retrieval** — sparse Ergänzung (oder Fusion, z. B.
      RRF) zum dichten Chroma-Retrieval; Ziel: die Rest-FN der
      `grenzfall_stichwoerter`-Kategorie abholen, die im dichten Score
      untergehen. Braucht: BM25-Index über die KB (Aufbau parallel zum
      Chroma-Rebuild), Tuning-Gruppe für den Fusionsanteil, KPI-Vergleich
      gegen R7.0.
- [ ] Weitere Kandidaten ( Ranking-Reihenfolge noch offen ):
      Query-Rewriting/HyDE vor dem Retrieval, Cross-Encoder als
      Reranker-Ersatz (Latenz prüfen), Mehrdeutigkeits-Retrieval
      (Top-K-Diversität statt reiner Score-Sortierung).

---

## 3. Roadmap

### 3.1 Golden-Dataset automatisch erzeugen

- [ ] Flag in der `.env`/`tuning_config.yaml`: golden dataset bei jedem
      DB-Update neu generieren (default aus, weil manuelle Kontrolle)
- [ ] Generierungsansatz:
      1. Positiv-Fragen direkt aus den KB-Fragen (bestmögliche "positiv"-Cases)
      2. Paraphrasen via Decision-Model (Restbudget vorhanden → im Tuning-Modus
         abwägen; alternativ einfache heuristische Paraphrasen)
      3. Grenzfälle generisch ableiten (Kleinschreibung, Tippfehler-Ersetzung,
         Fragmente/„-{Stichwort}-Stil", lange Ausschreibungen)
      4. Negativ-/Fast-Treffer-Fälle aus thematisch verwandten KB-Einträgen
- [ ] `erwartete_entry_id` ohne LLM direkt aus dem Entry ableiten;
      nicht-deterministische DM-Paraphrasen mindestens versionieren
- [ ] Output unter `eval/data/` (z. B. `golden_dataset_auto_YYYY-MM-DD.csv`);
      jeder generierte Datensatz sollte vor dem produktiven Einsatz manuell
      durchgesehen werden (Autogeneration erzeugt keine Wahrheit)
- [ ] Wechselwirkungen beachten: Tuning-Cachedaten sind query-abhängig → nach
      Golden-Set-Wechsel ist `--refresh-cache` Pflicht (steht so im
      Tuning-README, aber an der Stelle nochmal hervorheben)

### 3.2 Teams-Anbindung

Plan: `docs/teams-anbindung-plan.md` (Phasen A–D; m365agentsplayground
als lokaler Teams-Ersatz, Umsetzung nach Go-Ahead). Kurzliste:

- [ ] Produktionaler Kanal: Azure Bot Service → Microsoft Teams (adaptive
      Cards statt Chat-UI); klären, wie Datei-/Karten-Antworten transportiert
      werden
- [ ] Recherche Microsoft-Test-Ökosystem (statt eigenem Test-Setup):
      - Bot Framework **Emulator** für lokale End-to-End-Tests
      - **Microsoft 365 Agents Toolkit** (ehem. Teams Toolkit) für
        Lokaldebugging und Provisionierung
      - Unit-Tests der Bot-Logik unabhängig vom Kanal (BotAdapter-Abstraktion)
- [x] Langlaufende Antworten: vom 5-s-Budget gelöst (03.12.) —
      `TEAMS_ASYNC_REPLY` + `TEAMS_LOADING_CARD`: Platzhalter-Karte
      („Antwort folgt") wird per PUT durch die Antwort-Karte ersetzt,
      Fallback auf neue Nachricht; Fake-Kanal-E2E-Tests. Damit ist
      **Phase C ohne Tenant abgeschlossen** — der Rest der Phase
      (echtes proaktives Messaging gegen Azure) ist an Phase D gekoppelt.
- [ ] Deployment-Trennung beachten: aktueller Service läuft lokal mit Ollama;
      Teams-Anbindung braucht definierten Hosting-Weg (Server in der Firma
      vs. Azure Bot Service-Tunneling) — mit IT klären
- [ ] Rate-Limits/Retry-Verhalten des Teams-Kanals beim Load-Profiler mittesten

### 3.3 Sicherheit

- [x] **Rollenbasierte Auth** — Grundgerüst umgesetzt (Dez. 2026):
      `AUTH_BACKEND` mit `off` (Dev/Eval), `mock` (Header-Identity, Tests) und
      `oidc` (Microsoft Entra, `app/auth/oidc.py` inkl.
      `AZURE_GROUP_ROLE_MAP`); Portal-Login mit signierter Session
      (SessionMiddleware, `AUTH_SESSION_SECRET`); Router-Level
      `require_roles` (Rollen `chat`/`admin`); Tests in
      `tests/Unit/test_auth.py` und OIDC-Tests. Offen für Produktion:
      Entra-App-Registrierung bei der IT beantragen, `AUTH_SESSION_SECRET`
      setzen, Backend auf `oidc` umstellen.
- [x] **Prompt-Injection-Schutz + Query-Logging + Rate-Limiting** — erledigt
      (03.12., Commit `65af95c`): `app/security/query_filter.py`
      (harte Blocks: leer/Steuerzeichen/zu lang; Soft-Flag `prompt_signature`
      per Injection-Regexes, 400 mit Reason-Codes — die DM-Ausgabe war schon
      vorher Label-Only), `QUERY_LOGGING=off | suspicious | on` über
      `app/security/query_logging.py` (default off = Datenschutz; suspicious =
      nur vorfiltermarkierte Queries mit Reason-Codes; on = alle Queries),
      Fixed-Window-Rate-Limits pro Identity/Teams-Absender über
      `app/security/rate_limit.py` (`RATE_LIMIT_PORTAL_PER_MIN` /
      `RATE_LIMIT_TEAMS_PER_MIN`, 0 = aus). Verdrahtet in Portal-Chat-Routen
      und Teams-Eingang. Tests: `tests/Unit/test_query_security.py` (17).
      Bewusst offen: Regelung, welcher Logging-Modus produktiv gilt —
      bleibt für den Produktivgang.
- [ ] **Restliche Basics durchziehen** (wenn Auth steht):
      - HTTPS-Erzwingung/Konfiguration hinter Reverse Proxy — Code-Seite
        vorbereitet (03.12.): `app/middleware/proxy.py` (Proxy-Header-Übernahme
        `TRUST_PROXY_HEADERS`, Redirect + Secure-Cookie + HSTS via
        `ENFORCE_HTTPS`), verdrahtet in `app/main.py`, Unit-Tests
        `tests/Unit/test_https_proxy.py` (12), Live-Tests vorbereitet
        (`tests/Integration/test_https_live.py`, `HTTPS_INTEGRATION=1`).
        Rest: Reverse Proxy aufsetzen + beide Flags in der `.env` —
        Details in `docs/konfiguration.md` (Reverse Proxy / HTTPS)
      - Secrets nicht in Repo-Dateien — Code-/Repo-Seite verifiziert sauber
        (03.12.): `.env` gitignored, nur `.env.example` mit leeren
        Secret-Werten getrackt, Demo-Paket kopiert ausschließlich
        `.env.example` (New-DemoPackage liest die lokale `.env` nur für
        `FAQ_INPUT_FILE`). Rest ist Betriebsdiziplin beim Deploy
      - ~~Debug-Endpoints entfernen oder absichern~~ — weitgehend erledigt
        (03.12., Commit `65af95c`): doppelter Health-Check-Endpoint entfernt
        (Audit), `ENABLE_OPENAPI_DOCS=false` blendet `/docs`, `/redoc` und
        `/openapi.json` aus; keine weiteren Debug-Endpoints im Code gefunden
      - ~~Rate-Limiting pro Channel~~ — erledigt (siehe oben)
- [ ] Security-Review mit der IT vereinbaren, sobald Teams-Anbindung und
      Auth-Anbindung eine erste Version haben

### 3.4 Demo-Deployment — Upgrade auf „Update statt Ersetzen"

- [ ] **Installations-Upgrade statt Neuinstallation** — das Demo-Paket
      (`deployment/scripts/New-DemoPackage.ps1`) liefert derzeit eine
      frische Umgebung; eine Neuinstallation startet die Eval-DB von 0
      (vermerkt im Demo-README). Langfristig: Setup so erweitern, dass ein
      Update über eine bestehende Installation möglich ist —
      - existierende `runs.db` übernehmen, wenn `schema_version` +
        `alembic_version` zur mitgelieferten Code-Version passen
      - bei Schema-Differenz Migration anstoßen (Alembic-Migrationskette
        der Run-DB nutzen), statt DB zu verwerfen
      - gleiches für Chroma-Index/Zentroiden: Rebuild nur bei
        Fingerprint-/Schema-Änderung, nicht pauschal
- [ ] Packaged-Seed-DB aktuell halten: Seed-Lauf (R3.1-Konfig auf der
      Demo-KB) bei jedem Paket-Bau neu erzeugen, damit Dashboard-Startwert
      und Code-Stand synchron bleiben

---

## 4. Rein Externes — Abschluss-Phase nach Go

Alles hier ist code-seitig vorbereitet und getestet; es bleibt nur die
externe Einrichtung (IT/Tenant/Hosting) plus Konfiguration in der `.env`.
Reihenfolge unten = sinnvolle Abarbeitung: Proxy zuerst (Auth und Teams
laufen danach über https), dann Auth, dann Teams. **Keiner dieser Schritte
braucht Code-Änderungen — nur Setup + `.env`.** Nach jedem Schritt der
dazugehörige Live-Test gegen die laufende Produktiv-Umgebung.

- [ ] **1. Hosting + Reverse Proxy mit HTTPS** (IT: Server in der Firma,
      Proxy davor; App nur vom Proxy erreichbar — Bind `127.0.0.1` oder
      Firewall). `.env`: `TRUST_PROXY_HEADERS=True`, `ENFORCE_HTTPS=True`
      (Details: `docs/konfiguration.md`, Reverse Proxy / HTTPS).
      Danach: `set HTTPS_INTEGRATION=1 && python -m pytest
      tests/Integration/test_https_live.py` — prüft echten 301-Redirect,
      HSTS-Header und Secure-Flag des Session-Cookies.
- [ ] **2. Entra-App-Registrierung + Auth-Produktivgang** (IT: App-
      Registrierung mit Redirect-URI auf `/auth/callback` beantragen).
      `.env`: `AUTH_SESSION_SECRET` setzen, `AUTH_BACKEND=oidc`,
      `AZURE_TENANT_ID`/`AZURE_CLIENT_ID`/`AZURE_CLIENT_SECRET`/
      `AZURE_REDIRECT_URI` füllen.
      Danach: `python -m pytest tests/Integration/test_auth_oidc_entra.py`
      — echter JWKS-Fetch, Authorize-URL aus echter Konfig, optional
      voller Portal-Login via `FAQBOT_OIDC_TEST_CODE` (Ablauf im
      Test-Docstring).
- [ ] **3. Teams-Anbindung Phase D** (parallel zur Registrierung
      beantragen: Azure Bot Service, App-ID/Secret bzw. Managed Identity,
      Teams-Kanal aktivieren; Messaging-Endpoint zeigt auf den Server
      aus Schritt 1). `.env`: `TEAMS_BOT_AUTH=required` +
      `TEAMS_MICROSOFT_APP_ID`; Rollen-Mapping `from.aadObjectId` →
      App-Rollen klären (Plan: `docs/teams-anbindung-plan.md`, Phase D).
      Danach: `set TEAMS_INTEGRATION=1 && python -m pytest
      tests/Integration/test_teams_live.py` — Connector-Versand an echte
      `serviceUrl`, msteams-Payloads (Mention, Tenant-/AAD-IDs) und
      MSA-Token-Validierung am Endpoint (`TEAMS_TEST_TOKEN` setzen).
- [ ] **4. Load-/Retry-Verhalten des echten Kanals** — erst nach Schritt 3
      messbar: Rate-Limits/Retries des Teams-Kanals im Load-Profiler
      mittesten (Latenzreferenz bleibt R4.1 aus dem HTTP-Loadtest; die
      Latenz-Signatur stellt sicher, dass nur latenzrelevante Änderungen
      einen neuen Loadtest nötig machen).
- [ ] **5. Security-Review mit der IT** — sobald Schritte 1–3 stehen:
      gemeinsame Review von Proxy-Konfig, Auth-Backend, Teams-Kanal und
      den getroffenen Datenschutz-Entscheidungen (§5).

---

## 5. Entscheidungsabhängige Punkte

Nicht blockiert durch Technik, sondern durch Entscheidungen — teils
Datenschutz, teils Architektur/Produkt. Erst nach Entscheidung Umsetzung
planen (wo nötig als eigener Eval-Strang, siehe §2a).

- [ ] **Produktiver `QUERY_LOGGING`-Modus** — Datenschutz-Entscheidung:
      `off` (Datenschutz-Default, nichts wird gespeichert) | `suspicious`
      (nur vom Vorfilter markierte Queries mit Reason-Codes) | `on` (alle
      Queries, nur für organisierte Tester-Sessions). Technisch fertig
      (`app/security/query_logging.py`); es fehlt nur die Regelung, welcher
      Modus produktiv gilt — mit Datenschutz/IT festlegen und im
      IT-Betriebs-Dokument verankern.
- [ ] **Konversationshistorie über Teams** (`NUMBER_OF_TURNS=0` heute) —
      bewusst zurückgestellt, weil die spekulative Antwort vergessen geht:
      Datenschutz vor Technik. Bei Entscheidung für Historie:
      - Retention/TTL festlegen und Löschregel dokumentieren (heute speichert
        die App gar nichts zwischen Requests — der privacy-freundliche
        Default, der damit aufgegeben wird)
      - Datenminimierung: möglichst Entry-IDs + Bestätigungen statt roher
        Fragetexte; roher Text nur mit Opt-in je Konversation
      - Recht auf Löschung: Delete-Pfad je Teams `from.id`/Konversations-ID
      - Injection-Fläche: Historie fließt in DM-Prompts → Query-Vorfilter
        muss auch auf Historien-Inhalte laufen, nicht nur auf die neue Message
      - Mechanisch klein: Konversations-ID ist vorhanden, begrenztes
        `dict[conversation_id -> turns]` + `NUMBER_OF_TURNS` aus der Konfig
      - Live-Test danach: bestehende Fake-Kanal-E2E erweitern + Teams-Playground
      - Datenschutz-Abstimmung (Beauftragte/r) VOR der Umsetzung
- [ ] **Datei-/Anhangs-Transport über Teams** — nur bei benanntem
      Anwendungsfall (aktuelle Antworten passen in Adaptive Cards, einfache
      FAQ); sonst kein Bedarf (Plan: `docs/teams-anbindung-plan.md`,
      Offene Punkte).
- [ ] **Hosting-Weg für den Service** — Firmenserver (dort auch Ollama)
      vs. Azure-näheres Setup; ist Teil des Teams-Phase-D-Go-aheads und
      betrifft Betrieb/Backup (mit IT klären, Fließtext in
      `docs/teams-anbindung-plan.md`, Phase D.1).
- [ ] **Feature-Konzept Intent-Regex vs. Centroid-Facetten** — ob/von wann
      ein Konzept das andere ersetzt; nur relevant, wenn R7.1 als
      Sieger-Setup steht und die Latenz-/Wartungsfrage neu aufgeht
      (Details: §1, Codebase-Review).
- [ ] **Pipeline-Verbesserungen nach Sieger-Setup** — BM25/hybrides
      Retrieval, Query-Rewriting/HyDE, Cross-Encoder, Mehrdeutigkeits-
      Retrieval: jeder Punkt ein eigener Eval-Strang mit Cache-Hard-Signal,
      Reihenfolge noch offen (§2a).

---

## Archiv / erledigt (Auswahl)

- [x] Zentroid-Klassifikation (Store, Cascade-Classifier, Match-Feature,
      Factory)
- [x] DB-Update + Zentroid-Rebuild verdrahtet (Integrationstest)
- [x] Feature-Factory (`app/quality/ranking/feature_factory`), 4 Duplikate
      entfernt; evaluate_rag misst jetzt das Live-Feature-Set inkl. Zentroide
- [x] Tuning centroid-aware + konfigurierbare Gruppen (`tuning_config.yaml`)
- [x] Tuning-Cache persistiert + Sampler-Seed + Weights-Snapshot
- [x] Output-Unterordner Tuning/Loadtest/Qualitätsevaluation/KPIs
- [x] Fortschrittsbalken in `evaluate_rag`
- [x] Heuristischer Sondierlauf mit aktiven Centroid-Gewichten (106/138;
      Resultat: Gate-Margin-Effekt ungetunter Parameter — bestätigt Bedarf
      für das Centroid-Tuning)
