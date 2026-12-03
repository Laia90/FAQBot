# Plan: Teams-Anbindung

Stand: 2026-12-02. Umsetzung erst nach Go-Ahead. Testersatz für Teams:
**m365agentsplayground** (`agentsplayground`, npm `@microsoft/m365agentsplayground`
0.2.28, lokal installiert unter `C:\Users\j.geiser\node\node-v24.19.0-win-x64`).

## Ausgangslage

- vorhanden: `app/api/teams.py` mit `POST /teams/messages`, handgestrickter
  `TeamsMapper` (liest `conversation`, `from`, `text` aus dem Bot-Framework-Activity-Payload),
  `TeamsService` → `ChatService.ask` (Quick-Pfad). Kein Bot-SDK, keine
  Protokoll-Antwort (der Endpoint gibt einen eigenen Body zurück, kein
  Reply-Activity-Format).
- kein `botbuilder-python` in requirements — und voraussichtlich **nicht
  kompatibel mit Python 3.14** (SDK-Lag). Deshalb: **minimaler eigener
  Bot-Framework-Adapter** statt SDK; bei SDK-Support für 3.14 neu bewerten.
- Produktion kommt ohne Chat-UI aus: Azure Bot Service → Teams (Adaptive
  Cards statt HTML-Antworten).

## Phase A — Protokollkonformer Bot-Endpoint + Playground (lokale Testbasis)

1. `TeamsMapper` zum vollständigen Activity-Mapping ausbauen:
   - Filter: nur `type == "message"` und Nicht-Bot-Sender (Echobotschleife
     vermeiden); andere Activity-Typen mit `200` + leerem Body quittieren.
   - Eingang: `text`, `conversation.id`, `from.{id,name}`, `serviceUrl`,
     `recipient.id`, `conversationId` in Konversationshistorie (aktuell
     `NUMBER_OF_TURNS=0` — bleibt zunächst so).
2. Antwort als Bot-Framework-**Reply-Activity** (`type: "message"`,
   `from` = Bot, `conversation`/`recipient` gespiegelt, `text` +
   `attachments`), nicht als freier JSON-Body.
3. Quick-Pfad konsequent: `/teams/messages` ruft den Quick-Chat-Service
   (gleiche Kette wie `/chat/quick`), nicht den generativen Pfad.
4. Tests: Unit-Tests für Mapper/Protokoll (Echotest, Fremd-Typen,
   Attachment-Form), ohne echte `.env`-Abhängigkeit.
5. Verifikation mit dem Playground: App starten, Playground auf
   `http://localhost:<port>/teams/messages` verbinden, produktive Fragen
   stellen. (Annahme: Playground spricht das Bot-Framework-Protokoll lokal
   ohne Azure-Registrierung — wird beim ersten Anlauf verifiziert; falls er
   einen App-ID/Password-Handshake erwartet, lokal mit Dummy-Credentials
   und abgeschalteter Token-Validierung arbeiten.)

Ergebnis von Phase A: ein lokal voll testbarer Teams-Bot mit der
produktiven Quick-Pipeline — ohne Azure, ohne IT-Abhängigkeit.

- **Phase-A-Befunde (2026-12-02, umgesetzt):**
- Arbeitsmodus: **Default (Connector-Versand via `serviceUrl`)** — wie in
  echtem Teams/Azure. Der gemockte Connector des Playgrounds nimmt Replies
  für über die UI registrierte Conversations an; UI-Chats im Default-Modus
  sind verifiziert. Synthetische Conversations (ohne UI-Session) werden mit
  `ConversationNotFound`/`UserNotFound` abgewiesen — dafür existiert als
  Test-Alternative **`--delivery-mode expectReplies`** (Reply-Activities im
  HTTP-Response-Body, verpackt als `{"activities": [...]}`, das Feld liest
  der Playground; nackter Activity-Body nur als Fallback bei fehlender
  `serviceUrl`). Der Endpoint unterstützt beide Modi; End-to-End gegen die
  laufende App in beiden Richtungen verifiziert.
- Für die UI-Session im Playground: Playground mit
  `agentsplayground start --app-endpoint http://localhost:8000/teams/messages
  --channel-id emulator` starten (Default-Modus), UI unter
  `http://localhost:56150`.

## Phase B — Adaptive Cards für die Antwort

1. Antwortkarte: Frage/Bestätigung, Quellen (Entry-IDs/Titel), ggf.
   „keine passende Antwort"-Variante des Fallbacks als eigene Karte.
2. `TeamsResponse` um strukturierte Quellen erweitern (aus dem
   Quick-Chat-Ergebnis vorhanden); Mapper baut das Adaptive-Card-JSON.
3. Karte im Playground prüfen (Rendering-Abweichungen Emulator vs. Teams
   als bekanntes Restrisiko notieren).

## Phase C — 5s-Budget (Stand: ohne Tenant weitgehend umgesetzt)

- Problem: Azure Bot Service erwartet schnelle HTTP-Antworten; die
  Quick-Pipeline liegt im Sekundenbereich, aber P95-Spitzen (z. B.
  CENTROID_DM_FALLBACK) können das Budget reißen.
- Umgesetzt und getestet (Fake-Kanal-E2E, `tests/Integration/
  test_teams_fake_channel.py`): sofortige 200-Quittung + `typing`-Activity,
  Pipeline im Hintergrund, proaktiver Reply über die serviceUrl
  (`TEAMS_ASYNC_REPLY`); optional „Antwort folgt"-Platzhalter-Karte, die per
  PUT durch die Antwort-Karte ersetzt wird (`TEAMS_LOADING_CARD`, Fallback
  auf neue Nachricht). Was der Fake-Kanal nicht beweisen kann: echtes
  proaktives Messaging gegen Azure/Teams (Auth am Connector) — Rest von C
  ist damit an D gekoppelt.
- Load-Profiler: Rate-Limits/Retry-Verhalten des Kanals erst messen, wenn
  der echte Kanal (Phase D) steht; bis dahin bleibt der HTTP-Loadtest
  (R4.1) die Latenzreferenz.

## Phase D — Produktion (mit der IT)

1. Hosting: Bot auf Firmenserver (dort auch Ollama), Reverse Proxy mit
   HTTPS; Azure Bot Service als Kanal dazwischen (Messaging-Endpoint zeigt
   auf den Server). Alternative Tunneling-Varianten nur für Tests.
2. Azure-Registrierung (App-ID/Secret bzw. Managed Identity) über die IT
   beantragen; Teams-Kanal im Azure Bot Service aktivieren.
3. Bot-Framework-Auth: eingehende Requests auf MSA-Token prüfen
   (OpenID-Key-Validierung; eigener kleiner Validator oder — sobald
   Python-3.14-kompatibel — `botbuilder-python`).
4. `/teams/messages` aus der Portal-Auth ausnehmen (Bot-Kanal authentifiziert
   sich über das Bot-Framework-Token, nicht über die Session); Rollen-Mapping
   `from.aadObjectId` → interne Rollen klären.
5. Rate-Limits/Retries des Kanals im Loadtest mittesten; Monitoring über
   Run-DB/Health-Checks wie gehabt.

## Reihenfolge und Abhängigkeiten

A (Protokoll + Playground) → B (Adaptive Cards) → D (Azure/IT, parallel
möglich: Registrierung früh beantragen) → C (async/proaktiv, erst mit D
sinnvoll testbar). Nach A ist der Bot schon lokal demo- und testfähig.

## Offene Punkte

- Playground-Verhalten bei `serviceUrl`/proaktiven Nachrichten erst in
  Phase A praktisch verifizieren.
- Datei-Transport (Anhänge hochladen statt Inline-Karten) erst klären, wenn
  ein Anwendungsfall dafür benannt ist — aktuelle Antworten passen in Karten.
- Konversationshistorie (`NUMBER_OF_TURNS=0`): Mehr-Turn-Führung über Teams
  ist ein separater Schritt, kein Teil dieses Plans.
