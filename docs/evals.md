# Evaluationsläufe verwalten und vergleichen

Diese Seite beschreibt, wie Evaluationsergebnisse dokumentiert und
verglichen werden. Voraussetzungen, Befehle und die einzelnen Modi stehen in
[Evaluation und Hyperparameter-Tuning](evaluation.md).

## Lauf erfassen

- Für jede Variante ein eigenes Profil unter
  `evaluation/profiles/<name>.env` verwenden. Profilwerte überschreiben die
  `.env`, ohne sie zu verändern.
- Änderungen an Wissensbasis, Golden Dataset, Modellen und relevanter
  Konfiguration vor dem Lauf prüfen und in der Beschreibung (`--note`)
  festhalten.
- Eine Variante zuerst mit ihrem Profil tunen. Die empfohlenen Werte aus dem
  Finalize-Bericht in dieselbe Profil-Datei übernehmen, dann die Quality-Eval
  mit diesem Profil ausführen.
- Die Quality-Eval sollte `f05_at_recommendation` des Tunings reproduzieren.
  `best_f05` ist das nominale Trial-Optimum und nicht zwingend der empfohlene
  Betriebspunkt.

Beispiel:

```powershell
python -m evaluation.evaluate --mode tuning --profile R3.0 --note "Baseline"
python -m evaluation.evaluate --mode quality --profile R3.0 --note "Baseline"
python -m evaluation.evaluate --mode compare --tag R3.0
```

## Vergleichbarkeit und Konventionen

Vergleiche nur Läufe mit derselben Vergleichsbasis: Golden Dataset,
FAQ-/Collection-Stand, Embedding-Modell und Bewertungsverfahren. Eine Änderung
an einer dieser Grundlagen kann Zahlen unvergleichbar machen. Bei
absichtlichen Variantenänderungen jeweils nur eine Qualitätsvariable ändern
oder den Lauf ausdrücklich als Kombinationsversuch beschreiben.

Die Run-DB ist die Vergleichsquelle. Ergebnisse nicht aus CSV- oder
JSON-Dateien selbst zusammenrechnen. Neben F0.5 immer die absoluten Werte für
`fp` und `wrong` betrachten; diese stehen auch in der Compare-Ausgabe.
Unterschiedliche Datensatzgrößen oder KB-Stände nicht als direkten
Qualitätsgewinn interpretieren.

Loadtest- und Health-Check-Ergebnisse werden KPIs nur zugeordnet, wenn ihre
Latenzsignatur beziehungsweise ihr Collection-Fingerprint zum Quality-Run
passt. Der KPI-Bericht weist `matched`, `unverifiziert` oder `fehlt` aus.
Nicht zugeordnete Messwerte fließen nicht in die betreffenden KPIs ein.

## Run-DB und Artefakte

Die Läufe werden lokal in `eval/output/runs.db` gespeichert. Diese Datei und
die übrigen Dateien unter `eval/output/` gehören nicht ins Git-Repository.
Vor Änderungen oder Bereinigungen an der Evaluationsumgebung die Run-DB
sichern. CSV-Datensätze und Chroma-Collections liegen ebenfalls außerhalb
des Repositorys und müssen für reproduzierbare Vergleiche erhalten bleiben.

Ältere Run-DB-Schemas werden beim Öffnen migriert; eine DB mit neuerem Schema
als der Anwendungscode wird nicht abwärts migriert. Für Vergleiche und
Migrationsdetails siehe [Evaluation und Hyperparameter-Tuning](evaluation.md).

Ungültige oder unter falscher Konfiguration gestartete Läufe nicht als
Referenz verwenden. Es gibt keinen unterstützten öffentlichen Befehl, der
einen Lauf samt zugehöriger Tuning-Study sicher entfernt. Die SQLite-DB oder
Optuna-Tabellen daher nicht manuell bereinigen; vor einer Bereinigung die DB
sichern und die zuständige Entwicklung einbeziehen.
