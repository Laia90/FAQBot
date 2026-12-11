# Schichten der Anwendung

Die Sicht zeigt, wie ein Aufruf vom Kanal durch die Anwendung bis zu den
fachlichen und technischen Bausteinen läuft. Querliegende Funktionen wie
Authentifizierung und Konfiguration sind bewusst separat dargestellt.

```mermaid
flowchart TB
    subgraph channels["Kanäle und Bedienoberflächen"]
        portal[Portal]
        teams[Teams oder Agents Playground]
        dashboard[Admin- und Eval-Dashboard]
    end

    subgraph transport["HTTP- und Zugangsschicht"]
        chatApi[Chat-Endpunkte]
        teamsApi[Teams-Aktivitätsendpunkt]
        adminApi[Admin-Endpunkte]
        staticUi[Auslieferung von Portal und Dashboard]
    end

    subgraph features["Anwendungsfälle"]
        quick[Quick Chat]
        generative[Generativer Chat]
        teamsFlow[Teams-Kanalsteuerung]
        updates[Wissensbasis-Import]
        eval[Eval-Läufe anzeigen]
        rag[Retrieval und Antwortentscheidung]
    end

    subgraph core["Gemeinsamer fachlicher Kern"]
        faq[FAQ- und Chat-Datenmodelle]
        errors[Fachliche Fehler]
    end

    subgraph adapters["Technische Adapter"]
        embedding[Embedding-Modell]
        llm[Chat- und Decision-Modelle]
        vector[Chroma-Wissensbasis]
        memory[Gesprächsverlauf]
        runDb[Eval-Run-Datenbank]
        connector[Bot-Framework-Connector]
    end

    subgraph crosscut["Querliegende Funktionen"]
        auth[Anmeldung und Bot-Authentifizierung]
        security[Filter, Rate-Limits und Query-Logging]
        config[Einstellungen und Inhaltskonfiguration]
        middleware[Request-Logging und Proxy-Schutz]
    end

    portal --> chatApi
    teams --> teamsApi
    dashboard --> adminApi
    portal --> staticUi
    dashboard --> staticUi

    chatApi --> quick
    chatApi --> generative
    teamsApi --> teamsFlow
    adminApi --> updates
    adminApi --> eval

    quick --> rag
    generative --> rag
    teamsFlow --> quick
    updates --> vector
    eval --> runDb
    health --> vector
    rag --> embedding
    rag --> vector
    generative --> llm
    generative --> memory
    teamsFlow --> connector

    quick --> faq
    generative --> faq
    updates --> faq
    rag --> faq

    auth -. schützt .-> chatApi
    auth -. schützt .-> adminApi
    security -. prüft .-> chatApi
    security -. prüft .-> teamsApi
    config -. konfiguriert .-> features
    config -. konfiguriert .-> adapters
    middleware -. umschließt .-> transport
```

Die Paketgrenzen folgen diesen Verantwortlichkeiten: `api` nimmt HTTP-Aufrufe
entgegen, `features` koordiniert Anwendungsfälle, `core` hält geteilte
fachliche Typen und `adapters` bindet Infrastruktur an. Die Querbereiche
werden von den betroffenen Schichten genutzt.

Der FAQ-Health-Check-Service ist implementiert, hat im aktuellen App-Einstieg
aber keinen aktiven HTTP-Zugang und ist deshalb hier nicht als erreichbarer
Anwendungsfall eingezeichnet.
