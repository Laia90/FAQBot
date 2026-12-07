# TODO / Roadmap — FAQ-Bot

Stand: 2026-12-04. Offene Punkte oben (laufende Session, Auswertungen,
Roadmap), erledigte Dinge unten im Archiv — Details zu erledigten Läufen
leben in `docs/eval-runs.md`, zu Konfiguration in `docs/konfiguration.md`.
§4 listet die rein externen Abschluss-Schritte nach Go (je Schritt: welcher
Live-Test danach läuft), §5 die Punkte, die an Entscheidungen (u. a.
Datenschutz) hängen. Hosting-Entscheidung (04.12.): **lokal — kein
Cloud-Hosting**; die Hosting-Form (bare metal vs. Container) wird mit IT
als Teil von §4 Schritt 1 geklärt.

---

## 1. Kurzfristig (laufende Session)

- [ ] **R4.1 — Latenzmatrix** abgeschlossen (04.12., Ergebnis-Karte in
      [Eval-Runs](eval-runs.md)): Zentroiden latenzfrei (R3.1 ≈ Baseline,
      ~1 s Median), Instruktions-Features sind der Latenz-Hebel (~10 s
      Median / ~15 s p95 — 4 Extra-Embedding-Calls je Request), DM billig
      (+~250 ms). **Entscheidung: R3.1 ist vorerst Produktiv-Stand** —
      die `.env` wurde auf den R3.1-Exact-Stand gesetzt (Tuning `56a1897e`,
      DM-Gewichte 0, kein laya-Call); Gründe in der R4.1-Run-Card bzw.
      unter der Bestands-Tabelle in [Eval-Runs](eval-runs.md). Beim
      nächsten Tuning-/Eval-Lauf vorher MINOR-Bump auf 0.3.1. Offen als
      Nacharbeit: die drei vor dem Looper-Fix gelaufenen Arme
      (Runs `ac547f78`/`7298ea87`/`02cc28d7`) in der Run-DB noch auf
      `status='running'` → nachträglich auf `done` setzen.

- [ ] **Feature-Konzept Intent-Regex vs. Centroid-Facetten** — ob/von wann
      ein Konzept das andere ersetzt; nur relevant, wenn R7.1 als
      Sieger-Setup steht und die Latenz-/Wartungsfrage neu aufgeht
      (Details: [Eval-Runs](eval-runs.md), R7.1-Karte).

## 2. Offene Auswertungen

- [ ] B.I.-Bericht/Schulungsfolien aktualisieren — Zahlen liegen vor
      (R3.0 0.9321, R3.1 0.9363, R7.0 0.9363, R8 0.9340, **R9 0.9497**;
      DM entwertet). Achtung: R9 auf neuem Golden-Set (162 Cases) — nur als
      Richtwert gegen die alten Läufe nennen.

## 3. Roadmap

### 3.0 Pipeline-Verbesserungen (nach Sieger-Setup)

Ideen aus der Diskussion, bewusst zurückgestellt, bis die Run-Reihe
abgeschlossen und ein Sieger-Setup festgezurrt ist. Jede Änderung an
Retrieval/Reranking ist ein eigener Eval-Strang mit Cache-Hard-Signal.

- [ ] **BM25 / hybrides Retrieval** — sparse Ergänzung (oder Fusion, z. B.
      RRF) zum dichten Chroma-Retrieval; Ziel: die Rest-FN der
      `grenzfall_stichwoerter`-Kategorie abholen, die im dichten Score
      untergehen. Braucht: BM25-Index über die KB (Aufbau parallel zum
      Chroma-Rebuild), Tuning-Gruppe für den Fusionsanteil, KPI-Vergleich
      gegen den Inkumbenten. **R9 (04.12.) hat die Fallauswahl geschärft**:
      das BM25-Signal ist vor allem als *Reranker-Feature* wirksam —
      Rettungsbilanz 2/11 gerettete Chroma-Fehl-Tops, und Score-Verteilungen
      von Paraphrasen (annehmen) und Fallen (ablehnen) überlappen
      (0.61–1.08 vs. 0.49–0.88), sodass für das Gate keine Trenn-Schwelle
      existiert. Details: [Eval-Runs](eval-runs.md), R9-Karte.
- [ ] **KB-Feinarbeit: 42/21/30-Cluster** — Keyword-Schärfung im
      Anträge/Formulare/Vorlagen-Cluster; R9-Rettungsbilanz: 4 der 9 nicht
      geretteten Fälle betreffen genau diesen Cluster (21/30 verdrängen 42).
      Kleinster Einzelaufwand mit größtem Case-Hebel; danach ggf. Folge-Lauf.
      (Nicht die Production-KB — Golden-Set-Fragen sind thematisch getrennt;
      höchstens Keyword-Schärfung als Feinarbeit.)
- [ ] **Quick-Pfad-Historie als Query-Expansion** — letzte User-Frage vor
      dem Embedding anhängen (kein LLM-Call); Quick-Pfad ist bewusst
      historielos (`QuickChatService` hat kein Repository). Eigener
      Eval-Strang mit Cache-Hard-Signal, lohnt erst bei beobachteten
      Folgefragen (Text heute unter §5, Konversationshistorie).
- [ ] Weitere Kandidaten (Ranking-Reihenfolge noch offen):
      Query-Rewriting/HyDE vor dem Retrieval, Cross-Encoder als
      Reranker-Ersatz (Latenz prüfen), Mehrdeutigkeits-Retrieval
      (Top-K-Diversität statt reiner Score-Sortierung).

### 3.1 Codebase-Review

- [ ] **Codebase-Review** — DRY/YAGNI/Namenskonventionen, „test behaviour
      not implementation". (Der frühere Kandidat `app/dependencies/chat.py`
      mit totem AnswerabilityGate ist mit dem Kontext-Gate-Einbau im
      Archiv vom 04.12. erledigt.) Die Frage Intent-Regex vs. Centroid-Facetten
      ist als Punkt in §1 gelistet.

### 3.2 Golden-Dataset automatisch erzeugen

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

### 3.3 Demo-Deployment

- [ ] **Fortschrittsbalken im Setup** — die länger laufenden Teile der
      Setup-Skripte (pip install, FAQ-Indexierung, eigener Eval-Lauf,
      Modell-Downloads) zeigen bisher nur Textausgabe; einen
      Fortschritts-/Statusbalken ergänzen (wo die Quelle keinen liefert,
      mindestens Spinnder/„läuft noch“-Markierung mit bislang verstrichener
      Zeit). Gilt für windows/setup.ps1 und linux/setup.sh.
- [ ] **Build-SeedDb: Loadtest-CSVs landen im Repo** — der Looper schreibt
      die Profiler-CSVs nach `eval/output/Loadtest` (fix, kein Env-Override);
      bei Seed-Builds mit `-WithLoadtest` landen sie damit im Development-
      Verzeichnis. Harmlos (Run-Daten stehen in der Seed-DB), ggf.
      `EVAL_OUTPUT`-Override nachrüsten. Ein echtes Re-Factoring: beim
      nächsten Seed-Built prüfen, ob der config_hash des Seed-Laufs zur
      Paket-.env passt (Referenz-Konfig ist `.env.example` — sollte stimmen,
      aber beim ersten echten Lauf verifizieren).
- [ ] Packaged-Seed-DB aktuell halten: Seed-Lauf (R3.1-Konfig auf der
      Demo-KB) bei jedem Paket-Bau neu erzeugen, damit Dashboard-Startwert
      und Code-Stand synchron bleiben. (Stand 04.12.: die vorhandene
      Seed-DB ist auf dem gewollten Stand — ursprüngliche Quelldatei,
      Sicherheitsfilter aktiv. Neu bauen jetzt über
      `deployment/scripts/Build-SeedDb.ps1` bzw. `build-seed-db.sh`:
      Parameter für Quelldatei, Golden-Set, Loadtest-Workload, Profil +
      `-ConfigFile` (Default `.env.example`) — Ergebnis landet als
      `runs.db.candidate`, die bestehende Seed-DB wird nicht angefasst.)

---

## 4. Rein Externes — Abschluss-Phase nach Go

Alles hier ist code-seitig vorbereitet und getestet; es bleibt nur die
externe Einrichtung (IT/Tenant/Hosting) plus Konfiguration in der `.env`.
Reihenfolge unten = sinnvolle Abarbeitung: Proxy zuerst (Auth und Teams
laufen danach über https), dann Auth, dann Teams. **Keiner dieser Schritte
braucht Code-Änderungen — nur Setup + `.env`.** Nach jedem Schritt der
dazugehörige Live-Test gegen die laufende Produktiv-Umgebung.

- [ ] **1. Hosting + Reverse Proxy mit HTTPS** — Hosting steht fest: lokal
      (Firmenserver, kein Cloud-Hosting; bare metal oder Container — mit IT
      klären, Fließtext in `docs/teams-anbindung-plan.md`, Phase D.1).
      IT: Server bereitstellen (dort auch Ollama), Reverse Proxy davor,
      App nur vom Proxy erreichbar (Bind `127.0.0.1` oder Firewall).
      `.env`: `TRUST_PROXY_HEADERS=True`, `ENFORCE_HTTPS=True`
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
      beantragen: Azure Bot Service als Kanal — das ist kein Cloud-Hosting
      des Services, sondern der Weg nach Teams —, App-ID/Secret bzw.
      Managed Identity, Teams-Kanal aktivieren; Messaging-Endpoint zeigt
      auf den lokalen Server aus Schritt 1). `.env`: `TEAMS_BOT_AUTH=required`
      + `TEAMS_MICROSOFT_APP_ID`; Rollen-Mapping `from.aadObjectId` →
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
planen (wo nötig als eigener Eval-Strang, siehe §3.0).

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
      - Quick-Pfad bleibt bewusst historielos (`QuickChatService` hat gar
        kein Repository); eine Historie als Query-Expansion dort ist als
        Roadmap-Punkt unter §3.0 gelistet (eigener Eval-Strang mit
        Cache-Hard-Signal, lohnt erst bei beobachteten Folgefragen)
      - Re-Check gespeicherter Historien-Nachrichten beim Lesen ist NICHT
        nötig (Invarianten: Inhalte sind either vorm Schreiben durch den
        Query-Vorfilter gegangen oder app-generiert); Re-Check nur, wenn
        künftig Inhalte aus anderen Quellen ins Repository kommen
      - Fix (04.12.): `truncate(max_turns=0)` war ein No-Op
        (`messages[-0:]` = ganze Liste) — die Historie wuchs bei
        `NUMBER_OF_TURNS=0` unbegrenzt im RAM und floss komplett in den
        generativen Prompt; jetzt wird bei 0 die Historie verworfen
      - Live-Test danach: bestehende Fake-Kanal-E2E erweitern + Teams-Playground
      - Datenschutz-Abstimmung (Beauftragte/r) VOR der Umsetzung
- [ ] **Datei-/Anhangs-Transport über Teams** — nur bei benanntem
      Anwendungsfall (aktuelle Antworten passen in Adaptive Cards, einfache
      FAQ); sonst kein Bedarf (Plan: `docs/teams-anbindung-plan.md`,
      Offene Punkte).
- [ ] **Operating-Point-Toleranz** — Produkt-/Datenschutz-Abwägung: am
      R9-Arbeitspunkt werden 17 Paraphrasen zugunsten von 0 falschen
      Antworten abgelehnt. Die Frontier erlaubt großzügigere Punkte
      (z. B. tp 127 bei 5 fp + 2 wrong). Entscheidung, wie viele Fehlant-
      werten zugunsten höherer Abdeckung akzeptabel sind — hängt am
      Einsatzkontext (Teams-Breitenwirksamkeit vs. Vertrauen in Antworten).

---

## Archiv / erledigt

### 04.12.2026

- [x] **Deployment-Anleitung + Seed-Build-Skripte** — neue
      `docs/deployment-anleitung.md` (Paketbau, Installation, Update,
      Seed-Neubau, Pfade, deployment-nahe Tests), Querverweise aus
      `entwicklung-und-tests.md` und `anleitung-it-betrieb.md`. Neu
      `deployment/scripts/build-seed-db.sh` als Bash-Pendant zu
      `Build-SeedDb.ps1` (Dry-Runs + Exists-Guard verifiziert);
      `LOADTEST_WORKLOAD_FILE`-Override im request_looper verifiziert.

- [x] **Demo-Deployment: Update statt Neuinstallation** — das Paket
      liefert die Seed-Run-DB als `eval/output/runs.seed.db` (nicht mehr
      als `runs.db`): Entpacken über eine bestehende Installation erhält
      die lokale Lauf-Historie, das Setup übernimmt den Seed nur bei
      fehlender DB. Neu `deployment/tools/install_state.py` (vom Packager
      in den Paket-Root kopiert, von beiden Setup-Skripten ausgeführt):
      prüft das Run-DB-Schema (älter → automatische idempotente Migration
      beim Öffnen; NEUER → Abbruch, Downgrade nicht unterstützt) und den
      Chroma-Stand (`faq_source_fingerprint` gegen die aktuelle
      FAQ-Quelle; Abweichung → Hinweis auf inkrementellen Import).
      Kein pauschaler Rebuild mehr. Ein detailierender Befund: Chroma
      meldet `hnsw:space` über `collection.metadata` nicht zurück — der
      Space-Check ist daher bewusst nur ein Signal bei explizit
      abweichendem Wert; Modell-/Space-Wechsel laufen konventionsmäßig
      über den Collection-Namen. Tests: `test_install_state.py` (9),
      Smoke gegen Repo-Layout (exit 0, Fingerprint-Match).
      Doku: Demo-README (Abschnitt „Update statt Neuinstallation").

- [x] **Run-DB Schema 4 + Looper-Readback-Fix**: `loadtest_requests` um
      `case_id`, `endpoint`, `error_type` erweitert (Schema-Bump 3 → 4,
      idempotente ALTER-Migration; Design-Notiz §18 in
      [Eval-Run-DB-Design](eval-run-db-design.md)) — Basis für
      per-Case-Latenzanalysen aus der DB. Begleit-Fix:
      `request_looper.main()` las die Profiler-CSV unter dem fixen Namen
      (`load-test-quick.csv`) zurück, während der Looper seit 12.11. mit
      Run-ID im Dateinamen schreibt → seitdem landeten keine
      Loadtest-Zeilen in der DB und Runs blieben auf `status='running'`.
      Jetzt wird der tatsächliche Dateiname (`stem-<run_id>.csv`, je
      Thread-Stufe eine eigene Datei) nachgelesen; zusätzlich trägt der
      Loadtest-Run `runs.description` (Arm-Beschreibung aus
      `--note`/`EVAL_DESCRIPTION`). Tests: `test_run_db.py` 21 grün
      (inkl. neuer Schema-4-Test). Die Latenzmatrix-Arme vor dem Fix
      (BASELINE, R3.1) sind CSV-basiert — kein Re-Run nötig, die CSVs
      enthalten alles.

- [x] **Reranker + ContextGate im generativen Pfad implementiert** (Plan
      s. R9-Karten-Umfeld; umgesetzt am 04.12.):
      - `app/quality/answerability/context_gate.py` — `ContextGate.
        evaluate_context(...)`: Hart-Reject-Floor (`min_score`, Top < Floor
        → leerer Kontext, Reason `score_below_floor`) + Relevanz-Fenster
        (`min_score_gap` trimmt den Schwanz, Ambiguität bleibt bewusst im
        Kontext); Resultat `ContextDecision` mit getrimmter Kandidatenliste.
      - `RagService.retrieve()`: Reranker (Feature-Set identisch
        Quick-Pfad) + ContextGate; `RagContext.context_decision` trägt die
        Gate-Entscheid; `standard_fallback`-Property.
      - `app/dependencies/chat.py`: Reranker jetzt über
        `build_rerank_features()` (identisch Quick-Pfad, im Live-Betrieb
        nur aktive DM-Prompts), ContextGate verdrahtet — der alte tote
        Altstand (Reranker ohne DM, `answerability_gate=None`) ist weg.
      - `ChatService.ask/stream_answer`: leerer Kontext (Hart-Reject) →
        direkter `standard_fallback`, kein LLM-Call, Fallback als
        Assistant-Turn persistiert (Stream: Fallback als einzelner Chunk).
      - Settings `RAG_CHAT_MIN_SCORE`/`RAG_CHAT_MIN_GAP` (`None` =
        Rückfall auf Quick-Pfad-Schwellwerte), `.env.example` ergänzt.
        Honesty-Anweisung stand bereits im System-Prompt
        (`app/prompts/steps/system_prompt.py`) — kein Schritt nötig.
      - Tests: `tests/Unit/test_context_gate.py` (5), retrieve-Semantik in
        `test_rag_service.py` (Trimm/Ambiguität/Floor), Fallback-Pfade in
        `test_chat_service.py` (ask + stream); Unit-Suite 294 grün.
      - Doku: `docs/konfiguration.md` (Abschnitt „Gate des generativen
        Pfads"), Scope-Notiz in `docs/evaluation.md` (generativer Pfad
        inkl. `RAG_CHAT_*`-Thresholds nicht getunt/evaluiert — bewusst
        KEIN Todo, muss vor Produktivgang erfolgen).
      - Offen: `app_version`-Bump in der `.env` vor dem nächsten
        Tuning-/Eval-Lauf (Konvention, Verhaltensänderung).

- [x] **R9 — Quelle v3 + Golden v2** durchgeführt und ausgewertet:
      best_f05 0.9535, robuste Empfehlung f05_at_recommendation 0.9497
      (neuer Bestwert; Golden-Set-Wechsel → R7.0/R8-Vergleich nur Richtwert).
      Auswertung mit Rettungsbilanz (2/11 gerettet), Cluster-Diagnose
      (4/9 = 42/21/30), Score-Überlappungs-These und Frontier in der
      R9-Karte in [Eval-Runs](eval-runs.md). Konsequenzen verankert:
      BM25-Strang (§3.0), 42er-Cluster-Keywords (§3.0), Operating-Point-
      Entscheidung (§5).
- [x] **Fehlerkategorien-Benennung geschärft** (Dashboard + KPI-Print):
      „Retrieval" = Chroma-Top-1 falsch & nicht gerettet, „Reranker" =
      Chroma-Top-1 richtig & verschlechtert, „Gate" = richtiger Entry auf
      Platz 1 aber abgelehnt. JSON-Keys unverändert (Historie-kompatibel).
- [x] **truncate(0)-Fix** (siehe separate Commit-Historie): RAM-Historie
      wuchs bei `NUMBER_OF_TURNS=0` unbegrenzt und floss in den Prompt.

- [x] **Reverse-Proxy-/HTTPS-Plumbing vorbereitet** (`70ada9e`):
      `app/middleware/proxy.py` (`TRUST_PROXY_HEADERS` übernimmt
      X-Forwarded-Proto/-For; `ENFORCE_HTTPS` = 301-Redirect + Secure-Cookie
      + HSTS), verdrahtet in `app/main.py`; 12 Unit-Tests, Live-Tests
      vorbereitet. Doku: `docs/konfiguration.md` (Reverse Proxy / HTTPS).
- [x] **todo.md umgebaut**: §4 (rein externes nach Go) + §5 (Entscheidungen)
      ergänzt, erledigte Punkte ins Archiv verschoben.
- [x] **R9-Restart** (siehe §1) — der am 03.12. abgebrochene Lauf läuft
      mit dokumentiertem Kommando durch.

### 03.12.2026

- [x] **Security-Paket** (`65af95c`): Query-Vorfilter `app/security/query_filter.py`
      (harte Blocks leer/Steuerzeichen/zu lang, Soft-Flag `prompt_signature`
      per Injection-Regexes, 400 mit Reason-Codes; DM-Ausgabe war schon
      Label-Only); `QUERY_LOGGING=off|suspicious|on` über
      `app/security/query_logging.py` (default off); Fixed-Window-Rate-Limits
      pro Identity/Teams-Absender (`app/security/rate_limit.py`,
      `RATE_LIMIT_PORTAL_PER_MIN`/`RATE_LIMIT_TEAMS_PER_MIN`). Verdrahtet in
      Portal-Chat und Teams-Eingang; doppelter Health-Check entfernt (Audit),
      `ENABLE_OPENAPI_DOCS=false` blendet `/docs`/`/redoc`/`/openapi.json`
      aus. Tests: `tests/Unit/test_query_security.py` (17).
- [x] **Secrets-Review verifiziert**: `.env` gitignored, nur `.env.example`
      mit leeren Secret-Werten getrackt; Demo-Paket kopiert ausschließlich
      `.env.example` (New-DemoPackage liest die lokale `.env` nur für
      `FAQ_INPUT_FILE`). Rest ist Betriebsdiziplin beim Deploy.
- [x] **Health-Check v2**: Cosine-Raum passend zum Produktiv-Index,
      gespeicherte Vektoren statt Neu-Embeddings, drei neue WARN-Prüfungen
      (Frage-Cluster, Fragetyp-Mix, Keyword-Hygiene), Report-Cache über
      Fingerprints; Tests 17 grün. Doku: `docs/faq-pflege-anleitung.md`
      (4.5–4.7), `docs/evaluation.md`.
- [x] **R8 — KB-Revision evaluiert** (auf `test6-cosine-rev`, R3.1-Config):
      f05_at_recommendation 0.9340 vs. R7.0 0.9363 — keine Verbesserung,
      KB-Überarbeitung allein zieht die Rest-FN nicht. Konsequenz: Quelle v3
      + Golden v2 (R9). Details in [Eval-Runs](eval-runs.md).
- [x] **Demo-Deployment umgebaut**: Skripte nach `deployment/`
      (windows/linux je Paar), `New-DemoPackage.ps1` mit Target-Wahl,
      Bash-Pendant `Build-DemoPackage.sh`; Seed-Run-DB im Paket statt JSON;
      `.gitattributes` `*.ps1 text eol=crlf`; OLLAMA_MODEL zurück in
      `.env.example`.
- [x] **`docs/eval-runs.md` lesbar gemacht**: Run-Cards statt chronologischem
      Anhang; R8 verdichtet, R9 als Planungs-Karte.
- [x] **`/admin/eval/production` 404 im Demo-Paket behoben**: zwei Bugs in
      `_weights_match` (app/services/eval_runs_service.py) —
      Centroid-Facetten-Gewichte namenbasiert vergleichen, inaktive Features
      als gleich behandeln. Verifiziert gegen Seed-Run `3fdc2e09`; Pakete
      neu gebaut (`dist/FAQ-Bot-demo-5-*`).
- [x] **Teams Phase C ohne Tenant abgeschlossen** (`6492a23`, `a1874fb`):
      `TEAMS_ASYNC_REPLY` + `TEAMS_LOADING_CARD` — Platzhalter-Karte wird per
      PUT durch die Antwort-Karte ersetzt (Fallback neue Nachricht);
      Token-Auth-Skelett (`TEAMS_BOT_AUTH`, `app/teams/auth.py`, Validator
      gegen Bot-Framework-JWKS), Query-Vorfilter am Eingang, Welcome/Typing;
      Fake-Kanal-E2E (`tests/Integration/test_teams_fake_channel.py`). Der
      Rest von Phase C (echtes proaktives Messaging) ist an Phase D (§4.3)
      gekoppelt. Teamplan-Phasen A (`b6df5e3`: Protokollschicht + Playground,
      beide Delivery-Modes verifiziert) und B (`967c665`: Adaptive Cards mit
      Quellen) ebenfalls abgeschlossen; Testrecherche entschieden:
      m365agentsplayground statt Emulator/Agents Toolkit.

### 02.12.2026

- [x] **`CENTROID_DM_FALLBACK=True` praktisch getestet** (R4.2): entwertet —
      f05_at_recommendation 0.93625 ≈ R7.0/R3.1, nominaler best_f05 0.9412
      trägt nicht (Intent wird faktisch auf 0 gefahren). R4.3 (Jitter,
      anderer Seed) bestätigte R7.0 als seed-stabil. [Eval-Runs](eval-runs.md).
- [x] **R3.1 — Centroid-Gruppe frisch getunt**: f05 0.9363, einziger positiv
      getragener Einzelfaktor. [Eval-Runs](eval-runs.md).

### 26.11.2026

- [x] **Cosine-Umstellung + Instruktions-Retrieval + Eval-Harness**
      (`e9004dd`, `0758057`, `9cc9152`): Collections neu mit
      `hnsw:space: cosine` (`test6-cosine`), Qwen3-Query-Instruktion
      (nur Query-seitig), Eval-Harness mit Profil-Overlays und
      `--mode tuning/compare`. Cosine-Tuning: best_f05 0.9190 nominal →
      robuste Plateau-Stelle f05 0.9109, von der Quality-Eval exakt
      reproduziert.
- [x] **Evaluations-Run-DB** (`f39b320`, Design: `docs/eval-run-db-design.md`):
      `evaluation/run_db.py` (Runs, Detaildaten, Cache-Archiv, Incumbents),
      Schema 3 mit `inputs_hash` + DB-Restore, Tuner-Hook (Incumbent-Enqueue),
      Quality-/Loadtest-/Health-/KPI-Hooks, Tests `tests/Unit/test_run_db.py`
      (17). Restposten „erster realer Smoke" → erledigt mit R4.2/R7-Läufen.
- [x] **Geteilter Cache für Tuning und Evaluation** über
      `evaluation/eval_lib.py` (Golden-Loading, Service-Assemblierung,
      Case-Cache, Rekonstruktion); harte Invalidierungssignale, reine
      Gewichtsänderungen werden aus gecachten Raw-Scores nachgerechnet.
- [x] **Anderes Embedding-Modell getestet**: `qwen3-embedding:latest` (0.6b),
      F0.5 0.9255, Precision 98.9 % — Restfehler am Gate, nicht am Retrieval;
      Tuner sucht seither mit festem Inkumbent-Enqueue + multivariatem TPE.
- [x] **calculate_kpis-Fixes**: Retrieve Potentials aus dem Results-CSV
      statt nomic-Konstanten (98.31 %/100 % verifiziert); Results-Auswahl
      zeitsortiert statt lexikographisch.
- [x] **Dokumentation heben**: `docs/konfiguration.md` (Cosine-Skala,
      Embedding-Modell/-Instruktion, Zentroiden, DB_PATH), `docs/evaluation.md`
      (Eval-Harness, Tuning-Phasen inkl. best_f05 vs. f05_at_recommendation).

### 01.12. / 19.11.2026 (und früher — Auswahl)

- [x] **Anwendungs-Anleitungen** (01.12., rollenbasiert):
      `docs/faq-pflege-anleitung.md`, `docs/anleitung-it-betrieb.md`,
      `docs/anleitung-qualitaet.md`.
- [x] **DM-Ersatz-Experimente** (19.11.): DM=0 mit/ohne Zentroid-DM-Fallback
      unter Baseline (F0.5 0.901/0.859 vs. 0.907) — `.env` zurück auf DM;
      Anleitung `docs/konfiguration-ohne-decision-model.md`.
      Zentroid-DM-Fallback seither EIN Request für alle unsicheren Facetten.
- [x] Zentroid-Klassifikation (Store, Cascade-Classifier, Match-Feature,
      Factory); DB-Update + Zentroid-Rebuild verdrahtet; Feature-Factory
      (`app/quality/ranking/feature_factory`, 4 Duplikate entfernt);
      centroid-aware Tuning mit konfigurierbaren Gruppen (`tuning_config.yaml`);
      persistenter Tuning-Cache (+ Sampler-Seed, Weights-Snapshot);
      Output-Unterordner; Fortschrittsbalken in `evaluate_rag`; heuristischer
      Sondierlauf (106/138 — bestätigte den Bedarf für Centroid-Tuning).
