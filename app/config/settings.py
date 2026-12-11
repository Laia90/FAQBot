from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings populated from environment variables and ``.env``."""

    app_name: str = "FAQ-Bot"
    # Versions-Konvention: MINOR-Bump (drittes Feld: Abweichung fein) vor
    # jedem Tuning-/Eval-Lauf, wenn sich Verhalten oder Konfiguration geändert
    # haben — der operative Wert steht in der .env (überschreibt diesen
    # Fallback). Die Run-DB (eval/output/runs.db) joint Quality- und
    # Loadtest-Runs über app_version + config_hash — eine nicht erhöhte
    # Version macht Läufe fälschlich vergleichbar. Der code_digest in der DB
    # warnt zusätzlich, wenn der Quellcode sich bei gleicher Version geändert
    # hat.
    app_version: str = "0.3.0"

    # Rollenbasierte Authentifizierung. Backend: off (Dev/Eval-Bypass, volle
    # Rollen) | mock (X-Mock-Identity-Header, Tests) | oidc (Microsoft Entra,
    # Adapter in app/auth/oidc.py) | ldap (AD-Bind, Adapter folgt). Router
    # hängen nur an require_roles — ein Backendwechsel ist reine Konfiguration.
    AUTH_BACKEND: str = "off"
    # Entra/OIDC-Konfiguration — nur relevant bei AUTH_BACKEND=oidc.
    AZURE_TENANT_ID: str = ""
    AZURE_CLIENT_ID: str = ""
    AZURE_CLIENT_SECRET: str = ""
    AZURE_REDIRECT_URI: str = ""
    # Optional: JSON-Mapping Entra-Gruppen-Object-IDs → App-Rolle, z.B.
    # {"<guid>": "admin"}. App-Roles aus dem roles-Claim gelten immer;
    # dieses Mapping ergänzt Rollen für Setup ohne App-Roles.
    AZURE_GROUP_ROLE_MAP: str = ""
    # Signatur-Schlüssel der Session-Cookies (Portal-Login). Leer = zufällig
    # pro Prozessstart (Sessions überleben dann keinen Neustart — Dev ok,
    # für Produktion setzen).
    AUTH_SESSION_SECRET: str = ""

    # Reverse Proxy / HTTPS (Phase D vorbereitet, siehe app/middleware/proxy.py).
    # TRUST_PROXY_HEADERS=true: X-Forwarded-Proto/-For des Proxy übernehmen
    # (App nur vom Proxy erreichbar halten, sonst sind Header fälschbar).
    # ENFORCE_HTTPS=true: Plain-HTTP → 301 auf https, Session-Cookies Secure,
    # HSTS-Header. TLS terminiert der Proxy (Standard) → beides zusammen
    # aktivieren (sonst Redirect-Schleife); terminiert die App selbst TLS,
    # reicht ENFORCE_HTTPS allein.
    TRUST_PROXY_HEADERS: bool = False
    ENFORCE_HTTPS: bool = False

    # Teams-Bot-Kanal (Bot Framework). TEAMS_BOT_AUTH: off (Entwicklung/
    # Playground — Requests werden nicht auf MSA-Token geprüft) | required
    # (Produktion: Signatur + Issuer/Audience gegen die Bot-Framework-
    # OpenID-Keys prüfen; benötigt TEAMS_MICROSOFT_APP_ID).
    TEAMS_BOT_AUTH: str = "off"
    # App-ID der Azure-Bot-Registrierung (Audience des MSA-Tokens).
    TEAMS_MICROSOFT_APP_ID: str = ""
    # Typing-Activity an den Kanal schicken, bevor die Pipeline läuft.
    TEAMS_TYPING_INDICATOR: bool = True
    # Experimentell: Request sofort quittieren, Pipeline im Hintergrund
    # ausführen und die Reply proaktiv nachschieben (löst das 5s-Budget-
    # Problem; erst mit echtem Kanal verifizieren, default aus).
    TEAMS_ASYNC_REPLY: bool = False
    # Nur mit TEAMS_ASYNC_REPLY: zuerst „Antwort folgt"-Karte senden und
    # diese nach Pipeline-Abschluss per PUT durch die Antwort-Karte ersetzen
    # (keine zweite Nachricht). Scheitert das Update, Fallback auf POST.
    TEAMS_LOADING_CARD: bool = False
    # Query-Vorfilter am Teams-Eingang (Teil des Injection-Schutzes):
    # längere Fragen und solche mit Steuerzeichen werden nicht verarbeitet.
    TEAMS_MAX_QUERY_LENGTH: int = 500

    # Query-Logging (Injection-Analyse / Tester-Sessions): off (nichts
    # schreiben, Datenschutz-Default) | suspicious (nur vom Vorfilter
    # markierte Queries mit Reason-Codes) | on (alle Queries — nur für
    # organisierte Tester-Sessions). Ziel: JSONL unter QUERY_LOG_FILE.
    QUERY_LOGGING: str = "off"
    QUERY_LOG_FILE: str = "./logs/queries.jsonl"

    # Rate-Limiting pro Kanal (in-memory, fixed window): Requests pro Minute
    # je Client (Portal: Auth-Principal, Teams: Absender-ID). 0 = aus.
    RATE_LIMIT_PORTAL_PER_MIN: int = 0
    RATE_LIMIT_TEAMS_PER_MIN: int = 0

    # OpenAPI-Schema-/Dokumentations-Endpoints (/docs, /redoc,
    # /openapi.json). In Produktion aus (keine Angriffs- und
    # Aufklärungsfläche); lokal praktisch zum Erkunden.
    ENABLE_OPENAPI_DOCS: bool = True

    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "gemma:2b"
    ollama_num_threads: str = "4"
    OLLAMA_NUM_CTX: str = "2048"
    OLLAMA_KEEP_ALIVE: int = -1

    # Embedding-Modell für Chroma-Zugriffe und Zentroiden (Wechsel erfordert
    # DB-Rebuild + Centroid-Rebuild; der CentroidStore invalidiert sich
    # selbst über den embedding_model-Check).
    EMBEDDING_MODEL: str = "nomic-embed-text"

    # Optionale Task-Instruktion für QUERY-Embeddings (Qwen3-Embedding,
    # asymmetrisches Retrieval: Instruktion nur auf der Query-Seite, KB-
    # Embeddings bleiben uninstruiert → KEIN DB-/Centroid-Rebuild nötig).
    # Leer = deaktiviert. Änderung = Hard Signal → Eval-Cache-Rebuild.
    EMBEDDING_QUERY_INSTRUCTION: str = ""

    log_level: str = "INFO"

    FAQ_INPUT_FILE: str = "../data/DB-Input/Tabelle_Chatbotfragen.csv"
    CONTENT_CONFIG_FILE: str = "./content_config.yaml"

    NUMBER_OF_TURNS: int = 5

    CHROMA_COLLECTION: str = "faq-bot"
    CHROMA_TEMP_PATH: str = "./temp_qa_db"
    DB_PATH: str = "../data/chroma"          # Wurzel der lokalen Wissensdatenbank (Chroma-Ordner, Zentroiden)
    EVAL_RUNS_DB: str = "../eval/output/runs.db"  # optionale Run-DB fürs Dashboard

    # --- Drei separate KB-Datenbanken für den Maintenance-Workflow ---
    # Working-DB: Iteratives Bearbeiten durch KB-Maintainer (nie identisch mit Produktion)
    KB_WORKING_PATH: str = "../data/chroma-working"
    KB_WORKING_COLLECTION: str = "faq-kb-working"
    # Staging-DB: Fertiger Kandidaten-Stand vor Produktiv-Update
    KB_STAGING_PATH: str = "../data/chroma-staging"
    KB_STAGING_COLLECTION: str = "faq-kb-staging"
    # Produktion-DB: Live-System, wird vom Chat genutzt
    KB_PRODUCTION_PATH: str = "../data/chroma"
    KB_PRODUCTION_COLLECTION: str = "faq-kb-production"

    # Beim Kopier-Befehl (Working→Staging, Staging→Produktion) mit Einträgen umgehen,
    # die in der Quelle gelöscht wurden:
    # "deprecate" = Eintrag im Ziel nicht physisch löschen, aber status='deprecated' setzen
    # "delete"    = Eintrag physisch aus der Ziel-Collection entfernen
    # Default im Code: deprecate; .env sollte auf delete gesetzt werden, falls gewünscht.
    KB_COPY_ON_DELETE_MODE: str = "deprecate"

    # Query-Seitige Facetten-Klassifikation über Zentroide (Cascade).
    CENTROID_FILE_NAME: str = "centroids.json"   # liegt unter DB_PATH
    CENTROID_CONFIDENCE_FLOOR: float = 0.30      # nötige Cosine-Ähnlichkeit zum Top-Label
    CENTROID_CONFIDENCE_MARGIN: float = 0.05     # nötiger Abstand Top1 - Top2
    CENTROID_DM_FALLBACK: bool = True            # unsichere Facetten: ein Decision-Model-Call
    CENTROID_FACET_WEIGHTS: list[float] = [0.0]  # ein Gewicht pro centroid_facets-Eintrag (Reihenfolge); 0 = Feature aus
    CENTROID_MATCH_BONUS: float = 0.15
    CENTROID_MATCH_PENALTY: float = 0.10

    RAG_TOP_K: int = 5
    RAG_MIN_SCORE: float = 0.3
    RAG_MIN_SCORE_GAP: float = 0.1
    # Eigener Schwellwert-Satz des generativen Pfads (/chat, /chat/stream):
    # ContextGate mit anderer Semantik als das Quick-Pfad-Gate — min_score
    # ist Hart-Reject-Floor (kein plausibler Kandidat → Fallback ohne
    # LLM-Call), min_gap ist Relevanz-Fenster/Trimm (Ambiguität bleibt im
    # Kontext, das LLM beurteilt Relevanz selbst). None = fällt auf den
    # Quick-Pfad-Schwellwert zurück. Noch NICHT getunt — Tuning erst mit
    # einer Evaluierung des generativen Pfads (docs/evaluation.md, Scope-Notiz).
    RAG_CHAT_MIN_SCORE: float | None = None
    RAG_CHAT_MIN_GAP: float | None = None
    # Eigener Schwellwert des FAQ-Health-Checks (Top-1/Top-2-Margin), bewusst
    # entkoppelt vom getunten Produktiv-Gate (RAG_MIN_SCORE_GAP).
    HEALTH_CHECK_MIN_MARGIN: float = 0.1

    INTENT_WEIGHT: float = 1.0
    INTENT_MATCH_BONUS: float = 0.15
    INTENT_MISMATCH_PENALTY: float = 0.1
    KEYWORD_WEIGHT: float = 0.0
    KEYWORD_MATCH_NORMALIZATION: float = 5.0
    DECISION_MODEL: str = "laya"
    DECISION_MODEL_WEIGHT: float = 0.3
    DECISION_MODEL_WEIGHTS: list[float] = [0.3]

    # Instruktions-Features (R7, DM-Ersatz): eine Task-Instruktion pro Aspekt
    # (embedding_aspect_instructions in content_config.yaml, gleiche Schlüssel
    # wie decision_model_prompts). Score = Cos-Ähnlichkeit zwischen instruiertem
    # Frage-Embedding und Kandidaten-Frage-Embedding; Schwellwert ± Margin
    # entscheidet Bonus / neutral / Penalty (Semantik wie Intent/Zentroid).
    # Eigene Gewichtsgruppe parallel zum DM — leere Liste = Feature aus.
    INSTRUCTION_ASPECT_WEIGHTS: list[float] = []
    INSTRUCTION_MATCH_THRESHOLD: float = 0.55
    INSTRUCTION_MATCH_MARGIN: float = 0.02
    INSTRUCTION_MATCH_BONUS: float = 0.15
    INSTRUCTION_MATCH_PENALTY: float = 0.10

    ENABLE_PROFILER: bool = False
    PROFILER_SAMPLE_RATE: float = 0.1
    PROFILER_OUTPUT_PATH: str = "../eval/output/Loadtest/load-profiler.html"
    PROFILER_OUTPUT_FORMAT: str = "html"
    PROFILER_RUN_ID: str | None = None
    

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide, cached runtime settings."""
    return Settings()
