# Deployment-Anleitung: Paketbau, Installation, Update, Seed

Diese Anleitung richtet sich an die Entwicklung und an alle, die Pakete
bauen, Demo-Installationen aufsetzen oder aktualisieren. Für den normalen
IT-Betrieb einer bestehenden Installation siehe
[IT-Betrieb](anleitung-it-betrieb.md) und [Betrieb](betrieb.md); für den
Endnutzer im Demo-Paket gilt das paketlokale `README.md`.

Alle Skripte leben unter `deployment/`:

```
deployment/
├── scripts/                 Paket- und Seed-Bau (Entwicklerseite)
│   ├── New-DemoPackage.ps1  Windows-Paket bauen (auch: -Target linux/all)
│   ├── build-demo-package.sh  Bash-Pendant
│   ├── Build-SeedDb.ps1     Seed-Run-DB neu bauen (update-fähig)
│   └── build-seed-db.sh     Bash-Pendant
├── tools/
│   └── install_state.py     Installations-/Update-Statusprüfung
│                            (vom Packager in den Paket-Root kopiert)
└── demo/                    Inhalt des Demo-Pakets
    ├── windows/  setup.ps1 / start.ps1
    ├── linux/    setup.sh / start.sh
    └── README.md, README_DASHBOARD.md
```

## 1. Paket bauen

Voraussetzungen: Repository mit `.venv`, eine lokale `.env` mit genau
einem `FAQ_INPUT_FILE` (wird nur für die Quell-Datei gelesen — die
übrigen Werte der Dev-.env fließen **nicht** ins Paket), Seed-DB unter
`eval/output/demo-seed/runs.db` und Demo-Golden-Set unter
`eval/data/golden_dataset.csv`.

**Windows (PowerShell):**

```powershell
powershell -File deployment\scripts\New-DemoPackage.ps1 -Version demo-6 [-Target windows|linux|all] [-IncludeKpi]
```

**Linux/macOS (Bash):**

```bash
bash deployment/scripts/build-demo-package.sh [--target linux|windows|all] [--include-kpi] [--version demo-6]
```

Das Paket (`dist/FAQ-Bot-<Version>-<Ziel>.zip`) enthält:

- `app/` (Quellen, ohne Tests/Caches) — der Bot selbst,
- `evaluation/` + `tuning_config.yaml` — für eigene Eval-/Tuning-Läufe,
- `eval/data/golden_dataset.csv` (Demo-Golden-Set),
- `eval/output/runs.seed.db` — **Seed**-Run-DB (Dashboard-Startwert;
  bewusst nicht als `runs.db`, siehe Abschnitt 3),
- `data/faq.csv` — gefilterte Demo-Quelle (WLAN-Passwort-Zeilen werden
  beim Bau ausgeschlossen),
- `install_state.py`, Plattform-Skripte, READMEs, `.env.example`,
  `content_config.yaml`, `requirements.txt`, optional KPI-Fallback.

Nach Struktur- oder Verhaltensänderungen, die ins Paket gehören, immer
beide Zielformate bauen und das Paket mindestens einmal in einem
frischen Temp-Verzeichnis installieren (Abschnitt 5).

## 2. Demo installieren

Endanwender-Ablauf (steht auch im Paket-README):

```powershell
# Windows: entpacken, dann im Paketordner
.\setup.ps1                 # venv + Abhängigkeiten + Update-Check
.\setup.ps1 -PullModels -InitializeFaq   # mit laufendem Ollama
.\start.ps1                 # Server auf 127.0.0.1:8000
```

```bash
# Linux/macOS
bash setup.sh
bash setup.sh --pull-models --initialize-faq
bash start.sh
```

`setup` ist idempotent: bestehende `.env` und venv bleiben erhalten, der
Seed wird nur bei fehlender `runs.db` übernommen, und der
Installations-Check (Abschnitt 3) läuft bei jedem Aufruf. Länger laufende
Setup-Schritte zeigen ihren Status und die verstrichene Zeit; native
Ausgaben der Unterprogramme werden weiterhin angezeigt.

## 3. Update statt Neuinstallation

Ein Update einer bestehenden Installation:

1. Neues Paket **in denselben Ordner entpacken** (überschreiben).
   Lokale `.env`, `data/` (FAQ + Chroma) und `eval/output/runs.db`
   bleiben erhalten — die Seed-DB liegt im Paket als `runs.seed.db` und
   wird vom Entpacken nicht zur echten DB.
2. `setup.ps1` bzw. `setup.sh` erneut ausführen. Der eingebaute
   Status-Check (`install_state.py`, kein Ollama nötig) prüft:

   - **Run-DB-Schema**: älter als der Code → Migration läuft beim ersten
     Öffnen automatisch (idempotente ALTER-Migrationen, Run-DB-Design
     `docs/eval-run-db-design.md`). **Neuer** als der Code → Abbruch
     (Exit 3, Downgrade nicht unterstützt; neuere Paketversion nutzen).
   - **Chroma-Quell-Fingerprint**: Collection-Metadaten
     (`faq_source_fingerprint`) gegen die aktuelle `data/faq.csv`.
     Abweichung (Exit 2) → Hinweis, `-InitializeFaq` auszuführen; der
     Import ist inkrementell (nur neue/geänderte Entry-IDs werden
     embedded, veraltete gelöscht).

   Exit-Codes: `0` aktuell · `1` interner Fehler · `2` Chroma-Handlungs-
   bedarf · `3` Run-DB-Downgrade. Das Skript ist einzeln aufrufbar:
   `python install_state.py` im Paket-Root.

**Grenze:** Ein Wechsel des Embedding-Modells oder des Distanz-Space ist
nicht automatisch erkennbar (Chroma meldet `hnsw:space` nicht zurück) —
beides ist konventionsmäßig an den Collection-Namen gekoppelt und
erfordert einen vollen Rebuild (`data/chroma` entfernen, neu indizieren).

## 4. Seed-Run-DB neu bauen

Die Seed-DB (Dashboard-Startwert frischer Installationen) wird
unabhängig vom Development-Stand gebaut — alle Eingaben sind Parameter,
die übrige Konfiguration kommt aus einer Referenz-Datei (Default:
`.env.example` = die Paket-Konfiguration), nicht aus der Dev-.env:

**Windows (PowerShell):**

```powershell
powershell -File deployment\scripts\Build-SeedDb.ps1 `
    -FaqSource ..\data\DB-Input\demo_faq.csv `
    [-GoldenDataset ..\eval\data\golden_dataset.csv] `
    [-Profile R3.1] [-WithLoadtest] [-DryRun]
```

**Linux/macOS (Bash):**

```bash
bash deployment/scripts/build-seed-db.sh --faq-source ../data/DB-Input/demo_faq.csv \
     [--golden-dataset ..] [--profile R3.1] [--with-loadtest] [--dry-run]
```

Ablauf: (1) Demo-KB in einen Temp-Workspace indexieren, (2) Quality-Eval
mit Profil-Overlay gegen die Seed-DB im Workspace, (3) optional
Quick-Loadtest gegen einen temporär gestarteten Server. Das Ergebnis
landet als **`runs.db.candidate`** — die bestehende
`eval/output/demo-seed/runs.db` wird nie überschrieben. Freigabe =
Kandidat prüfen (`compare --tag Seed` bzw. Dashboard), dann manuell
umbenennen und das Paket neu bauen.

Länger laufende Indexierungs-, Eval- und Loadtest-Schritte melden ihren
Status samt Laufzeit; beim optionalen Serverstart wird die Wartezeit bis zur
Bereitschaft angezeigt.

Erster echter Lauf: prüfen, dass der `config_hash` des Seed-Laufs zur
Paket-`.env` passt (Referenz-Konfiguration ist `.env.example`; beim
Dashboard-Produktiv-Vergleich sonst Fehlassoziation).

Braucht Ollama mit dem Embedding-Modell. `-WithLoadtest` startet den
Server selbst (Port 8000 muss frei sein).

## 5. Pfade (Code/Daten-Trennung)

Pfade im Paket sind relativ zum Installationsordner, können aber
außerhalb zeigen — nützlich, wenn Daten getrennt vom Code liegen sollen
(z. B. eigenes Volume, Backup-Partition):

| Was | Stellschraube | Default |
|---|---|---|
| FAQ-Quelldatei | `FAQ_INPUT_FILE` (.env) | `./data/faq.csv` |
| Chroma + Zentroiden | `DB_PATH` (.env) | `./data/chroma` |
| Eval-Run-DB | `EVAL_RUNS_DB` (Env-Var) | `eval/output/runs.db` |
| Golden-Set (Eval) | `GOLDEN_DATASET_FILE` (Env-Var) | `eval/data/golden_dataset.csv` |
| Loadtest-Workload | `LOADTEST_WORKLOAD_FILE` (Env-Var) | `eval/data/synthetic_load_workload.csv` |

Ein „Installationspfad für den Bot selbst" ist bewusst kein Parameter —
das Paket wird entpackt, wo es liegen soll; alle Skripte sind
paketrelativ, was den Update-Flow (Abschnitt 3) trägt.

## 6. Deployment-nahe Tests

- **Unit:** `tests/Unit/test_install_state.py` — Schema-Migration,
  Downgrade-Ablehnung, Fingerprint-Match/Mismatch/fehlend, Space-Abweichung
  (läuft ohne Ollama): `python -m pytest tests/Unit/test_install_state.py`
- **Nach dem Paketbau** (Rauchpfad, ~10 min mit Ollama): Paket in ein
  frisches Temp-Verzeichnis entpacken → `setup` (Seed-Übernahme +
  Update-Check beobachten) → `-PullModels -InitializeFaq` → `start` →
  eine bekannte FAQ über `POST /chat/quick` prüfen → `install_state.py`
  muss Exit 0 liefern.
- **Update-Pfad testen:** obigen Smoke-Ordner behalten, Paket mit
  geänderter `data/faq.csv` darüber entpacken, `setup` erneut → der
  Check muss Fingerprint-Mismatch melden und `-InitializeFaq` den
  inkrementellen Import zeigen (nur geänderte Entries werden embedded —
  in den Logs sichtbar).
- **Live-Tests mit echter Infrastruktur** (HTTPS/Proxy, Entra-OIDC,
  Teams-Kanal): bewusst kein Bestandteil des Paket-Smoke; sie sind als
  Schritte 1–3 in `todo.md` §4 mit jeweiligen Test-Dateien gelistet.

## 7. Verweise

- Paket-README (Endnutzer): `deployment/demo/README.md`
- IT-Betrieb: `docs/anleitung-it-betrieb.md` · Betrieb: `docs/betrieb.md`
- Konfiguration (alle Stellschrauben): `docs/konfiguration.md`
- Run-DB-Design inkl. Migrationsnotizen: `docs/eval-run-db-design.md`
- Offene Deployment-Punkte: `docs/todo.md` (§3.3, §4)
