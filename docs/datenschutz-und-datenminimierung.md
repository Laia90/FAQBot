# Datenschutz und Datenminimierung

Der FAQ-Bot ist für Fragen zu einer Wissensbasis gedacht, nicht für die
Verarbeitung personenbezogener Daten. Die Anwendung erzwingt diese fachliche
Grenze nicht und kann keine rechtliche Datenschutzkonformität garantieren.
Betreiber müssen Datenflüsse, Rechtsgrundlage, Informationspflichten,
Aufbewahrung und Zugriffsschutz für ihre konkrete Installation prüfen.

## Vor dem Betrieb

- **Keine personenbezogenen Daten eingeben oder importieren.** Die FAQ-
  Wissensbasis und Testfälle dürfen keine realen Namen, Kontaktdaten,
  Beschäftigtenkennungen oder sonstige personenbezogene Inhalte enthalten.
  Auch freie Chat-Eingaben können unerwartet solche Daten enthalten; der Bot
  validiert nicht, ob eine Frage personenbezogen ist.
- **Modelle lokal betreiben.** `OLLAMA_HOST` muss auf einen vom Betreiber
  kontrollierten lokalen Ollama-Dienst zeigen. Der Code erzwingt keinen
  lokalen Host. Chat-Fragen und Embeddings werden an den konfigurierten
  Ollama-Dienst übertragen; prüfen Sie Netzwerkzugriff, Modell- und
  Dienstkonfiguration, bevor Sie die Anwendung produktiv einsetzen.
- **Produktiv möglichst wenig protokollieren.** `QUERY_LOGGING=off` belässt
  das explizite Query-Logging ausgeschaltet. `suspicious` und `on` speichern
  Fragetext vollständig und gehören nur in kontrollierte Tests mit
  synthetischen oder ausdrücklich freigegebenen Testdaten.
- **Profiler ausgeschaltet lassen.** `ENABLE_PROFILER=false` ist der
  Code-Default. Für interne Last- oder Latenzmessungen kann er gezielt
  eingeschaltet werden; Profiler-Ausgaben enthalten Request- und
  Ressourcenmetadaten, aber keinen Nachrichtenkörper. Beschränken Sie Zugriff
  und Aufbewahrung der erzeugten Dateien und schalten Sie den Profiler danach
  wieder aus.
- **Konfiguration verifizieren.** Werte aus `.env` und Prozessumgebung
  überschreiben Code-Defaults. Prüfen Sie vor dem Start mindestens
  `OLLAMA_HOST`, `QUERY_LOGGING`, `ENABLE_PROFILER`, `AUTH_BACKEND` und
  `ENFORCE_HTTPS`. Details stehen in [Konfiguration](konfiguration.md).

## Welche Daten die Anwendung verarbeitet

| Bereich | Verhalten und Betreiberhinweis |
|---|---|
| Standard-Logs | Das RAG-Service-Logging schreibt den Fragetext nicht mehr. Die Request-Middleware protokolliert Request-ID, Methode, Endpunkt, Status und Dauer. Ausnahmen, Webserver, Reverse Proxy, Betriebssystem und Modellserver können zusätzliche Daten protokollieren; konfigurieren Sie deren Zugriff und Löschfristen separat. |
| Explizite Query-Logs | `QUERY_LOGGING=off` schreibt keine Query-Datei. `suspicious` protokolliert vollständige, vom Vorfilter markierte Fragen; `on` protokolliert alle Fragen. Die JSONL-Datei enthält außerdem Kanal, Zeitstempel, Länge und Filtergründe. |
| Profiler | Standardmäßig aus. Bei Aktivierung werden Request-Messungen und optional Prozessressourcen in Dateien geschrieben. Messungen können Run-, Case- und Request-IDs sowie Endpunkt, Status, Laufzeit und Fehlertyp enthalten; keine Chattexte. Behandeln Sie IDs als potenziell verknüpfbare Metadaten. |
| Chat-Verlauf | Bei `NUMBER_OF_TURNS` größer als `0` hält der normale Chat den begrenzten Verlauf im prozesslokalen Arbeitsspeicher; er wird nicht durch diese Funktion dauerhaft gespeichert. Bei `0` wird pro Anfrage eine temporäre Conversation zur Verarbeitung erstellt, aber nicht aus dem Repository geladen oder dort gespeichert. Die aktuelle Frage muss während der Verarbeitung dennoch im Arbeitsspeicher liegen und wird an Retrieval/Modell weitergegeben. Quick Chat und Teams haben keine Conversation-Historie. |
| Authentifizierungs-Cookie | Bei Portal-Login wird ein Session-Cookie für die Anmeldung verwendet. Es enthält Identitäts-/Rolleninformationen, nicht den Chatverlauf. Für den produktiven Betrieb HTTPS erzwingen, ein starkes `AUTH_SESSION_SECRET` setzen und die bestehenden Cookie-Sicherheitsattribute nicht abschwächen. |
| Wissensbasis und Vektorspeicher | FAQ-Inhalte werden importiert und im konfigurierten Chroma-Speicher abgelegt. Prüfen Sie Quelle, Import, Backups und Löschung; personenbezogene Inhalte gehören nicht in die Wissensbasis. |
| Modellaufrufe | Fragen und für Retrieval erzeugte Embeddings gehen an den unter `OLLAMA_HOST` konfigurierten Dienst. Der Betrieb muss sicherstellen, dass dieser Dienst den vereinbarten lokalen Datenfluss einhält. |

Die Anwendungseinstellungen begrenzen nicht automatisch die Aufbewahrung von
Webserver-, Proxy-, Betriebssystem-, Backup- oder Ollama-Protokollen. Legen Sie
für diese Systeme eigene Zugriffs- und Löschregeln fest. Prüfen Sie außerdem,
ob Fehlerüberwachung oder externe Betriebsdienste Request-Daten entgegennehmen.

## Interne Tests

1. Verwenden Sie eine getrennte Testumgebung und synthetische Fragen.
2. Aktivieren Sie Query-Logging nur für den erforderlichen Testzeitraum und
   bevorzugen Sie `suspicious`, wenn nicht alle Testfragen benötigt werden.
3. Aktivieren Sie den Profiler nur für gezielte Messungen.
4. Beschränken Sie den Zugriff auf Query- und Profiler-Dateien und löschen Sie
   diese nach der Auswertung.
5. Stellen Sie anschließend `QUERY_LOGGING=off` und
   `ENABLE_PROFILER=false` wieder her.

## Betreiberverantwortung

Dieses Dokument beschreibt beobachtetes Anwendungsverhalten und technische
Vorsichtsmaßnahmen, ist aber keine Rechtsberatung und kein Nachweis der
DSGVO-Konformität. Betreiber müssen insbesondere Zweck und Rechtsgrundlage,
Datenschutzhinweise, Auftragsverarbeitung, Rollen-/Zugriffskonzept,
Aufbewahrungsfristen, Löschung sowie den tatsächlichen Datenfluss ihrer
Installation bewerten und dokumentieren.
