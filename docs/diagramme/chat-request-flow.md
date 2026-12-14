# Ablauf einer Chat-Anfrage

Das erste Diagramm zeigt einen vollständigen Chat-Ablauf als Beispiel. Das
zweite vergleicht die Modi und macht sichtbar, welche Bausteine sie gemeinsam
verwenden.

## Beispiel: generative Chat-Anfrage

```mermaid
sequenceDiagram
    participant Portal
    participant API as Chat-API
    participant Chat as ChatService
    participant History as MemoryConversationRepository
    participant RAG as RagService
    participant Prompt as PromptPipeline
    participant LLM as Chat-Provider

    Portal->>API: POST /chat mit Frage
    API->>API: Anfrage prüfen und protokollieren
    API->>Chat: ask(conversation_id, question)
    opt Gesprächsverlauf aktiviert
        Chat->>History: Verlauf laden oder anlegen
        History-->>Chat: Conversation
    end
    Chat->>RAG: retrieve question
    RAG-->>Chat: RagContext
    alt Kontext leer
        Chat->>Chat: konfigurierten Fallback verwenden
    else Kontext vorhanden
        Chat->>Prompt: build(Conversation, RagContext)
        Prompt-->>Chat: Nachrichten für das Modell
        Chat->>LLM: chat(messages)
        LLM-->>Chat: Antwort
    end
    opt Gesprächsverlauf aktiviert
        Chat->>History: Frage und Antwort speichern
    end
    Chat-->>API: Antwort
    API-->>Portal: ChatResponse
```

## Modi und gemeinsame Bausteine

```mermaid
flowchart TB
    request[Anfrage geprüft und protokolliert]
    mode{Modus / Kanal}

    request --> mode

    subgraph quick[Quick Chat]
        quickEndpoint[POST /chat/quick]
        quickService[QuickChatService.ask]
        quickEndpoint --> quickService
    end

    subgraph generative[Generativer Chat]
        chatEndpoint[POST /chat]
        chatAsk[ChatService.ask]
        chatEndpoint --> chatAsk
    end

    subgraph streaming[Chat-Stream]
        streamEndpoint[POST /chat/stream]
        streamAnswer[ChatService.stream_answer]
        streamEndpoint --> streamAnswer
    end

    rag[RagService<br/>gemeinsame Kandidatensuche und Sortierung]
    quickGate[AnswerabilityGate]
    contextGate[ContextGate]
    quickResult[FAQ-Antwort oder Fallback]
    prompt[PromptPipeline]
    llmChat[Chat-Provider: chat]
    llmStream[Chat-Provider: stream_chat]
    fallback[Fallback ohne Modellaufruf]
    normalResponse[Vollständige ChatResponse]
    streamResponse[Antwort als Token-Stream]
    history[MemoryConversationRepository<br/>nur wenn Verlaufsspeicherung aktiviert]

    mode --> quickEndpoint
    mode --> chatEndpoint
    mode --> streamEndpoint

    quickService -->|quick_retrieve| rag
    chatAsk -->|retrieve| rag
    streamAnswer -->|retrieve| rag

    rag -->|Quick Chat| quickGate
    quickGate --> quickResult
    quickResult --> normalResponse

    rag -->|Chat und Stream| contextGate
    contextGate -->|kein Kontext| fallback
    contextGate -->|Kontext vorhanden| prompt
    prompt --> llmChat
    prompt --> llmStream
    llmChat --> normalResponse
    llmStream --> streamResponse
    fallback --> normalResponse
    fallback --> streamResponse

    chatAsk -. optionaler Verlauf .-> history
    streamAnswer -. optionaler Verlauf .-> history
```

Quick Chat nutzt `RagService.quick_retrieve` und entscheidet mit dem
`AnswerabilityGate` über FAQ-Antwort oder Fallback. Chat und Stream rufen
`RagService.retrieve` auf; der `ContextGate` entscheidet, ob ein Prompt ans
Modell geht oder direkt der Fallback zurückkommt. Chat liefert die fertige
Antwort, der Stream gibt Tokens aus. Beide können den Verlauf speichern.

Teams verwendet denselben Quick-Chat-Pfad über
`TeamsService` → `QuickChatService.ask_details`. Die Detailantwort enthält
zusätzlich Quellen-Metadaten, die Teams für die Reply-Aktivität nutzt. Der
Kanal liefert die Antwort per Connector oder, im `expectReplies`-Modus, im
HTTP-Body zurück.
