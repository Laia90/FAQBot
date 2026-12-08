# FAQ-Bot Demo

Dies ist ein lokales Demopaket. Halten Sie den Server auf localhost beschränkt: die Admin-Endpunkte sind nicht authentifiziert.

Das Paket existiert in zwei Varianten: **FAQ-Bot-&lt;Version&gt;-windows** (PowerShell-Skripte) und **FAQ-Bot-&lt;Version&gt;-linux** (Bash-Skripte). Die Schritte sind identisch, nur die Aufrufe unterscheiden sich — unten sind beide Varianten dokumentiert.

## Anforderungen

- Windows 10/11 (Windows-Paket, PowerShell) oder Linux/macOS (Linux-Paket, Bash)
- Python 3.12 oder neuer
- Internetzugang für Python-Pakete und gegebenenfalls Ollama-Modelle
- Genügend Festplattenspeicher für die Python-Umgebung und Ollama-Modelle

## Einrichtung

Entpacken Sie das ZIP-Archiv und öffnen Sie eine Konsole im entpackten Ordner.

**Windows (PowerShell):**

```powershell
.\setup.ps1
```

**Linux/macOS (Bash):**

```bash
bash setup.sh
```

Die Einrichtung erstellt `.venv`, installiert die Laufzeit-Anforderungen, erstellt bei Bedarf `.env` aus `.env.example` und bewahrt eine bestehende `.env` auf. Die Deployment-Vorlage verwendet die mitgelieferte `data/faq.csv` und legt den Chroma-Index unter `data/chroma` im Paketordner ab. Die getunten Reranker-/Gate-Werte in `.env.example` gehören zu dieser Demo-KB (R3.1-Stand) — nach KB-Änderungen neu kalibrieren.

Installieren Sie Ollama, falls es noch nicht installiert ist:

```powershell
# Windows (PowerShell)
.\setup.ps1 -InstallOllama
```

```bash
# Linux/macOS (Bash)
bash setup.sh --install-ollama
```

Stellen Sie sicher, dass der lokale Ollama-Dienst läuft. Laden Sie dann das Embedding-Modell herunter und erstellen Sie den Demo-FAQ-Index:

```powershell
# Windows (PowerShell)
.\setup.ps1 -PullModels -InitializeFaq
```

```bash
# Linux/macOS (Bash)
bash setup.sh --pull-models --initialize-faq
```

Das Setup lädt `qwen3-embedding`. Das Decision-Model (`laya:322m-multilingual-bf16`) ist im Demo-Standard deaktiviert (`DECISION_MODEL_WEIGHTS=[0,0,0,0]`); wer die DM-Features aktiviert, zieht das Modell zusätzlich per `ollama pull`. Modell-Downloads sind optionale Einrichtungsschritte, da sie groß sein können.

Optional: ein eigener Evaluationslauf auf der lokalen Installation (hängt einen Run an die lokale `runs.db` und aktualisiert das Dashboard):

```powershell
# Windows (PowerShell)
.\setup.ps1 -RunEval
```

```bash
# Linux/macOS (Bash)
bash setup.sh --run-eval
```

## Starten

```powershell
# Windows (PowerShell)
.\start.ps1
```

```bash
# Linux/macOS (Bash)
bash start.sh
```

Öffnen Sie <http://127.0.0.1:8000>. Die Demo verwendet das paketlokale Chroma-Verzeichnis `data/chroma`. Stellen Sie den Server nicht ohne vorherige Absicherung der Admin-Endpunkte ins Netzwerk.

## Dashboard und Eval-Run-DB

Das Paket liefert eine initialisierte Run-DB (`eval/output/runs.seed.db`) mit. Sie ist standardmäßig leer; je nach Paketbau können gezielt ausgewählte Evaluationsergebnisse enthalten sein. Das Setup übernimmt sie beim ersten Einrichten als `eval/output/runs.db`; die DB wächst danach mit jedem eigenen Lauf (`setup.ps1 -RunEval` bzw. `setup.sh --run-eval`, oder direkt `python -m evaluation.evaluate --mode quality`).

## Update statt Neuinstallation

Ein Update einer bestehenden Installation läuft so:

1. Neues Paket **in denselben Ordner entpacken** (Dateien überschreiben). Die lokale `.env`, `data/` (FAQ + Chroma-Index) und `eval/output/runs.db` (Lauf-Historie) bleiben dabei erhalten — das Paket bringt die Seed-DB nur als `runs.seed.db` mit und überschreibt die echte DB nicht.
2. `.\setup.ps1` bzw. `bash setup.sh` erneut ausführen. Das Setup installiert die Abhängigkeiten neu und prüft den Installationsstand:
   - **Run-DB:** ist ihr Schema älter als das des Codes, wird sie beim ersten Zugriff automatisch migriert (idempotente Schema-Migrationen). Ist sie NEUER als der Code, bricht das Setup ab — in dem Fall eine neuere Paketversion verwenden (Downgrade wird nicht unterstützt).
   - **Chroma-Index:** Setup vergleicht den Quell-Fingerprint der Collection mit der aktuellen FAQ-Datei. Bei Abweichung weist es hin, `-InitializeFaq` auszuführen — der Import ist inkrementell (nur neue/geänderte Einträge werden embedded, veraltete gelöscht). Ein voller Rebuild (dazu `data/chroma` entfernen und neu indizieren) ist nur nötig nach einem Wechsel des Embedding-Modells oder des Distanz-Space — beides ist an einen neuen Collection-Namen gekoppelt und wird nicht automatisch erkannt.

Details zum Dashboard: siehe `README_DASHBOARD.md`.
