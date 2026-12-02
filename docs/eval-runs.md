# Eval-Runs — geplante & sinnvolle Läufe

Stand: 2026-12-02 · Basis: qwen3-embedding (normalisiert), laya als DM,
Collection `test6-cosine`, DE-Prompts.

## TL;DR Priorisierung (revidiert: Faktor-Design statt G1-Pauschalfrage)

1. **R3.0** Stripped-Baseline: ohne DM + ohne Zentroiden + ohne Instruktion → **Tuning → Eval** (neue Referenz)
2. **Stufe 1 Einzelfaktoren** auf derselben Matrix: **R3.2** (nur DM), **R3.1** (nur Zentroiden), **R1.1s-b** (nur Instruktion, DE — EN nur als Vergleichsrun) — je Arm frisch getunt, Vergleich via `--mode compare`
3. **Stufe 2 Kombis** nur mit gerechtfertigten Faktoren: R3.5 (Zentroiden+Instr), R3.6 (DM+Instr), G1, Endpunkt **G2** (DM+Zentroiden+Instr)
4. **R4.1** Loadtest-Matrix auf dem Sieger-Setup
5. **R7.0** Instruktions-Features als DM-Ersatz (Embed-Calls statt laya) — direkt gegen G1/R3.0
6. Rest nach Bedarf.

---

## R1 — Embedding-Instruction (Qwen3, asymmetrisches Retrieval)

Query-seitige Instruktion (KB-Embeddings unverändert → **kein DB-/Centroid-
Rebuild**; Änderung ist Hard Signal → Eval-Cache-Rebuild; Chroma-Ranking ändert
sich, Gate-/Tuning-Werte müssen mitkalibriert werden).

**Einzelfaktor-Arm im R3-Faktor-Design** (Tabelle dort): DM=0 + Zentroiden=0,
damit der Instruktionseffekt nicht von (teuren, fragilen) DM-Scores
verwaschen wird. Wichtig: der Instruktionseffekt wird gegen einen **frisch
getunten** R3.0 (nicht die Alt-Params) verglichen, und jeder Instruktion-Arm
wird selbst frisch getunt (Konvention 4) — ein separates „R1.2s Re-Tuning"
ist damit entfallen. Die Instruktionstexte wohnen in den Profil-Dateien
(`R1.1s.env` EN, `R1.1s-b.env` DE); die dauerhafte Heimat ist
`content_config.yaml` (`embedding_query_instruction`) — dort wird nach dem
A/B die Sieger-Variante aktiviert; bis dahin bleibt der YAML-Wert leer.

Workflow je Variante: `--mode tuning --profile <id> --trials 5000` →
empfohlene Werte ins Profil → `--mode quality --profile <id>` → Vergleich
via `--mode compare --tag <id>`.
Hinweis: der Cache-Rebuild baut trotz DM=0 die DM-Rohmatrix live mit (eval-Pfad
holt das volle Prompt-Set) — einmaliger Kostenposten je Instruktion (und je
Sprachvariante), akzeptabel.

## R3.0 — Stripped-Baseline (NEU, VOR R1.1s)

| Setting | Wert |
|---------|------|
| `DECISION_MODEL_WEIGHTS` | `[0,0,0,0]` (kein DM-Call im Live-/Eval-Path-Scoring) |
| `CENTROID_FACET_WEIGHTS` | `[0,0]` (Classifier ruht) |
| `EMBEDDING_QUERY_INSTRUCTION` | leer (aus) |

Ablauf: `python -m evaluation.evaluate --mode tuning --profile R3.0 --trials 5000`
→ empfohlene `recommended_settings` **in das Profil**
`evaluation/profiles/R3.0.env` eintragen → Eval:
`python -m evaluation.evaluate --mode quality --profile R3.0`.
ERGEBNIS = f05-Decke **ohne DM/Zentroiden** auf Cosine.

Wichtig (optimale Config ist pro Run anders): Die Tuning-GRUPPEN kommen aus
einer `tuning_config.yaml` — der Runner zieht automatisch
`evaluation/profiles/<name>.tuning.yaml`, wenn vorhanden (R3.0: nur
intent+keyword, DM/Zentroiden gepinnt auf die Profil-0en; sonst würde das
Tuning DM-Gewichte suchen, die im Run gar nicht aktiv sind). Fehlt die Datei,
wird jede Gruppe optimiert (passend für G1). Zwei Lesarten:
- R3.0 vs. **R3.2** (nur DM, frisch getunt): isolierter **Wert von laya** —
  wenn die Decke gleich bleibt, ist laya verzichtbar (CPU-Kosten 0).
- R3.0 ist die Kontroll-Referenz für R1.1s (Instruktionseffekt rein auf
  Embedding + Chroma-Cosine + Intent/Keyword).

## R2 — Cosine-Umstellung (Collection `test6-cosine`)

Hintergrund: qwen3-Embeddings sind L2-normiert → L2² = 2(1−cos) → **Ranking
identisch**; der Wechsel ändert nur die Score-Skala (base: `1−d²` → `cos`).

| ID | Run | Status |
|----|-----|--------|
| ~~R2.1~~ | Illusionstest mit L2-Params | **GESTRICHEN** (2026-11-26): Ergebnis bekannt (Fallbacks durch falsche Skala); Ranking-Identität bestätigt — `chroma_top_5` des L2-Runs (13:22) vs. des ersten Cosine-Runs (14:39): **bitgleich, 0/138 Differenzen**. |
| R2.2 → **G1** | Volle DM+Zentroiden-Config auf Cosine frisch getunen → Eval | aufgenommen in **DM-Layering (Schritt 3)** — kein separater Block mehr |
| R2.3 → **R4.1** | Loadtest | in die Loadtest-Matrix integriert; erst auf finaler Sieger-Config aussagekräftig |

## R3 — Faktor-Design (DM × Zentroiden × Instruktion)

G1 (DM **und** Zentroiden) kann „brauchen wir laya?" nicht beantworten:
ein G1 ≤ R3.0 zeigt nur, dass die Kombi nichts bringt. Daher 2³-Faktorial —

| ID | DM | Zentroiden | Instruktion | Profil + Tuning-Gruppen | Status |
|----|----|-----------|-------------|--------------------------|--------|
| R3.0 | 0 | 0 | 0 | — | **Eval 2026-12-01: f05 0.9321** (tp=107, fp=7, fn=11; Erwartung f05_at_rec 0.9298 — +1 Grenzfall, gutartig) |
| R3.2 | ✔ | 0 | 0 | `R3.2` (+DM) | **Eval 2026-12-01 10:37: f05 0.9158** (tp=100, fp=7, fn=18, tn=13) — liegt UNTER R3.0 (0.9321), selbe fp-Zahl, mehr fn. Erste Lesart: laya trägt nichts → R3.0-vs-R3.2-Antwort tendenziell „verzichtbar" |
| R3.1 | 0 | ✔ | 0 | `R3.1` (+Zentroiden) | **Eval 2026-12-01 10:37: f05 0.9363** (tp=97, fp=3, fn=21, tn=13; f05_at_rec exakt reproduziert) — über R3.0 (0.9321), deutlich weniger fp (3 vs 7) auf Kosten von Coverage (fn 21 vs 11). Erste Lesart: einziger Faktor mit positivem Signal |
| R1.1s-b | 0 | 0 | ✔ DE | `R1.1s-b` | **Eval 2026-12-01 11:14: f05 0.9298** (tp=106, fp=7, fn=12, tn=13; f05_at_rec exakt reproduziert) — praktisch auf R3.0-Niveau (0.9321), kein positives Signal. Ein 11:11er Erst-Eval war invalid (.env-Threshold ohne Profil-Override, Gate 0 %) — aus der Run-DB entfernt; Lektion: **RAG_MIN_SCORE/_GAP gehören immer sofort ins Profil, Kette Tuning→Eval ohne manuellen Schritt vermeiden** |
| R1.1s | 0 | 0 | ✔ EN | `R1.1s` (nur Intent+Keyword) | **Eval 2026-12-01: f05 0.9298** — SICHERHEITSLAUF nachgeholt trotz entwertetem Signal: **bit-identisch zu R1.1s-b** (DE), Instruktion damit auch auf EN neutral bestätigt |
| R3.2m | ✔ (multilingual-laya) | 0 | 0 | `R3.2m` (+DM) | **Eval 2026-12-01 14:54: f05 0.895** (gate-accept 85/138, precision 96.5 %, Coverage 69.5 %; Erwartung aus Tuning 0.898 — ±1 Grenzfall, gutartig) — liegt UNTER R3.2 (0.9158) und R3.0 (0.9321): auch das feingetunte multilingual-laya rettet den DM-Beitrag nicht, Tuner kaufte Präzision mit massiver Coverage (MIN_SCORE 2.76, GAP 1.36). **DM-Frage damit entschieden: laya trägt in keiner Variante — beide DM-Arme entwertet** |
| R3.5 | 0 | ✔ | ✔ EN | `R3.5` (+Zentroiden) | nach R1-Richtungsentscheid |
| R3.6 | ✔ | 0 | ✔ EN | `R3.6` (+DM) | nach R1-Richtungsentscheid |
| G1 | ✔ | ✔ | 0 | `G1` (+alles) | alter Layering-Arm |
| G2 | ✔ | ✔ | ✔ EN | `G2` (+alles) | Endpunkt |

**Stufe 1** (Einzelfaktoren): R3.2, R3.1, R1.1s gegen R3.0 → welcher Faktor
trägt überhaupt? **Stufe 2** (Kombis) nur mit den Faktoren, die Stufe 1
gerechtfertigt hat; G2 als Referenz-Endpunkt, G1 als Zwischenschritt für
den Layaway-Vergleich „mit laya vs. ohne".
**Zwischenstand nach R3.2/R3.1/R1.1s-b/R1.1s (2026-12-01)**: DM/laya negativ
(0.9158 < 0.9321), Zentroiden positiv (0.9363 > 0.9321, fp 3 statt 7,
aber fn 21 statt 11), Einzel-Instruktion DE neutral (0.9298 ≈ 0.9321) und
EN als Sicherheitslauf bit-identisch zu DE — Instruktion damit im
Retrieval-Layer bestätigt nutzlos. Stufe 2 Kandidaten damit
primär Zentroiden-basiert (R3.5, G2); R3.6 nur noch als dokumentarischer
Vergleich, falls überhaupt. Der eigentliche Instruktionstest ist R7.0
(Aspekt-Instruktions-Features statt Retrieval-Einzelinstruktion).
**R3.2m-Nachtrag (2026-12-01)**: auch das feingetunte
`laya:322m-multilingual-bf16` liegt unter Baseline (0.895 < 0.9321) —
die DM/laya-Frage ist mit „verzichtbar in jeder Variante" beantwortet;
Stufe 2 konzentriert sich auf Zentroiden (R3.5, G2), Latenz-/Kostenarm
R3.4 entfällt damit weitgehend.
**R7.0-Nachtrag (2026-12-02)**: die Aspekt-Instruktions-Features ersetzen
den DM-Call vollständig (f05 0.9363, bester Lauf der Reihe) — Stufe 2
läuft als **R7.1** (Instruktion × Zentroiden), R3.5/G2 darin aufgegangen.
Offene DM-Frage verlagert auf **R3.2m** (feingetunter multilingual-laya).

Je Arm der Ablauf wie gehabt: Tuning mit Profil-Overlay (`--mode tuning
--profile <id> --trials 5000`) → empfohlene Werte (inkl.
`RAG_MIN_SCORE`/`_GAP`) in die Profil-Datei → `--mode quality --profile
<id>` → muss `f05_at_recommendation` reproduzieren → `--mode compare
--tag <id>`. Instruktion-Arme erzwingen je einen Cache-Rebuild (Hard
Signal) — die DM-Rohmatrix wird mitgebaut, Kosten einmalig je Instruktion.

| ~~R3.3~~ | beide = 0 | — | **ENTFÄLLT** = R3.0 |
| R3.4 | DM-Sparschaltung: nur `information requirement` + `intent` | 2 statt 4 Requests im gebündelten Call | **behalten** — Latenz-/Kostenarm NACH dem Faktor-Design, auf dem Sieger-Setup |

## R7 — Instruktions-Features als DM-Ersatz

Ziel: laya durch billige Embed-Calls ersetzen. Statt eines DM-Generierungs-Calls
je Aspekt wird die Query **mit** einer Aspekt-Instruktion embedded und gegen das
fixe, uninstruierte Kandidaten-Embedding gerechnet (Cos). Der Cos fährt
Bonus/Penalty-Bänder über `INSTRUCTION_MATCH_THRESHOLD` ± `INSTRUCTION_MATCH_MARGIN`
(dazwischen neutral) — gleiche Semantik wie Intent/Zentroiden. Die
Instruktions-Texte wohnen in `content_config.yaml` (`embedding_aspect_instructions`,
Schlüssel wie `decision_model_prompts`); die Gewichte (`INSTRUCTION_ASPECT_WEIGHTS`)
sind eine **eigene** Reranker-Gruppe, nicht die DM-Slots. Der Retrieval-Layer
(Chroma, R1.1s-Einzelinstruktion) bleibt getrennt.

| ID | Setup | Status |
|----|-------|--------|
| R7.0 | 4 Aspekt-Instruktionen (**DE-Primär**, abgeleitet aus den DE-DM-Prompts) + Instruktions-Gruppe tunen (`tuning_config.yaml`: `instruction: true`) → direkt gegen **G1** (laya) und **R3.0** vergleichen — der eigentliche „brauchen wir laya?"-Test. EN nur als zusätzlicher Vergleichsrun, wenn DE signal | **Eval 2026-12-02 08:52: f05 0.9363** (tp=100, fp=4, fn=18, tn=16; Tuning 2026-12-02, 5000 Trials, best_f05 0.9387, f05_at_rec exakt reproduziert) — über R3.0 (0.9321, fp 4 statt 7, precision 96.2 % statt 93.9 %), gleichauf mit R3.1/Zentroiden (0.9363) und damit bester Lauf der Reihe. Laya-Frage endgültig beantwortet: Instruktions-Features ersetzen den DM-Call (Kosten 0, statt Generierungs-Call nur Embed-Calls). Nächster Schritt R7.1. **KPI-Nachtrag (02.12., nach dem Assoziations-Commit)**: der ursprüngliche KPI-Report hatte per mtime den 14:11er-Health-Check zugeordnet — der galt aber dem nicht ingesteten Kandidaten-KB (64 Docs, PASS). Recompute ordnet jetzt fingerprint-basiert den 13:00er-Check der Run-KB zu (FAIL durch Duplikate — echter Zustand der Run-KB); Legacy-Loadtest als „unverifiziert" gekennzeichnet |
| R7.1 | Hybride Sieger-Kombi: Instruktions-Features + was Stufe 1 (R3.1/R3.2) gerechtfertigt hat | **Eval 2026-12-02 12:18: f05 0.9291** (tp=97, fp=4, fn=21, wrong=0, tn=16; Tuning 5000 Trials, best_f05 0.9340, f05_at_rec 0.9291 exakt reproduziert) — UNTER R7.0 und R3.1 (je 0.9363): die hybride Kombi ist auf der robusten Plateau-Stelle nicht besser als die besten Einzelfaktoren; Differenz best_f05 (0.9340) vs. Empfehlung ist by design (Plateau-Trade, siehe evaluation.md). Boundary-Hinweis: `keyword_normalization=10` am Kandidatenlistenrand (dokumentiert, kein Blocker). Fazit der Reihe: R7.0 oder R3.1 als Produktiv-Setup, R7.1 bringt keinen Mehrwert |

Hinweise: Ein Instruktions-Textwechsel ist ein Hard Signal → Eval-Cache-Rebuild
je Wortlaut (EN-Variante nur als Folgelauf, falls DE Signal zeigt). Die
Kandidaten-Embeddings sind instruktionsunabhängig — kein DB-/Centroid-Rebuild.
Die Roh-Cosines liegen im Cache (Schema 4); Threshold-/Gewichts-Änderungen
werden analytisch nachgerechnet.

## R4 — Cascade/Loadtest

| ID | Setup | Status |
|----|-------|--------|
| R4.1 | Loadtest-Matrix: nur DM / nur Zentroiden / beide — **auf finaler Sieger-Config** (Instruktion × DM-Modus), 30 min je wie gehabt | behalten, Priorität 4 |
| R4.2 | `CENTROID_DM_FALLBACK=True` + Re-Eval | **bedingt** — nur wenn Zentroiden im Sieger-Setup aktiv; VORBEDINGUNG: `fragetyp`-Fix committen (Landet im nächsten Cache-Rebuild) |
| R4.3 | Jitter: finale Config mit anderem Sampler-Seed wiederholen → Streuung von best_f05 | behalten; Referenz = finale Config |

## R5 — Gate-Kalibrierung & Health-Check

| ID | Run | Status |
|----|-----|--------|
| ~~R5.1~~ | Gate-Threshold-Kalibrierung | **GETILGT als separater Run** — Thresholds werden je Konfiguration vom Tuning-Finalize abgeleitet; was bleibt: ein finaler Tuning→Eval-Zyklus auf der Sieger-Kombi (Instruktion × Features) als Abschlussbestätigung |
| R5.2 | Health-Check-Realtest: Quelldatei mutieren (deterministischer Tippfehler + eine geänderte Antwort) → Fingerprint-Differenz + Bericht prüfen | gültig, modellunabhängig |
| R5.3 | Live-Fingerprint-Abgleich: Health-Check-Signatur vs. `latest_collection_fingerprint` in runs.db | gültig |

## R6 — Kleinigkeiten / Rückstand

- [ ] Frage-Mehrdeutigkeiten-Set erweitern? (großzügige Grenzfälle statt 138) — **erst NACH allen Vergleichsläufen**: einheitliches Dataset über die ganze Run-Reihe; Golden-Rows sind ein Hard Signal, eine Änderung entwertet die Vergleichsbasis
- [x] ~~`wrong`-Verdict-Pseudoklassen im KPI-Report splitten~~ — **erledigt**: `overall_wrong_split` in `calculate_kpis` (`wrong_no_candidate` = Retrieval-Ursache, `wrong_ranked_out` = Reranking-Ursache, per `chroma_top_5`)
- [x] ~~EN-DM-Prompts-Lauf~~ — **zurückgestellt/entwertet**: unter der neuen Fragestellung (hilft laya überhaupt?) erst nach dem Layering sinnvoll; ggf. rein dokumentarisch
- [x] ~~`fragetyp`-Fix + Cosine/Instruktion-Code committen~~ — **erledigt** (c2bd266, 766b0c5; Zentroid-Rebuild gelaufen, Facette heißt `fragetyp`)

## Konventionen für jeden Run

1. Vorher: `.env`-Snapshot ins Run-Nötizbuch/Messzettel (oder Run-DB-Adapter „settings"-Feld).
2. `python -m evaluation.evaluate --mode quality --profile <id>` → nur DB-KPI-Snapshots vergleichen via `--mode compare [--tag <id>]` (kein eigenes f05).
3. Keine zwei Qualitäts-Variablen gleichzeitig ändern (außer bewusst als Kombi-Run markiert).
4. **Pro-Variante-Tuning**: Die optimale Config ist pro Run anders — jede Variante kriegt ihr eigenes Tuning unter DEMSELBEN Profil-Overlay wie ihr Eval (`--mode tuning --profile X`), die empfohlenen Settings wandern in die Profil-Datei (nicht nach .env). Faire Vergleiche nur zwischen zwei frisch getunten Varianten. Eval bestätigt die Kalibrierung (wie 0.9337→0.9337).

## Bewertung: FP/wrong wiegen schwerer als FN

FAQ-Kontext: Ein `wrong_entry` (falscher FAQ-Text als Antwort) oder ein False
Positive (Antwort auf eine Frage, die gar keine verdient) ist für Nutzer
**deutlich schlimmer** als ein False Negative — im FN-Fall greift der saubere
Fallback („keine Antwort gefunden"), im FP-Fall wird aktiv Falsches behauptet.
F0.5 bildet das ab (Precision geht 2× so schwer wie Recall ein). Eine noch
stärkere Precision-Gewichtung wäre denkbar, aber ein Metrik-Wechsel macht
alle Läufe unvergleichbar — F0.5 bleibt daher die Standardmetrik; fp+wrong
werden zusätzlich **absolut** je Arm verglichen (bereits in compare sichtbar).

## Invalide Tuning-Läufe entsorgen (Prozedur)

Ein Tuning-Lauf ist invalide, wenn er unter einer falschen Effektiv-Konfiguration
lief (z. B. Pinning auf Cache-Snapshot-Gewichten statt Profil-Overlay —
Regression 26.11., gefixt in 6d3b13a). Dann sind **drei Stellen** zu räumen,
sonst schleppen sich die Resultate als Anker/„Best"-Wert in Folgeläufe:

1. **Optuna-Study** löschen: `optuna.delete_study(study_name=<inputs_hash><Suffix>, storage="sqlite:///../eval/output/runs.db")` — die Trials des Laufs.
2. **`tuning_runs`-Zeile** löschen (key: `study_name`) — `best_incumbent` liest hieraus und würde `best_f05`/`best_trial_params` sonst als Enqueue-Anker wiederverwenden.
3. **`runs`-Zeile** des Laufs löschen (key: `run_id`) — sonst bleibt ein Geisterlauf in Compare-/Audit-Sichten.

`best_incumbent`/`jitter_spread` filtern auf `tuning_groups` (Schema 2), aber
nicht auf Validität — Invalides muss physisch raus, nicht nur geflaggt werden.

## Cache-Gewichtsunabhängigkeit

Der Eval-Cache speichert **Rohscores** und Match-States, keine abgeleiteten
Effektiv-Werte: die DM-Rohmatrix wird beim Build unabhängig von den DM-Gewichten
mitgeprimt (volles Prompt-Set), die Zentroid-Match-States werden über
Referenz-Features (bonus/penalty = 1.0 — das Vorzeichen folgt nur aus der
Label-Logik) abgeleitet. Profil-Arme mit `*_WEIGHTS=[0,…]` und
`CENTROID_MATCH_BONUS/_PENALTY=0` können denselben Cache daher wiederverwenden;
nur **Hard Signals** (Embedding-Modell, Collection, DM-Modell — seit dem
R3.2m-Arm in der Signatur, Legacy-Snapshots ohne das Feld gelten als `laya`,
Prompt-/Facetten-Deklaration,
Floor/Margin, DM-Fallback, Query-Instruktion, content_config-Digest, Golden-Rows,
Schema) erzwingen einen Neubau.
