# Eval-Runs — Planung & aktuelle Läufe

Stand: 2026-12-03 · Basis: qwen3-embedding (Cosine, normalisiert), DE-Prompts,
Collection `test6-cosine` (alte KB) bzw. `test6-cosine-rev` (überarbeitete KB,
R8). Verlauf und Details der abgeschlossenen Serie R1–R7:
[eval-runs-historie.md](eval-runs-historie.md).

---

## Aktueller Beststand (alte KB)

- **R7.0 und R3.1: f05 0.9363** — die beiden Kandidaten fürs Produktiv-Setup:
  - **R7.0** (Aspekt-Instruktions-Features statt laya): fp 4, keine DM-Kosten
  - **R3.1** (nur Zentroiden): fp 3, kein laya-Call
- **DM/laya entwertet**: alle DM-Arme unter Baseline (R3.2 0.9158, R3.2m 0.895)
- **R4.2** (Zentroiden + DM-Fallback, multilingual): fp 2, aber
  f05_at_rec 0.9363 — kein F0.5-Gewinn, dafür der Extra-laya-Call.
  Finale Entscheidung fließt in die Latenz-Reihe (R4.1) ein; mit Basis-laya
  als Fallback wurde nie gemessen.
- **R4.3**: seed-stabil (TPE findet nichts Besseres); **R5.1** getilgt
  (Thresholds kommen aus dem Tuning-Finalize).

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
(tp max unter fp=0/wrong=0) pro Arm, ggf. kombiniert mit einer
KB-Revision Runde 2. Vorbehalte: nur 20 Unanswerables im Golden-Set
(statistisch dünn); Golden-Staleness kann FPs erklären, aber nicht
rechtfertigen (siehe R8).

---

## Ergebnis-Übersicht (alte KB, 138 Golden-Cases)

| Lauf | Faktoren | f05_at_rec | tp | fp | wrong | fn | Fazit |
|---|---|---|---|---|---|---|---|
| R3.0 | — (Stripped-Baseline) | 0.9298 | 107 | 7 | 0 | 11 | Referenz |
| R3.2 | DM (laya) | 0.9158 | 100 | 7 | 0 | 18 | laya trägt nichts |
| R3.2m | DM (multilingual, feingetunt) | 0.895 | — | — | — | — | DM entwertet (kaufte Präzision mit Coverage) |
| R3.1 | Zentroiden | 0.9363 | 97 | 3 | 0 | 21 | einziger positiv getragener Einzelfaktor |
| R1.1s-b | Einzel-Instruktion DE | 0.9298 | 106 | 7 | 0 | 12 | neutral |
| R1.1s | Einzel-Instruktion EN | 0.9298 | 106 | 7 | 0 | 12 | bit-identisch zu DE |
| R7.0 | Aspekt-Instruktions-Features | 0.9363 | 100 | 4 | 0 | 18 | ersetzt laya komplett |
| R7.1 | Instruktions-Features + Zentroiden | 0.9291 | 97 | 4 | 0 | 21 | kein Mehrwert über Einzelfaktoren |
| R4.2 | Zentroiden + DM-Fallback | 0.9363 (best 0.9412 nominal) | 94 | 2 | 0 | 24 | entwertet; fp-Bestwert durch Fallback |

---

## Aktive & geplante Läufe

### R8 — KB-Revision (Collection `test6-cosine-rev`)

**Ziel**: messen, was die überarbeitete Quelldatei
(`../data/DB-Input/Tabelle_Chatbotfragen_ueberarbeitet.csv`, 64 Entries:
34 Antworten geschärft, 15 ehemals leere gefüllt, 5 Fragen umformuliert)
auf demselben Golden-Set bringt. **KB-Qualitätsmessung, kein Config-Vergleich**
— die Serie R1–R7 bleibt Referenz auf der alten KB.

**Setup**: separater Server mit Env-Overrides (`CHROMA_COLLECTION=
test6-cosine-rev`, `DB_PATH=../data/chroma-rev`, `FAQ_INPUT_FILE=<
überarbeitete CSV>`); Update via `POST /admin/update-db` (64/64, Zentroiden
gebaut). Haupt-Cache/-Collection unangetastet.

**Konfiguration**: R3.1-Arm (Intent+Keyword+Zentroiden, frisch getunt,
5000 Trials) — Latenz-Grund. R4.2-Arm nur bei Bedarf nachziehen.

**Mapping-Check**: alle 48 Golden-Expected-IDs existieren, keine ID-Tauschs;
4 der 5 umformulierten Fragen sind Golden-referenziert (5, 24, 42, 53) —
können leichter werden.

**Erwartete Flips (Golden-Staleness)** — erklärbar, aber **nicht akzeptabel**;
jeder FP-Ausgang ist Arbeitsliste für die KB-Revision Runde 2 ODER eine
Golden-Umkandidierung, je nachdem, ob das Bot-Verhalten richtig war:

| Golden-Case | Kategorie | Konflikt |
|---|---|---|
| „Wie buche ich Urlaub?" | negativ | Entries 47/24 beantworten das nun — FP by design; falls Verhalten richtig: Umkandidierung auf 47 |
| „Wo finde ich Anträge und Formulare für Urlaub und Freistellungen?" | positiv, erw. 42 | neues Entry 47 deckt Antrag-Abgabe ab — wrong_entry-Risiko 42↔47 |
| „Welche Telefonnummer hat mein Fachanleiter?" | fast_treffer | Entry 37 hat jetzt Pointer-Antwort — Gate-Accept möglich |
| „Wann ist die Mittagspause in meinem Fachbereich genau?" | fast_treffer | Entry 53 Pointer-Antwort — gleicher Fall |

Grauzonen: Kurse parallel (28), Urlaub ohne Genehmigung / Freistellung ohne
Unterschrift (24/47), Kantine heute (50), Meeting-Raum EN (12).

**Blind spots**: die 15 gefüllten Entries sind im Golden-Set nicht
referenziert — der Revision-Nutzen ist nur über Nebenwirkungen sichtbar.
3–5 neue Positive-Cases gehören in die R6-Erweiterung (nach den
Vergleichsläufen, Hard-Signal).

**Interpretationsrahmen**: fp=0/wrong=0 bleibt hartes Ziel. Konkrete,
nicht-Stale FPs → KB-Revision Runde 2 mit der FP-Liste als Worklist, danach
constrained Re-Tuning auf der überarbeiteten KB.

**Status**: [x] Tuning (03.12., 5000 Trials): best_f05 **0.9387** (Trial 2117),
Empfehlung auf robuster Plateau-Stelle **f05_at_rec 0.9340**; Counts am
Optimum tp 99 / fp 4 / fn 19 / wrong 0. Getunte Gate-Werte deutlich anders
als R3.1-alt: RAG_MIN_SCORE 0.873 (statt 0.750), GAP 0.019.
[x] Quality-Eval (R3.1-Config, Plateau-Werte): **f05 0.9340 reproduziert**
(tp 99 / fp 4 / fn 19 / wrong 0, Precision 96.1 %) — Profil `R8.env`.
Run-DB: Tuning `92138d44`, Quality `55a2d77f`, Health-Check der Rev-Collection
PASS (64/64 Selbst-Retrieval, keine Duplikat-Paare).

**Vergleich gegen Alt-KB** (R7.0: 0.9363, tp 100 / fp 4 / fn 18): die KB-
Revision allein ist **kein Fortschritt** (−1 tp, fp gleich). Fehlerklassen-
Verschiebung: 6 Alt-Probleme behoben (#84 Drucker-ambiguous, #115 Logbuch,
#122 Drucker-Stichwörter, #10 OneDrive, #35 lange Frage, #127 WhatsApp-Krank-
meldung), aber 12 Gate-FNs trotz korrektem Retrieval — der Tuner kaufte die
Rev-KB-Raw-Scores mit einem ~0.12 höheren Threshold. Und der
Urlaubs-/Formular-Cluster (21/23/24/42/43/47) bleibt verwoben: 7 wrong-entry-
Fälle (alt: 7, andere Verteilung); #136/#137 sind NEU falsch — die
Umformulierung von 42 („Druckvorlagen") hat die Verwirrung verlagert, nicht
behoben. Fazit: solange die Quasi-Duplikate im Cluster stehen, holt auch das
Tuning nichts raus. → KB-Revision Runde 2 mit Merge-Liste (siehe Session-
Analysen 03.12.), danach Re-Tuning; Golden-Set-Anpassung parallel (R6).

### R4.1 — Loadtest-Matrix auf der Sieger-Config

Latenzbilanz R7.0 vs. R3.1 vs. R4.2-Setup (Fallback-Latenzfrage). 30 min je
Arm wie gehabt; Latenz-Signatur/KPI-Assoziation (`aac99ed`) stellt sicher,
dass Loadtests nur bei latenzrelevanter Änderung nötig sind.

### R5.2 / R5.3 — Health-Check-Realtest & Fingerprint-Abgleich

Quelldatei mutieren (deterministischer Tippfehler + geänderte Antwort) →
Fingerprint-Differenz + Bericht prüfen; Signatur vs.
`latest_collection_fingerprint` in runs.db. Modellunabhängig, jederzeit
lauffähig.

### R6 — Golden-Set-Erweiterung

Frage-Mehrdeutigkeiten erweitern (großzügigere Grenzfälle) + 3–5 Positive-Cases
für die 15 gefüllten R8-Entries — **erst nach allen Vergleichsläufen**;
Golden-Rows sind ein Hard Signal und entwerten die Vergleichsbasis.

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
