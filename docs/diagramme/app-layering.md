# Anwendungsschichten

```mermaid
flowchart LR
    subgraph layers["Schichten"]
        direction TB
        presentation["Darstellungsschicht (api, web)"]
        application["Anwendungsschicht (features: chat, update, eval, tools, teams)"]
        domain["Fachlicher Kern (core: models, exceptions)"]
        infrastructure["Infrastrukturschicht (adapters: providers, vectorstore)"]

        presentation --> application
        application --> domain
        application --> infrastructure
        infrastructure --> domain
    end

    crosscut["Querschnittspakete:<br/>auth, config,<br/>middleware (logging, proxy), profiling,<br/>security"]
```

Die Pfeile zeigen die grobe Abhängigkeitsrichtung. Querschnittspakete werden
von mehreren Schichten genutzt und bilden keine eigene Stufe im Anfrageablauf.
