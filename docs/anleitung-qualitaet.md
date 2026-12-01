# Anleitung: Antwortqualität verbessern

Diese Anleitung richtet sich an alle, die aktiv an der Antwortqualität des
FAQ-Bots arbeiten — also an diejenigen, die zuvor das Büromanagement-Thema
„content_config.yaml" übernommen haben. Sie fasst zusammen, welche Stellschrauben
es gibt, welche Folgeaktionen jede Änderung hat, und wie man Änderungen
fair misst. Tiefe Details stehen in den verlinkten Fachdokumenten.

## Die zwei Ebenen der Qualität

1. **Inhalt der Wissensbasis** — die Quell-FAQ-CSV. Wenn die Antwort
   selbst fehlt, falsch oder unklar formuliert ist, hilft keine Technik:
   Eintrag fixen (siehe [FAQ-Pflege-Anleitung](faq-pflege-anleitung.md)),
   dann DB-Update.
2. **Such- und Entscheidungskonfiguration** — was der Bot bei gleicher
   Wissensbasis besser trifft: Prompts, Regexes, Instruktionen
   (`content_config.yaml`) und Feature-Gewichte (Profile/`.env`).
   Das ist der Rest dieser Anleitung.

## `content_config.yaml` — die Stellschrauben und ihre Kosten

| Block | Wirkung | Folgeaktion bei Änderung |
|---|---|---|
| `standard_fallback` / `keine_antwort` | Texte, wenn nichts passt | nur App-Neustart |
| `fragetyp_filter` | Regex-Klassifikation der Nutzerfrage (Intent-Feature) | Eval-Cache-Rebuild (Hard Signal) |
| `centroid_facets` | Facetten-Zuordnung (Label-Quelle + DM-Prompt je Facette) | Umbenennung von Facetten → **DB-Update** (Zentroid-Rebuild) + Cache-Rebuild; nur `dm_prompt`-Text → Cache-Rebuild |
| `decision_model_prompt(s)` | Prompt-Wortlaut des Decision-Models | Cache-Rebuild (Hard Signal) |
| `embedding_query_instruction` | Task-Instruktion für Query-Embeddings | Cache-Rebuild; Chroma-Ranking ändert sich — Gate-/Tuning-Werte mitkalibrieren |
| `embedding_aspect_instructions` | Instruktions-Features (R7, DM-Ersatz) | Cache-Rebuild |

Merksätze:

- **Prompt-/Regex-/Instruktions-Änderung ⇒ Eval-Cache-Rebuild** (~14 min).
  Der Rebuild passiert automatisch bei der nächsten Evaluierung; der alte
  Cache ist aus dem Archiv der Run-DB wiederherstellbar, solange der
  Wortlaut unverändert bleibt.
- **Jede Änderung macht frühere Vergleichszahlen unvergleichbar** — deshalb
  immer vor/nach mit demselben Harness messen (siehe unten).

## Der Qualitäts-Zyklus

Für jede Änderung an Inhalt oder Konfiguration:

1. **Änderung machen** ( Quelldatei und/oder `content_config.yaml`).
2. **DB-Update**, falls Wissensbasis oder Facetten-Namen geändert wurden
   (`POST /admin/update-db`); danach ggf. Zentroiden prüfen.
3. **Tuning** mit dem Profil der Variante — die optimale Konfiguration ist
   pro Run anders:
   ```powershell
   python -m evaluation.evaluate --mode tuning --profile <Profil> --trials 5000
   ```
   Empfohlene Werte aus dem Finalize-Report **in die Profil-Datei**
   (`evaluation/profiles/<Profil>.env`) übertragen — nicht nach `.env`.
4. **Quality-Eval** — muss das `f05_at_recommendation` des Tunings
   reproduzieren:
   ```powershell
   python -m evaluation.evaluate --mode quality --profile <Profil> --note "was war dieser Lauf?"
   ```
5. **Vergleichen** über die Run-DB (niemals eigene Zahlen aus CSVs
   zusammenrechnen):
   ```powershell
   python -m evaluation.evaluate --mode compare --tag <Profil>
   ```

Konventionen und geplante Läufe: [Evaluation](evaluation.md) und
[Eval-Runs](eval-runs.md) (Abschnitt „Konventionen für jeden Run").

## Ergebnisse richtig lesen

- **F0.5 ist die Standardmetrik** — und in diesem FAQ-Kontext wiegen
  `wrong`-Einträge und False Positives deutlich schwerer als False
  Negatives (FN → sauberer Fallback; FP → aktiv Falsches behauptet).
  fp+wrong immer zusätzlich absolut vergleichen, nicht nur f05.
- **Compare-Sicht** zeigt tp/fp/fn/wrong/tn je Lauf — die Absolutwerte
  der fp/wrong sind das eigentliche Entscheidungskriterium neben f05.
- **Wrong-Split** im KPI-Report (`wrong_no_candidate` vs.
  `wrong_ranked_out`) sagt, ob ein Fehler aus Retrieval oder Reranking
  stammt — daraus folgt, wo anzusetzen ist (Inhalt/Gewichte vs. Gate).
- **Kategorien** im KPI-Report (`positiv`, `paraphrase`, Grenzfälle …)
  zeigen, für welche Fragetypen sich eine Änderung gelohnt hat.

## Do / Don't

- Keine zwei Qualitäts-Variablen in einem Lauf ändern (außer bewusst als
  Kombi-Run markiert).
- Getunte Werte gehören in die Profil-Datei, nie nach `.env`.
- Jede Variante frisch tunen; Vergleiche nur zwischen frisch getunten
  Läufen.
- Golden-Dataset (Frage-Mehrdeutigkeiten) erst erweitern, wenn alle
  Vergleichsläufe der Reihe durch sind — eine Dataset-Änderung entwertet
  die gesamte Vergleichsbasis.
- Ein invalider Tuning-Lauf (falsche Effektiv-Konfiguration) muss nach
  der Aufräum-Prozedur aus [Eval-Runs](eval-runs.md) physisch entfernt
  werden, sonst verankert er sich als „Best"-Wert in Folgeläufen.
