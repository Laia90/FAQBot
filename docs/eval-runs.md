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
- **Danach entscheiden**: lohnen sich schärfere Thresholds / constrained
  Re-Tuning / abweichende Konfig auf der sauberen KB?

### R4.1 — Loadtest-Matrix auf der Sieger-Config

- **Ziel**: Latenzbilanz R7.0 vs. R3.1 vs. R4.2-Setup (Fallback-Latenzfrage).
- **Setup**: 30 min je Arm wie gehabt; Latenz-Signatur/KPI-Assoziation
  (`aac99ed`) stellt sicher, dass Loadtests nur bei latenzrelevanter
  Änderung nötig sind.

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
