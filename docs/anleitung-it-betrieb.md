# Anleitung IT: Einrichtung und normaler Betrieb

Diese Anleitung beschreibt den normalen Betrieb des FAQ-Bots aus
IT-Sicht: Einrichtung, laufenden Betrieb, Updates der Wissensbasis
(vorher/nachher) und Backup. Für die fachliche Pflege der Quelldatei
siehe [FAQ-Pflege-Anleitung](faq-pflege-anleitung.md); für
Qualitätsarbeit siehe [Qualität verbessern](anleitung-qualitaet.md).
Tiefen-Details: [Betrieb](betrieb.md), [Konfiguration](konfiguration.md),
[FAQ-Wissensbasis](wissensbasis.md).

## 1. Einrichtung (einmalig)

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt        # Betrieb; requirements-dev.txt für Entwicklung
Copy-Item .env.example .env
```

Danach:

1. **Ollama installieren und starten**; die konfigurierten Modelle
   ziehen (`ollama pull <modell>`): `OLLAMA_MODEL`, `EMBEDDING_MODEL`,
   `DECISION_MODEL` (alle drei aus der `.env`).
2. **`.env` anpassen** — mindestens:
   - `FAQ_INPUT_FILE` → Pfad zur Quell-FAQ-CSV
   - `DB_PATH` → Ordner für Chroma-Index und Zentroiden
     (Achtung: der Schlüssel heißt `DB_PATH`, nicht `CHROMA_PATH`)
   - `CHROMA_COLLECTION` → eindeutiger Name
3. **Ersten Index bauen**: Server starten und `POST /admin/update-db`
   aufrufen (siehe Abschnitt 3).
4. **Verifikation**: `GET /admin/health` und eine bekannte FAQ über
   `POST /chat/quick` prüfen.

Serverstart aus `code`:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## 2. Normaler Betrieb

- **Start**: Ollama, dann der uvicorn-Befehl oben (alternativ Demo-Paket
  mit `start.ps1`, siehe [Betrieb](betrieb.md#windows-demo-paket)).
- **Beobachten**: Logs des Serverprozesses (`LOG_LEVEL`), Health-Endpoint
  als Ping. Fehlerbild „Fallback-Antworten" ⇒ zuerst Logs und Abschnitt 4.
- **Sicherheits-Grenzen**: Die Admin-Endpunkte (`/admin/*`) haben keine
  Authentifizierung — nur lokal binden oder absichern, bevor der Bot im
  Netzwerk erreichbar ist.
- **Keine Gewichtsjogos im Live-Betrieb**: Änderungen an `.env`-Gewichten
  oder `content_config.yaml` gehören in den Qualitäts-Zyklus mit
  Evaluation ([Qualität verbessern](anleitung-qualitaet.md)), nicht
  „quick and dirty" auf dem laufenden System.

## 3. Update der Wissensbasis (Regelfall)

Auslöser ist fast immer eine Änderung der Quell-CSV durch das
Büromanagement.

**Vorher:**

1. **Health-Check** über die neue/geänderte Datei fahren
   (`POST /admin/faq-health-check`, PowerShell-Beispiel in
   [FAQ-Wissensbasis](wissensbasis.md)). Report prüfen: Self-Retrieval,
   Margins, Duplikate.
2. **Backup** des Chroma-Verzeichnisses (`DB_PATH`), bei kritischen
   Änderungen zusätzlich der Quelldatei. Anwendung anhalten oder mindestens
   sicherstellen, dass kein Import läuft.

**Update:**

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8000/admin/update-db -Method Post
```

Der Import läuft **im Hintergrund** — der HTTP-Erfolg bestätigt nur den
Start. Er umfasst auch den Neubau der Zentroiden aus den Frage-Embeddings
(kein separater Schritt nötig).

**Nachher:**

1. Serverlogs auf Importfehler prüfen (fehlende IDs, Embedding-Fehler).
2. Eine bekannte FAQ über `POST /chat/quick` testen; bei Auffälligkeiten
   `GET /admin/db` gegen die Quelldatei halten.
3. Backup des alten Index erst entsorgen, wenn die Verifikation bestanden
   ist; sonst zurückkopieren (Rückfallplan).

## 4. Wenn die Qualität plötzlich sinkt

Systematisch, nicht raten:

1. **Quelldatei geändert?** Health-Check + Update-Logs — die häufigste
   Ursache sitzt im Inhalt.
2. **Konfiguration geändert?** (`.env`, `content_config.yaml`, Profile) —
   bei Prompt-/Instruktions-/Regex-Änderungen erzwingt die nächste
   Evaluierung einen Cache-Rebuild; im Live-Betrieb ändert ein solcher
   Eingriff das Retrieval-Ranking. Änderungen vor/nach mit demselben
   Harness messen.
3. **Modelle?** `ollama list` — fehlendes/falsches Modell (nach
   Modellwechsel: DB- **und** Zentroid-Rebuild).
4. **Nichts gefunden?** Qualitäts-Zyklus mit Evaluation fahren
   ([Qualität verbessern](anleitung-qualitaet.md)) und die Run-DB
   (`--mode compare`) nach dem letzten funktionierenden Stand fragen.

## 5. Backup und Wiederherstellung

- **Was**: Quell-CSV, Chroma-Verzeichnis (`DB_PATH`, enthält
  `centroids.json`), bei Bedarf `eval/output/runs.db` (Evaluationshistorie).
- **Wann**: vor jedem DB-Update und vor Updates von Gewichten/Prompts.
- **Wiederherstellung**: Anwendung stoppen, Chroma-Verzeichnis
  zurückkopieren, starten, mit Health-Endpoint + bekannter FAQ prüfen.
- Nicht ins Git-Repository: `.env`, CSV-Inhalte, `data/`, `eval/output/`.

## 6. Modell- und Versionswechsel (weniger oft)

- **Embedding-Modell wechseln** (`EMBEDDING_MODEL`): erfordert DB-Update
  **und** Zentroid-Rebuild; danach zwingend Qualitäts-Evaluation gegen
  den vorherigen Stand (vgl. [Eval-Runs](eval-runs.md)).
- **App-Update** (Code ziehen): Virtualenv aktualisieren
  (`pip install -r requirements.txt`), Tests laufen lassen
  ([Entwicklung und Tests](entwicklung-und-tests.md)), dann Server neu
  starten. `content_config.yaml` und `.env` sind nicht eingecheckt — vor
  dem Ziehen sichern, nach dem Ziehen auf neue Schlüssel prüfen
  (`.env.example` als Referenz).
