# Komponenten der Anwendung

Die Komponentenübersicht zeigt die Zusammenarbeit der wichtigsten fachlichen
Bausteine. Die Wissensbasis-Pflege ist hier nur als Import- und Prüfkomponente
enthalten; ihr ausführlicher Ablauf steht im [KB-Update-Flow](KB-Update-Flow.md).

```mermaid
flowchart LR
    subgraph users["Nutzende und Kanäle"]
        portal[Portal]
        teams[Teams oder Playground]
        operators[Administration]
    end

    subgraph entry["Anwendungszugänge"]
        chat[Chat-Zugang]
        activity[Teams-Aktivitätszugang]
        admin[Admin- und Eval-Zugang]
    end

    subgraph app["Fachliche Komponenten"]
        quick[Quick Chat]
        conversation[Gesprächsführung]
        teamsCoordinator[Teams-Kanalsteuerung]
        retrieval[RAG: Suche, Ranking und Gates]
        prompt[Prompt-Aufbau]
        kb[Wissensbasis-Import]
        eval[Eval-Ansicht]
    end

    subgraph infrastructure["Daten und externe Dienste"]
        faqDb[(Chroma-Wissensbasis)]
        model[Ollama-Modelle]
        history[(Gesprächsverlauf)]
        runDb[(Eval-Run-Datenbank)]
        botConnector[Bot-Framework-Connector]
    end

    portal --> chat
    teams --> activity
    operators --> admin

    chat --> quick
    chat --> conversation
    activity --> teamsCoordinator
    admin --> kb
    admin --> eval

    teamsCoordinator --> quick
    teamsCoordinator --> botConnector
    quick --> retrieval
    conversation --> retrieval
    conversation --> prompt
    conversation --> history
    prompt --> model
    retrieval --> faqDb
    retrieval --> model
    kb --> faqDb
    eval --> runDb
```

Das Portal kann den direkten Quick-Chat oder den generativen Gesprächspfad
nutzen. Der Teams-Zugang verwendet Quick Chat und formatiert dessen Antwort
für den Kanal. Beide Chatpfade teilen sich Retrieval, Ranking und die
Wissensbasis.
