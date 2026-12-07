# Eval-Runs — Planung & aktuelle Läufe

Stand: 2026-12-03 · Basis: qwen3-embedding (Cosine, normalisiert), DE-Prompts,
Collection `test6-cosine` (alte KB) bzw. `test6-cosine-rev` (überarbeitete KB,
R8). Verlauf und Details der abgeschlossenen Serie R1–R7:
[eval-runs-historie.md](eval-runs-historie.md).

Jeder Lauf steht als Karte mit **Ziel / Setup / Konfiguration / Status /
Ergebnis**. Abgeschlossene Läufe wandern in die Ergebnis-Tabellen bzw. die
Historie und werden hier nur noch als Einzeiler geführt.

---

## Bestand (alte KB, 138 Golden-Cases)

| Lauf | Faktoren | f05_at_rec | tp | fp | wrong | fn | Fazit |
|---|---|---|---|---|---|---|---|
| R3.0 | — (Stripped-Baseline) | 0.9298 | 107 | 7 | 0 | 11 | Referenz |
| R3.2 | DM (laya) | 0.9158 | 100 | 7 | 0 | 18 | laya trägt nichts |
| R3.2m | DM (multilingual, feingetunt) | 0.895 | — | — | — | — | DM entwertet (kaufte Präzision mit Coverage) |
| R3.1 | Zentroiden | 0.9363 | 97 | 3 | 0 | 21 | einziger positiv getragener Einzelfaktor |
| R1.1s | Einzel-Instruktion EN/DE | 0.9298 | 106 | 7 | 0 | 12 | neutral; EN/DE bit-identisch |
| R7.0 | Aspekt-Instruktions-Features | 0.9363 | 100 | 4 | 0 | 18 | ersetzt laya komplett |
| R7.1 | Instruktions-Features + Zentroiden | 0.9291 | 97 | 4 | 0 | 21 | kein Mehrwert über Einzelfaktoren |
| R4.2 | Zentroiden + DM-Fallback | 0.9363 (best 0.9412 nominal) | 94 | 2 | 0 | 24 | entwertet; fp-Bestwert durch Fallback |

**Kandidaten fürs Produktiv-Setup: R7.0 und R3.1** (beide f05 0.9363; R7.0:
fp 4, keine DM-Kosten; R3.1: fp 3, kein laya-Call). **DM/laya ist entwertet**
(alle DM-Arme unter Baseline). R4.3 bestätigte seed-Stabilität, R5.1 ist
getilgt (Thresholds kommen aus dem Tuning-Finalize).

**Entscheidung (04.12.): R3.1 ist vorerst der Gewinner** — und steht so in
der `.env` (Tuning `56a1897e`, inkl. `DECISION_MODEL_WEIGHTS=[0,0,0,0]`).
Gründe:

- **Qualität gleichauf mit dem besten Arm**: R3.1 = R7.0 = 0.9363 auf dem
  alten Golden-Set; kein anderes Setup trägt messbar mehr.
- **Latenz-Dominanz** (R4.1-Matrix): R3.1 läuft bei ~1,0 s Median —
  Zentroiden sind latenzfrei, während R7.0/R7.1 für denselben f05-Wert
  ~10 s Median / ~15 s p95 zahlen (4 Extra-Query-Embeddings je Request).
- **fp 3 statt 4** gegen R7.0 bei identischer Coverage.
- **DM entwertet**: alle DM-Arme unter Baseline — der DM-Call kauft nichts
  und kostet ~250 ms; deshalb bewusst 0-Gewichte (kein laya-Call).
- R7.x bleibt nicht tot: die Instruktions-Features könnten nach KB-Fein-
  arbeit oder auf anderem Dataset wieder differenzieren; und die
  **R9-Recommendation (f05_at_rec 0.9497, ebenfalls DM=0)** löst R3.1 ab,
  sobald die Produktiv-Quelle auf v3 umgestellt wird — ihre Thresholds
  passen nur zur v3-Collection, daher laufen wir bis dahin bewusst auf
  R3.1.

### Offene Fragestellung: fp=0 / wrong=0

Für einen FAQ-Bot wiegen FP/wrong schwerer als FN; als hartes Ziel (fp=0,
wrong=0) bräuchte es ein geändertes Tuning-Objective. Offline-Sweep auf den
vorhandenen Caches (analytische Gate-Sweep, alle Threshold-Paare):

| Setup | offizieller Punkt | bester fp=0&wrong=0-Punkt | Kosten |
|---|---|---|---|
| R3.1 | tp97, fp3, f05 0.9363 | tp56, fn62, f05 0.819 | −41 tp |
| R7.0 | tp100, fp4, f05 0.9363 | tp62, fn56, f05 0.847 | −38 tp |
| R4.2 (Trial-960) | tp94, fp2, f05 0.9363 | tp65, fn53, f05 0.860 | −29 tp |

wrong=0 gilt an allen offiziellen Punkten bereits. fp=0 per Threshold allein
kostet die halbe Coverage — nötig wäre ein **constrained Re-Tuning**
(tp max unter fp=0/wrong=0) pro Arm, ggf. kombiniert mit einer KB-Revision.
Vorbehalte: nur 20 Unanswerables im Golden-Set (statistisch dünn);
Golden-Staleness kann FPs erklären, aber nicht rechtfertigen (siehe R8).

---

## Abgeschlossene Läufe der aktuellen Serie

### R8 — KB-Revision (Collection `test6-cosine-rev`) — ABGESCHLOSSEN

- **Ziel**: messen, was die überarbeitete Quelldatei (64 Entries: 34
  Antworten geschärft, 15 ehemals leere gefüllt, 5 Fragen umformuliert) auf
  demselben Golden-Set bringt. KB-Qualitätsmessung, kein Config-Vergleich.
- **Setup**: R3.1-Arm, frisch getunt (5000 Trials); Env-Overrides
  (`CHROMA_COLLECTION=test6-cosine-rev`, `DB_PATH=../data/chroma-rev`),
  Update via `POST /admin/update-db`, Haupt-Cache/-Collection unangetastet.
- **Ergebnis**: Tuning `92138d44` (best_f05 0.9387, Plateau-Empfehlung
  **f05_at_rec 0.9340**, tp 99 / fp 4 / fn 19 / wrong 0), Quality `55a2d77f`
  (0.9340 reproduziert, Precision 96.1 %), Health-Check der Rev-Collection
  PASS (64/64 Selbst-Retrieval, keine Duplikat-Paare).
- **Fazit**: **kein Fortschritt** gegen R7.0 (0.9363; −1 tp, fp gleich).
  6 Alt-Probleme behoben, aber 12 Gate-FNs trotz korrektem Retrieval — der
  Tuner kaufte die Rev-KB-Raw-Scores mit ~0.12 höherem Threshold
  (RAG_MIN_SCORE 0.873 statt 0.750, GAP 0.019). Der Urlaubs-/Formular-Cluster
  (21/23/24/42/43/47) bleibt verwoben: 7 wrong-entry-Fälle (andere
  Verteilung); #136/#137 NEU falsch — die Umformulierung von 42 hat die
  Verwirrung verlagert. **Solange die Quasi-Duplikate im Cluster stehen,
  holt auch das Tuning nichts raus** → Quelle v3 mit Merge-/Split-Liste
  (R9), Golden-Set-Anpassung parallel (R6).
- Details zu Erwartungs-Flips und Blind spots: Session-Analysen 03.12.,
  zusammengefasst in `docs/todo.md` (Quelle v3 + Golden v2).

---

## Aktive & geplante Läufe

### R9 — Quelle v3 + Golden v2 (neue Collection, nach CSV-Review)

- **Ziel**: zweite KB-Revision mit Cluster-Bearbeitung statt Einzelfixen —
  Merges 21+24a+43+47a / 23+47b, Split 24b (Wer unterschreibt) und 53a/53b
  (Wann/Wer Pausen), 13 ohne `pause`-KW, 30 geschärft, Keyword-Fixes; dazu
  Golden v2 (158 Cases) mit Remaps und Coverage-Cases für die neu
  getrennten/pflenzen Entries.
- **Setup**: Server mit neuer Collection starten → Update → ID-Mapping-Check
  (Mapping-Korrektheit, nicht nur Existenz) → Tuning + Quality-Eval im
  Hintergrund.
- **Konfiguration**: R3.1-Konfig als Basis (beste Latenz; R4.2-Fallback nur
  falls nötig). Golden v2 lässt die Vergleichsbasis nicht zu — Ergebnis-
  vergleich nur gegen R8 auf derselben Golden-Basis bzw. absolut (fp/wrong).
- **Status: Ergebnis vorliegend (04.12.)** — Tuning (5000 Trials, Cache-Rebuild
  162 Cases) + Quality-Eval durchgelaufen:

  **Kopfzahlen**: best_f05 **0.9535** (Trial 492; nominal 119/0/29/0 —
  tp/fp/fn/wrong), robuste Empfehlung **f05_at_recommendation 0.9497**
  (Plateau-Mitte, Jitter worst case 0.9416; nominal 117/0/31/0) — gegenüber
  R7.0/R3.1 (0.9363) und R8 (0.9340) der klar beste Stand. Achtung: anderes
  Golden-Set (162 vs. 138 Cases) → Vergleich zu R7.0/R8 nur als Richtwert.
  Quality-Eval auf dem Golden-Set: Reranker F0.5 0.929 (Chroma 0.920),
  Margin-Separation +0.033.

  **Fehler-Attribution (37 Fehler; Semantik = erste versagende Stufe in
  Retrieval → Reranker → Gate)**: 13 × „Chroma-Top-1 falsch, Reranker hat
  nicht gerettet", 1 × „vom Reranker verschlechtert", 23 × „vom Gate
  abgelehnt". Der Gate ist mit 62 % die dominante Fehlerquelle — aber das
  ist kein Threshold-Problem (siehe unten), sondern Score-Trennung.

  **Rettungsbilanz Reranker**: Chroma hatte bei 11 answerable Cases den
  falschen Top-1 → Reranker hat **2 gerettet, 9 nicht, 0 verschlechtert**.
  In 7 der 9 wurde gar nicht umsortiert (Reranker-Top = Chroma-Top): die
  Feature-Deltas (Intent/Keyword/Zentroid) reichen nie gegen den Basis-Score.
  Cluster-Diagnose: **4 der 9 sind Entry 42 vs. 21/30** (Anträge/Formulare/
  Vorlagen-Cluster) — ein KB-Keyword-Fix in diesem Cluster hätte den größten
  Einzelnutzen. Die restlichen 5 sind Paraphrasen ohne lexikalische
  Überlappung (Empfang 38/40, Pausenzeiten 53/66, Leitbild 55/60, Logbuch
  61/62, Kantine 6/13) — für die sind die vorhandenen Features strukturell
  blind.

  **Score-Trennung (warum der Gate nicht schuld ist)**: Top-Score-Verteilungen
  überlappen massiv — Paraphrasen 0.61–1.08 vs. Fallen (fast_treffer +
  negativ, sollen abgelehnt werden) 0.49–0.88. Am Arbeitspunkt: 17/56
  Paraphrasen unter der Schwelle, 1/14 Fallen darüber. Kein Schwellwert kann
  beide Populationen trennen; Threshold-Sweep bestätigt die steile Frontier
  (saubere Region max. tp 119 bei fp=wrong=0; Gate ganz aus: tp 139, aber
  14 fp + 9 wrong, F0.5 fällt auf 0.87). `grenzfall_mehrdeutig` (soll positiv
  sein): 2/5 mit richtigem Entry auf Platz 1 aber Score unter Schwelle,
  3/5 falsch gerankt.

  **Konsequenzen**:
  - Schärfere Thresholds lohnen sich **nicht** — die saubere Region ist mit
    tp 119 ausgereizt; die Tuning-Empfehlung ist bewusst die konservative
    Plateau-Stelle.
  - Wirksamster Hebel für die Rest-FNs: **BM25/sparsames Signal als
    Reranker-Feature** (nicht nur als Retrieval-Ergänzung) — gibt dem
    Reranker einen Hebel, lexikalisch präzise Treffer zu befördern und
    trennt Paraphrase vs. Falle. → §2a-Strang, R9 schärft die Fallauswahl.
  - KB-Feinarbeit mit überproportionalem Hebel: Keyword-Schärfung im
    42/21/30-Cluster (dreh potentially 4 Cases).
  - Produktfrage (bewusst offen): am aktuellen Punkt bekommen 17 Paraphrasen
    den Fallback. Ein Punkt weiter rechts auf der Frontier (z. B. tp 127 bei
    5 fp + 2 wrong) wäre legitim, wenn „lieber häufiger antworten" gewollt
    ist — Abwägung, kein Bug.

### R4.1 — Loadtest-Matrix auf der Sieger-Config — ABGESCHLOSSEN (04.12.)

- **Ziel**: Latenzbilanz der Feature-Arme auf `/chat/quick` — was kostet
  der Qualitätsgewinn von R7.0/R7.1 an Antwortzeit?
- **Setup**: 5 Arme sequenziell im Hintergrund, je **220 Requests**
  (22 Workload-Cases × 10 Wiederholungen, Thread-Stufe 4):
  BASELINE (Profil `evaluation/profiles/BASELINE.env`, alle Gewichte 0),
  R3.1 (Zentroiden), R7.0 (Instruktions-Features), R7.1 (Instruktion ×
  Zentroiden), DM-aktiv (`.env`-Stand ≈ R3.1 + DM, Produktiv-Konfig).
  Version bewusst **0.3.0** (Quick-Pfad unverändert → Join mit den
  0.3.0-Quality-Runs). Arme 1–3 liefen vor dem Looper-Readback-Fix und
  sind CSV-basiert; Arme 4–5 landen zusätzlich je 220 Request-Zeilen in
  der Run-DB (Schema 4, `status='done'`). Generativ-Pfad bewusst nicht
  in der Matrix (erst mit 0.3.1).
- **Ergebnis** (Median / p95 / max je Arm, alle 200 OK):

  | Arm | Median | p95 | max |
  |---|---|---|---|
  | BASELINE | 1.060 ms | 1.996 ms | 2.834 ms |
  | R3.1 | 1.027 ms | 1.852 ms | 2.140 ms |
  | R7.0 | 9.844 ms | 14.525 ms | 1.381.177 ms* |
  | R7.1 | 10.370 ms | 15.846 ms | 18.325 ms |
  | DM-aktiv (.env-Stand) | 1.306 ms | 2.671 ms | 8.623 ms |

  \* Extrem-Ausreißer LOAD-006 (23 min, 200 OK, kein Fehler) — vermutlich
  Ollama-Reload/Systemstall während des Laufs; Median/p95 sind robust.

- **Lesart**:
  - **Zentroiden sind latenzfrei** (R3.1 ≈ Baseline, sogar minimal
    schneller im p95).
  - **Instruktions-Features sind der Latenz-Hebel**: R7.0/R7.1 kosten
    ~9–10 s Median / ~15 s p95 — die 4 zusätzlichen Query-Embedding-Calls
    je Request dominieren alles. Per-Case-Spread R7.1: 8,6–16,7 s Median
    (langsamste: LOAD-019/020/014 — lange Ausschreibungs-Fragen).
  - **DM ist billig**: der `.env`-Arm liegt bei ~1,3 s Median (+~250 ms
    gegen Baseline) — der Reranker-DM-Call mit laya:322m ist kein
    Latenzargument.
- **Fazit / Konsequenz**: Der Qualitätsstand der Produktiv-Konfiguration
  ist latenzmäßig komfortabel (R3.1, ~1,0 s Median; der fünfte Arm war
  noch der alte `.env`-Stand mit DM und lag bei ~1,3 s). R7.1 als
  Sieger-Setup qualitativ (f05 0,9363 auf alter KB) müsste ~10 s
  Median / ~16 s p95 kaufen — für Teams-Interaktivität Grenzwertig.
  Vor einem R7.x-Produktivgang entweder die Instruktions-Embeddings
  cachen (Frage-Formen wiederholen sich im Betrieb) oder die Feature-
  Anzahl reduzieren; beides wäre ein eigener Eval-Strang. → ist als
  Abwägung mit §3.0 (Pipeline-Verbesserungen) verknüpft.
- **Nacharbeit**: die drei Arme vor dem Fix stehen in der Run-DB noch
  auf `status='running'` (historischer Looper-Bug) → nachträglich auf
  `done` setzen (todo §1).

### R5.2 / R5.3 — Health-Check-Realtest & Fingerprint-Abgleich

- **Ziel**: Quelldatei mutieren (deterministischer Tippfehler + geänderte
  Antwort) → Fingerprint-Differenz + Bericht prüfen; Signatur vs.
  `latest_collection_fingerprint` in runs.db.
- **Setup**: modellunabhängig, jederzeit lauffähig.

### R6 — Golden-Set-Erweiterung

- **Ziel**: Frage-Mehrdeutigkeiten erweitern (großzügigere Grenzfälle) +
  Positive-Cases für die neu gefüllten/g trennten Entries.
- **Setup**: **erst nach allen Vergleichsläufen**; Golden-Rows sind ein Hard
  Signal und entwerten die Vergleichsbasis. Bei R9 ist die Erweiterung Teil
  des Golden-v2-Baus, nicht ein separater Lauf.

---

## Konventionen für jeden Run

1. Vorher: `.env`-Snapshot (Run-DB „settings"-Feld).
2. `--mode quality --profile <id>` → Vergleiche nur via `--mode compare [--tag <id>]`.
3. Keine zwei Qualitäts-Variablen gleichzeitig ändern (außer bewusst als Kombi-Run markiert).
4. **Pro-Variante-Tuning**: jede Variante kriegt ihr eigenes Tuning unter demselben Profil-Overlay wie ihr Eval; empfohlene Settings wandern in die Profil-Datei (nicht nach `.env`), inkl. `RAG_MIN_SCORE`/`_GAP` (11:11-Regel: Thresholds immer sofort ins Profil). Eval muss `f05_at_recommendation` reproduzieren.

## Metrik: F0.5 — FP/wrong wiegen schwerer als FN

Ein `wrong_entry` oder FP ist für Nutzer deutlich schlimmer als ein FN —
im FN-Fall greift der saubere Fallback, im FP-Fall wird aktiv Falsches
behauptet. F0.5 bildet das ab (Precision zählt 2×). Ein Metrik-Wechsel würde
alle Läufe unvergleichbar machen; fp+wrong werden zusätzlich **absolut** je
Arm verglichen (in compare sichtbar).

## Verfahren: invalide Tuning-Läufe entsorgen

Ein Tuning-Lauf ist invalide, wenn er unter falscher Effektiv-Konfiguration
lief. **Drei Stellen** räumen, sonst schleppen sich Resultate als
Enqueue-Anker in Folgeläufe:

1. Optuna-Study löschen (`study_name = inputs_hash<Suffix>`, storage = runs.db).
2. `tuning_runs`-Zeile löschen (key: `study_name`) — sonst nutzt `best_incumbent` best_f05/params als Anker.
3. `runs`-Zeile löschen (key: `run_id`) — sonst Geisterlauf in Compare/Audit.

## Cache: Gewichtsunabhängigkeit & Hard Signals

Der Eval-Cache speichert **Rohscores** und Match-States: reine
Gewichts-/Threshold-Änderungen werden aus dem Cache nachgerechnet; nur Hard
Signals erzwingen einen Neubau — Embedding-Modell, Chroma-Collection,
DM-Modell, Prompt-/Facetten-Deklaration, Floor/Margin, DM-Fallback,
Query-Instruktion, content_config-Digest, Zentroid-Stamp, Golden-Rows,
Schema. Fehlt die Cache-Datei, wird zuerst das DB-Archiv (`cache_builds` in
runs.db) nach einem passenden Build gefragt — ein fehlender Cache ist daher
kein Neubau-Grund, solange die Run-DB den Build archiviert hat.
