# Komponenten der Anwendung

Die drei Ansichten ergänzen einander: Das Paketbild zeigt alle zentralen
Bereiche der Anwendung. Die beiden Detailbilder zoomen in die Laufzeitpfade
und in Verwaltung und Betrieb.

## Paket-Gesamtbild

Alle wichtigen App-Pakete bleiben sichtbar. Die Kanten zeigen ihre
wesentlichen Abhängigkeiten; Klassen und externe Datenquellen stehen in den
Detailansichten.

```mermaid
flowchart TB
    app[FastAPI-Anwendung<br/>app.main]

    subgraph presentation[Oberfläche und HTTP]
        web[web<br/>Portal · Dashboard]
        api[api<br/>Chat · Teams · Admin · Auth]
    end

    subgraph features[features]
        chat[chat]
        teams[teams]
        update[update]
        tools[tools<br/>faq_health_check]
        eval[eval]
    end

    core[core<br/>models · exceptions]

    subgraph adapters[adapters]
        providers[providers<br/>llm · embedding · decision_model]
        stores[stores<br/>vector · centroid_store]
    end

    subgraph crosscut[Querschnittspakete]
        auth[auth]
        security[security]
        config[config]
        middleware[middleware]
        profiling[profiling]
    end

    app --> api
    app --> middleware
    app --> profiling
    web --> api

    api --> chat
    api --> teams
    api --> update
    api --> tools
    api --> eval
    api --> auth
    api --> security
    api --> core

    chat --> core
    chat --> providers
    chat --> stores
    chat --> config
    chat --> security
    teams --> chat
    teams --> providers
    teams --> core
    teams --> security
    update --> core
    update --> providers
    update --> stores
    update --> config
    tools --> update
    tools --> stores
    tools --> config
    eval --> core
    eval --> config

    providers --> core
    providers --> config
    stores --> core
    stores --> config
```

## Laufzeit: Chat und Teams

HTTP-Routen leiten Chat-Anfragen an die Chat-Services weiter. Der Teams-Pfad
übersetzt Bot-Framework-Aktivitäten und nutzt den Quick-Chat für seine Antwort.

```mermaid
flowchart LR
    subgraph entry[HTTP-Eingang]
        chatRoute[chat · stream_chat]
        quickRoute[quick_chat]
        teamsRoute[receive_message]
    end

    subgraph chatFeature[features.chat]
        chatService[ChatService]
        quickService[QuickChatService]
        ragService[RagService]
        reranker[Reranker]
        gates[AnswerabilityGate<br/>ContextGate]
        promptPipeline[PromptPipeline]
        conversationRepo[MemoryConversationRepository]
        classifier[QueryFacetClassifier]
    end

    subgraph teamsFeature[features.teams]
        mapper[TeamsMapper]
        teamsService[TeamsService]
        coordinator[TeamsChannelCoordinator]
        sender[BotConnectorSender]
    end

    subgraph adapters[Adapter-Pakete]
        llmPort[LLMProvider]
        ollamaChat[OllamaProvider]
        embeddingPort[EmbeddingProvider]
        ollamaEmbedding[OllamaEmbeddingProvider]
        vectorPort[VectorStore]
        chroma[ChromaVectorStore]
        centroidStore[CentroidStore]
        decisionPort[DecisionProvider]
        ollamaDecision[OllamaDecisionProvider]
    end

    subgraph shared[Geteilte Pakete]
        models[core.models<br/>ChatMessage · FAQEntry · Role]
        settings[config.Settings]
        contentConfig[config.ContentConfig]
        queryFilter[security.QueryFilter]
        queryLogger[security.QueryLogger]
    end

    subgraph external[Externe Systeme und Daten]
        ollama[Ollama-Server]
        chromadb[(ChromaDB)]
        centroids@{ shape: doc, label: "centroids.json" }
        connector[Bot Framework Connector<br/>serviceUrl]
        envFile@{ shape: doc, label: ".env" }
        contentFile@{ shape: doc, label: "content_config.yaml" }
    end

    chatRoute --> chatService
    quickRoute --> quickService
    teamsRoute --> mapper
    teamsRoute --> coordinator
    mapper --> models
    coordinator --> teamsService
    coordinator --> sender
    teamsService --> quickService

    chatService --> ragService
    chatService --> promptPipeline
    chatService --> conversationRepo
    chatService --> llmPort
    quickService --> ragService
    ragService --> reranker
    ragService --> gates
    ragService --> embeddingPort
    ragService --> vectorPort
    reranker --> classifier
    reranker --> decisionPort
    classifier --> centroidStore
    classifier --> decisionPort

    promptPipeline --> models
    chatService --> models
    chatService --> settings
    ragService --> settings
    ragService --> contentConfig
    chatService --> queryFilter
    quickService --> queryFilter
    teamsRoute --> queryFilter
    chatRoute --> queryLogger
    quickRoute --> queryLogger
    teamsRoute --> queryLogger

    llmPort -. implementiert durch .-> ollamaChat
    embeddingPort -. implementiert durch .-> ollamaEmbedding
    decisionPort -. implementiert durch .-> ollamaDecision
    vectorPort -. implementiert durch .-> chroma
    ollamaChat --> ollama
    ollamaEmbedding --> ollama
    ollamaDecision --> ollama
    chroma --> chromadb
    centroidStore --> centroids
    sender --> connector
    ollamaChat --> settings
    ollamaEmbedding --> settings
    ollamaDecision --> settings
    chroma --> settings
    settings --> envFile
    contentConfig --> contentFile
```

## Verwaltung und Betrieb

Die Admin-Routen stoßen FAQ-Import und Health-Checks an oder liefern
Eval-Berichte aus. Die Health-Checks verwenden dafür einen temporären
Vector-Store; Eval-Läufe werden aus der SQLite-Run-DB gelesen.

```mermaid
flowchart LR
    subgraph adminApi[api.admin]
        updateRoute[update_database]
        healthRoute[faq_health_check]
        evalRoutes[eval_latest · eval_production<br/>eval_report · eval_runs]
    end

    subgraph updateFeature[features.update]
        updateService[UpdateService]
        faqLoader[FAQLoaderCSV]
        faqImporter[FAQImporter]
    end

    subgraph healthFeature[features.tools.faq_health_check]
        healthService[FAQHealthCheckService]
        retrievalChecks[RetrievalChecks]
        vectorChecks[VectorQualityChecks]
        contentChecks[ContentQualityChecks]
        reportStore[HealthCheckReportStore]
    end

    subgraph evalFeature[features.eval]
        evalService[EvalRunsService]
    end

    subgraph adapters[Adapter-Pakete]
        embeddingPort[EmbeddingProvider]
        ollamaEmbedding[OllamaEmbeddingProvider]
        vectorPort[VectorStore]
        chroma[ChromaVectorStore]
        tempChroma[TempChromaStore]
        centroidStore[CentroidStore]
    end

    subgraph shared[Geteilte Pakete]
        faqEntry[core.models.FAQEntry]
        errors[core.exceptions<br/>FAQLoadError · VectorStoreError]
        settings[config.Settings]
        contentConfig[config.ContentConfig]
    end

    subgraph data[Dateien und Datenbanken]
        faqCsv@{ shape: doc, label: "Konfigurierte FAQ-CSV" }
        centroids@{ shape: doc, label: "centroids.json" }
        reports@{ shape: docs, label: "Health-Check-JSON-Berichte" }
        chromadb[(ChromaDB<br/>dauerhafte Ablage)]
        evalDb[(SQLite runs.db<br/>schreibgeschützt)]
        ollama[Ollama-Server]
        envFile@{ shape: doc, label: ".env" }
        contentFile@{ shape: doc, label: "content_config.yaml" }
    end

    updateRoute --> updateService
    healthRoute --> healthService
    evalRoutes --> evalService

    updateService --> faqLoader
    updateService --> faqImporter
    updateService --> centroidStore
    faqImporter --> faqEntry
    faqImporter --> embeddingPort
    faqImporter --> vectorPort
    faqLoader --> errors
    updateService --> settings

    healthService --> faqLoader
    healthService --> faqImporter
    healthService --> tempChroma
    healthService --> retrievalChecks
    healthService --> vectorChecks
    healthService --> contentChecks
    healthService --> reportStore
    healthService --> settings
    healthService --> contentConfig
    healthService --> faqEntry
    reportStore --> reports

    evalService --> evalDb
    evalService --> settings

    embeddingPort -. implementiert durch .-> ollamaEmbedding
    vectorPort -. implementiert durch .-> chroma
    faqLoader --> faqCsv
    centroidStore --> centroids
    chroma --> chromadb
    tempChroma --> chromadb
    ollamaEmbedding --> settings
    chroma --> settings
    centroidStore --> settings
    ollamaEmbedding --> ollama
    settings --> envFile
    contentConfig --> contentFile
```
