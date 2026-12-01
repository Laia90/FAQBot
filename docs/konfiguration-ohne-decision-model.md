# Betrieb ohne Decision-Model (DM-freie Konfiguration)

Stand: 2026-11-19. Ergebnis der Experimente zur DM-Ersetzung durch die
Zentroid-Cascade — beide Varianten sind **negativ** abgeschlossen; die
Möglichkeit bleibt aber erhalten, sie hier Schritt für Schritt beschrieben.

> **Aktualisierung 2026-12-01:** Der 2³-Faktor-Versuchsplan in
> [Eval-Runs](eval-runs.md) hat die Frage systematischer beantwortet:
> R3.2 (nur DM, frisch getunt) liegt **unter** der Stripped-Baseline R3.0
> (f05 0.9158 vs. 0.9321), R3.1 (nur Zentroiden) darüber (0.9363). Die
> Zahlen unten stammen aus dem älteren Versuchsaufbau (Alt-Params, L2-Skala)
> und dienen nur noch als historischer Kontext.

## Ergebnis der Experimente (vorherige Versuche, nicht weiterverfolgt)

| Konfiguration | Tuning-F0.5 | End-to-End | DM-Calls pro Query |
|---|---|---|---|
| Mit DM-Features (Referenz) | 0.907 | nicht e2e getestet (Baseline ohne Centroid: 110/138 = 79.71 %) | 4 |
| DM=0, Fallback aus | 0.901 | 101/138 (73.19 %) | 0 |
| DM=0, Fallback an (alte Facetten-Prompts) | 0.859 | — | 0–1 |
| DM=0, Fallback an (neue Facetten-Prompts) | 0.901 | — | 0–1 |

Warum DM=0 schlechter endet: die Tuning-Metrik F0.5 (β=0.5) bestraft False
Negatives kaum; die DM-freien Profile erzeugen viele FNs (Paraphrasen
unter dem Gate) und ein identisches, aber tieferes Score-Ceiling (0.901).
Der 0.5b-DM-Fallback half ebenfalls nicht: gerade bei unsicheren
Facetten-Queries rät das Mini-Modell falsche Labels.

## So nutzt du die Konfiguration ohne DM

1. **Feature-Gewichte auf 0:** in der `.env`
   `DECISION_MODEL_WEIGHTS=[0,0,0,0]` (alle vier Prompts auf 0 → das
   DM-Feature wird komplett aus dem Reranker gedroppt, kein Ollama-Call
   pro Prompt/Kandidat mehr).
2. **Zentroid-Fallback wählen:** `CENTROID_DM_FALLBACK` in der `.env`
   - `False`: unsichere Queries erhalten das Facetten-Fallback-Label
     (kein DM-Call, maximal billig) — empfohlen.
   - `True`: ein gemeinsamer DM-Call pro Query mit allen unsicheren
     Facetten (seit 19.11. EIN Request statt einer pro Facette — jede
     Facette ist eine Frage mit ihrem `dm_prompt` aus der
     `content_config.yaml` und deren Labels als Criteria).
3. **Neu tunen (Pflicht):** in `tuning_config.yaml` die Gruppe
   `decision_model: false` setzen, dann
   `python -m evaluation.parameter_tuning --refresh-cache --trials 2000`
   der Cache und die Gate-Thresholds sind ohne DM völlig anders (Skalen
   und Margen verschieben sich massiv), alte Werte sind unbrauchbar.
4. **End-to-End prüfen:** die Tuning-Metrik allein reicht nicht — immer
   `evaluate_rag` als Ausschlaggeber (Lehre aus den Experimenten).

## Für die Zukunft notiert (Ideen, falls die DM-Kosten nochmal drücken)

- Höheres `CENTROID_CONFIDENCE_FLOOR`/`_MARGIN`: seltenerer DM-Fallback,
  nur der unsicherste Rest bekommt labeling — jeweils mit Cache-Rebuild.
- Größeres/fähigeres Modell nur für den DM-Fallback (1 Call statt der 4
  Kandidaten-Calls) statt vollem DM-Feature.
- DM-Calls parallelisieren/bündeln, wenn mehrere Prompts bleiben.
