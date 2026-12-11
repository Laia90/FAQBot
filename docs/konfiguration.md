# Konfiguration

Die Laufzeitkonfiguration kommt aus Umgebungsvariablen und der `.env`-Datei. Das Modell ist in `app/config/settings.py` definiert. `content_config.yaml` enthält regel- und textbezogene Einstellungen. Starte die App aus `code`, damit relative Pfade konsistent aufgelöst werden.

## `.env`

`.env.example` wird beim Erstellen des Windows-Demo-Pakets mitgegeben und enthält deshalb Paketpfade. Für eine Entwicklungs-Checkout erstellst du `.env` daraus und passt mindestens `FAQ_INPUT_FILE` und `DB_PATH` an die lokale Datenablage an. `.env` wird nicht eingecheckt.

| Variable | Bedeutung | Aktueller Standard |
|---|---|---|
| `APP_NAME` | Titel der FastAPI-Anwendung | `FAQ-Bot` |
| `OLLAMA_HOST` | Ollama-Serveradresse | `http://localhost:11434` |
| `OLLAMA_MODEL` | Modell für normale Chat-Antworten | `gemma:2b` |
| `OLLAMA_NUM_THREADS` | Threadanzahl für Modellaufrufe | `4` |
| `OLLAMA_NUM_CTX` | Kontextgröße der Modellaufrufe | `2048` |
| `LOG_LEVEL` | Python-Logstufe | `INFO` |
| `FAQ_INPUT_FILE` | Eingabe-CSV für FAQ-Import und Health Check | `../data/DB-Input/Tabelle_Chatbotfragen.csv` |
| `CONTENT_CONFIG_FILE` | YAML-Datei für Texte, Filter und Prompts | `./content_config.yaml` |
| `OLLAMA_KEEP_ALIVE` | Wie lange Ollama Modelle geladen hält (`-1` = dauerhaft) | `-1` |
| `NUMBER_OF_TURNS` | Maximale Gesprächshistorie in vollständigen Turns (jeweils eine User- und eine Assistant-Nachricht); `0` deaktiviert Conversation-Historie (die aktuelle Anfrage wird nur für die Antwortverarbeitung verwendet und danach nicht im Repository behalten) | `5` |
| `EMBEDDING_MODEL` | Embedding-Modell; Wechsel erfordert DB- **und** Zentroid-Rebuild | `qwen3-embedding:latest` (Code-Default in `settings.py`: `nomic-embed-text`) |
| `EMBEDDING_QUERY_INSTRUCTION` | Override für die Query-Task-Instruktion (Qwen3, asymmetrisches Retrieval). Nicht-leer = überschreibt die `content_config.yaml`; der Wert wird **nur** auf Query-Embeddings angewendet (KB-Embeddings uninstruiert → kein DB-Rebuild). Sonderwert `off` = erzwingt "aus" auch bei gesetztem YAML-Wert (für A/B-Arme). Leer = der `content_config.yaml`-Wert gilt (auch: aus). Änderung der **effektiven** Instruktion = Hard Signal → Eval-Cache-Rebuild | leer (YAML-Wert gilt, Standard dort: aus) |
| `DB_PATH` | Persistenter Chroma-Speicher (Chroma-Ordner und Zentroiden) | `../data/chroma` |
| `EVAL_RUNS_DB` | Read-only Run-DB-Pfad für das Eval-Dashboard | `../eval/output/runs.db` |
| `CHROMA_COLLECTION` | Name der persistenten Chroma-Collection | `faq-bot` |
| `CHROMA_TEMP_PATH` | Präfix/Pfad für temporäre QA-Collections | `./temp_qa_db` |
| `RAG_TOP_K` | Anzahl der Kandidaten für RAG-Kontext | `5` |
| `RAG_MIN_SCORE` | Mindestscore für regulären RAG-Kontext | `0.3` |
| `RAG_MIN_SCORE_GAP` | Mindestabstand der Quick-Chat-Top-Kandidaten | `0.1` |
| `CENTROID_FILE_NAME` | Dateiname der Zentroiden unter `DB_PATH` | `centroids.json` |
| `CENTROID_CONFIDENCE_FLOOR` | Nötige Cosine-Ähnlichkeit zum Top-Label | `0.30` |
| `CENTROID_CONFIDENCE_MARGIN` | Nötiger Abstand Top1 − Top2 der Label-Ähnlichkeiten | `0.05` |
| `CENTROID_DM_FALLBACK` | Unsichere Facetten per zusätzlichem DM-Call klassifizieren | `true` |
| `CENTROID_FACET_WEIGHTS` | Ein Gewicht je Eintrag in `centroid_facets`; `0` = Feature aus | `[0.0]` |
| `CENTROID_MATCH_BONUS` | Bonus bei passendem Facetten-Label | `0.15` |
| `CENTROID_MATCH_PENALTY` | Malus bei abweichendem Facetten-Label | `0.10` |
| `INTENT_WEIGHT` | Gewicht des Intent-Features | `1.0` |
| `INTENT_MATCH_BONUS` | Bonus für übereinstimmenden Fragetyp | `0.15` |
| `INTENT_MISMATCH_PENALTY` | Malus für abweichenden Fragetyp | `0.1` |
| `KEYWORD_WEIGHT` | Gewicht des Keyword-Features | `0.0` |
| `KEYWORD_MATCH_NORMALIZATION` | Normalisierung für Keyword-Treffer | `5.0` |
| `DECISION_MODEL` | Ollama-Decision-Modell | `laya` |
| `DECISION_MODEL_WEIGHTS` | Ein Gewicht je `decision_model_prompts`-Eintrag | `[0.3]` im Code-Default |
| `AUTH_BACKEND` | Auth-Backend: `off` (Entwicklung/Eval, alles offen), `mock` (`X-Mock-Identity`-Header für Tests), `oidc` (Microsoft Entra) | `off` |
| `AZURE_TENANT_ID` | Entra-Tenant-ID (nur bei `AUTH_BACKEND=oidc`) | leer |
| `AZURE_CLIENT_ID` | Entra-App-Registrierung: Client-ID | leer |
| `AZURE_CLIENT_SECRET` | Entra-App-Registrierung: Client-Secret | leer |
| `AZURE_REDIRECT_URI` | Redirect-URI des Portal-Logins | leer |
| `AZURE_GROUP_ROLE_MAP` | Optional: JSON-Mapping Entra-Gruppen-Object-IDs → App-Rolle (z. B. `{"<guid>": "admin"}`); Rollen aus dem Token-`roles`-Claim gelten immer zusätzlich | leer |
| `AUTH_SESSION_SECRET` | Signaturschlüssel der Session-Cookies (Portal-Login). Leer = zufällig pro Prozessstart; Sessions überleben dann keinen Neustart (Dev ok, für Produktion setzen) | leer |
| `INSTRUCTION_ASPECT_WEIGHTS` | Ein Gewicht je Eintrag in `embedding_aspect_instructions`; leere Liste oder `0`-Gewichte = Instruktions-Features aus | `[]` |
| `INSTRUCTION_MATCH_THRESHOLD` | Cos-Schwelle des Instruktions-Matches | `0.55` |
| `INSTRUCTION_MATCH_MARGIN` | Neutralzone um die Schwelle | `0.02` |
| `INSTRUCTION_MATCH_BONUS` | Bonus bei Match (Cos ≥ Schwelle + Margin) | `0.15` |
| `INSTRUCTION_MATCH_PENALTY` | Malus bei Mismatch (Cos ≤ Schwelle − Margin) | `0.10` |
| `QUERY_LOGGING` | Query-Logging: `off`, `suspicious` oder `on` | `off` |
| `QUERY_LOG_FILE` | Datei für explizite Query-Logs (JSONL) | `./logs/queries.jsonl` |
| `ENABLE_PROFILER` | Profiler aktivieren | `false` |
| `PROFILER_SAMPLE_RATE` | Anteil der profilierten Requests | `0.1` |
| `PROFILER_OUTPUT_PATH` | Zieldatei für Profiler-Ausgabe | `../eval/output/Loadtest/load-profiler.html` (Code-Default; `.env.example` überschreibt diesen Wert) |
| `PROFILER_OUTPUT_FORMAT` | Ausgabeformat | `html` |
| `PROFILER_RUN_ID` | Optionale ID für einen Profiling-Lauf | nicht gesetzt |

Die tatsächlichen Laufzeitwerte können durch `.env` oder Prozess-Umgebungsvariablen überschrieben werden. Im Demo-Paket sind `FAQ_INPUT_FILE=./data/faq.csv` und `DB_PATH=./data/chroma` passend zur Paketstruktur. Für den Quellcode-Checkout sind im Standardlayout typischerweise `FAQ_INPUT_FILE=../data/DB-Input/Tabelle_Chatbotfragen.csv` und `DB_PATH=../data/chroma` erforderlich. Überprüfe die Werte nach Änderungen an den Prompt-Einträgen.

### Query-Logging und Profiler

`QUERY_LOGGING=off` ist der datensparsame Standard und schreibt keine Fragen
in die Query-Log-Datei. `suspicious` schreibt nur vom Query-Vorfilter markierte
Fragen; `on` schreibt alle Fragen. Beide Modi enthalten den vollständigen
Fragetext und sind daher nur für kontrollierte Tests mit synthetischen oder
freigegebenen Testdaten gedacht. Für produktive Installationen `off` verwenden
und Laufzeitwerte aus `.env` und Prozessumgebung prüfen.

Der Profiler ist standardmäßig deaktiviert. Wenn er für interne Messungen
gezielt eingeschaltet wird, erfasst er Messdaten pro Request sowie optional
Prozessressourcen. Zu den Request-Metadaten gehören Endpunkt, Status,
Laufzeit und IDs aus den Headern `X-Run-ID`, `X-Case-ID` und `X-Request-ID`;
der Profiler speichert keinen Nachrichten- oder Fragetext. Profiler-Dateien
dennoch zugriffsbeschränkt ablegen und nach der Auswertung löschen.

Weitere Hinweise zur Datenminimierung und zum datenschutzbewussten Betrieb
stehen in [Datenschutz und Datenminimierung](datenschutz-und-datenminimierung.md).

### Score-Skala der Chroma-Collection (Cosine)

Neue Collections werden mit `hnsw:space: cosine` angelegt (`app/vectorstores/chroma.py`, `temp_chroma.py`); der gelieferte Score ist damit `1 − distance` = Kosinus-Ähnlichkeit in `[-1, 1]`. Der Space wird beim Anlegen festgelegt und kann nicht nachträglich geändert werden — bestehende L2-Collections müssen über `python -m evaluation.rebuild_collection` neu erzeugt werden. `RAG_MIN_SCORE`/`RAG_MIN_SCORE_GAP` und alle abgeleiteten Gate-Thresholds gelten nur für die jeweilige Score-Skala: Nach einem Collection-Wechsel (L2 ↔ Cosine) bzw. Modellwechsel immer neu tunen (siehe [Evaluationsläufe](evals.md#vergleichbarkeit-und-konventionen)).

### Gate des generativen Pfads (`RAG_CHAT_*`)

`RAG_CHAT_MIN_SCORE` / `RAG_CHAT_MIN_GAP` steuern das **ContextGate** des generativen Pfads (`/chat`, `/chat/stream`) — mit bewusst anderer Semantik als das getunte Quick-Pfad-Gate (`RAG_MIN_SCORE`/`RAG_MIN_SCORE_GAP`, `app/quality/answerability/answerability_gate.py`):

- `RAG_CHAT_MIN_SCORE` ist ein **Hart-Reject-Floor** (`app/quality/answerability/context_gate.py`): Nur wenn *kein* Kandidat plausibel ist (Top-Score unter dem Floor), wird der Kontext verworfen. Der ChatService antwortet dann direkt mit dem Standard-Fallback (`content_config.yaml` → `standard_fallback`) — ohne LLM-Call.
- `RAG_CHAT_MIN_GAP` ist ein **Relevanz-Fenster/Trimm**, keine Ambiguitäts-Ablehnung: Kandidaten, die weiter als das Fenster unter dem Top liegen, fliegen aus dem Prompt. Ambige Kandidaten nahe am Top bleiben bewusst im Kontext — das LLM beurteilt die Relevanz selbst (gestützt durch die Honesty-Anweisung im System-Prompt).

Leer/nicht gesetzt = Rückfall auf `RAG_MIN_SCORE` / `RAG_MIN_SCORE_GAP`. Die Werte sind **noch nicht getunt** — Tuning erst mit einer Evaluierung des generativen Pfads (Kontext-Hit-Rate, Antwortkorrektheit, No-Answer-Ehrlichkeit; Scope-Notiz in `docs/evaluation.md`). Der Reranker läuft im generativen Pfad mit demselben Feature-Set wie im Quick-Pfad (`app/dependencies/chat.py`); im Live-Betrieb gehen nur die aktiven Prompts (Gewicht ≠ 0) in den DM-Call.

### Decision-Model-Gewichte

`DECISION_MODEL_WEIGHTS` wird als JSON-Zahlenliste geschrieben. Anzahl und Reihenfolge müssen mit den Einträgen in `decision_model_prompts` übereinstimmen. Das erste Gewicht gehört zum ersten YAML-Eintrag, das zweite zum nächsten usw.

```dotenv
DECISION_MODEL_WEIGHTS=[0.3,0.3,0.3,0.3]
```

Bei abweichender Anzahl bricht die Abhängigkeitskonfiguration mit einem `ValueError` ab. Beim Hinzufügen, Entfernen oder Umsortieren eines Decision-Prompts deshalb auch `.env` und die Deployment-Vorlage `.env.example` anpassen und die Reranker-Tests ausführen.

### Instruktions-Features (DM-Ersatz, R7)

`embedding_aspect_instructions` (benannte Aspekte wie `decision_model_prompts`) aktiviert je Aspekt ein Reranker-Feature ohne Decision-Model: Die Query wird **mit** der Aspekt-Instruktion embedded, die Kandidaten-Fragen tragen ihr festes, uninstruiertes Embedding. Aus der Cos-Ähnlichkeit der beiden entsteht ein Bonus/Penalty-Score über `INSTRUCTION_MATCH_THRESHOLD` ± `INSTRUCTION_MATCH_MARGIN` (dazwischen neutral). Ein leeres/fehlendes Aspekt-Dictionary = Feature aus. `INSTRUCTION_ASPECT_WEIGHTS` ist positional wie `DECISION_MODEL_WEIGHTS`. Ein Instruktions-Textwechsel ist ein Hard Signal → Eval-Cache-Rebuild; die Kandidaten-Embeddings sind instruktionsunabhängig (kein DB-Rebuild).

### Zentroid-Facetten

`centroid_facets` (Reihenfolge in der YAML = Reihenfolge der Gewichte in `CENTROID_FACET_WEIGHTS`, Gewicht `0` = Feature inaktiv) klassifiziert die Nutzer-Query pro Facette über Zentroiden. Die Zentroiden werden beim DB-Update automatisch aus den Frage-Embeddings der Wissensbasis neu berechnet (`CENTROID_FILE_NAME` unter `DB_PATH`). Je Facette:

- `metadata_key`: FAQ-Feld bzw. Metadata-Schlüssel, dessen Label mit der Query-Klassifikation verglichen wird (z. B. `question_type`, `subjects`).
- `fallback`: Label, wenn keine Klassifikation möglich ist.
- `multi_label: true`: Facette kann mehrere Labels tragen (Teil-Treffer flankiert den Score).
- `dm_prompt`: Frage an das Decision-Model für den Kaskaden-Fallback (`CENTROID_DM_FALLBACK`), falls Zentroid-Ähnlichkeit unter `CENTROID_CONFIDENCE_FLOOR` bzw. mit Abstand unter `CENTROID_CONFIDENCE_MARGIN` unsicher ist.

### Reverse Proxy / HTTPS (Phase D vorbereitet)

Beide Flags stehen in der `.env` und sind default aus — der Code
(`app/middleware/proxy.py`) ist vollständig vorbereitet, aktiviert wird
rein über Konfiguration, sobald der Reverse Proxy steht:

- `TRUST_PROXY_HEADERS=True`: übernimmt `X-Forwarded-Proto` / `X-Forwarded-For`
  des Proxy als effektives Scheme / Client-IP. Voraussetzung: die App ist nur
  vom Proxy erreichbar (Bind auf `127.0.0.1` oder Firewall), sonst sind die
  Header vom Client fälschbar.
- `ENFORCE_HTTPS=True`: leitet Plain-HTTP per 301 auf https um, sendet
  Session-Cookies nur noch mit `Secure`-Flag und setzt einen HSTS-Header.

TLS terminiert standardmäßig der Proxy → **beide Flags zusammen** aktivieren
(ohne Proxy-Header-Wissen würde der Redirect jeden weitergeleiteten
HTTP-Request endlos umleiten). Terminiert die App selbst TLS
(`uvicorn --ssl-keyfile`), reicht `ENFORCE_HTTPS` allein. Live-Tests gegen
die echte Proxy-Umgebung: `tests/Integration/test_https_live.py`
(aktiviert mit `HTTPS_INTEGRATION=1`).

## `content_config.yaml`

Die derzeit von der App verwendeten Schlüssel sind:

| Schlüssel | Zweck |
|---|---|
| `standard_fallback` | Quick-Chat-Text bei keiner akzeptierten FAQ-Antwort |
| `fragetyp_filter` | Geordnete Regex-Muster für die Intent-/Fragetyp-Erkennung |
| `fragetyp_fallback` | Fragetyp, wenn kein Filter passt |
| `decision_model_prompts` | Benannte Decision-Aufgaben; Reihenfolge bestimmt die Gewichtszuteilung |
| `centroid_facets` | Query-seitige Facetten-Klassifikation über Zentroiden; Reihenfolge bestimmt die `CENTROID_FACET_WEIGHTS`-Zuteilung |
| `embedding_query_instruction` | Task-Instruktion für die Frage-Embeddings (Qwen3, asymmetrisches Retrieval). Leer = aus; DE/EN-Vorschläge stehen als Kommentar in der Datei. Die ENV `EMBEDDING_QUERY_INSTRUCTION` überschreibt (`off` erzwingt "aus") |
| `embedding_aspect_instructions` | Benannte Aspekt-Instruktionen für die Instruktions-Features (R7, DM-Ersatz); Reihenfolge bestimmt die `INSTRUCTION_ASPECT_WEIGHTS`-Zuteilung. Leer/fehlend = aus |

Fallbacks und Texte, die im Chat erscheinen, sollten auf Deutsch formuliert sein. Decision-Prompts sind Anweisungen an das Modell und sollten sprachlich zu den Nutzerfragen passen.

**Hinweis zum aktuellen YAML:** Die Datei enthält zusätzlich `keine_antwort`, `decision_model_prompt` und `alt`. Diese Schlüssel werden vom aktuellen Anwendungscode nicht ausgewertet; für die Decision-Features ist `decision_model_prompts` maßgeblich. Verlasse dich nicht auf diese übrigen Felder, bevor sie im Code angebunden sind.

Regex-Filter werden in ihrer YAML-Reihenfolge geprüft. Nach Änderungen Beispiele für Treffer und Nicht-Treffer testen, da ein früher passender Filter die spätere Klassifikation beeinflussen kann.

## Nach Änderungen

- Änderungen an `.env` erfordern einen Neustart des App-Prozesses.
- Änderungen an `content_config.yaml` erfordern ebenfalls einen Neustart; Konfigurationen werden gecacht.
- Nach Änderungen an `FAQ_INPUT_FILE` den FAQ Health Check auf genau diese Datei ausführen, bevor der persistente Index aktualisiert wird.
- Einstellungen und Prompts anhand der [Evaluation](evaluation.md) vergleichen, statt nur einzelne Antworten zu beurteilen.
