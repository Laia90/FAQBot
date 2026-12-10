# DB-Landschaft mit Rollen und Datenflüssen

```mermaid
flowchart LR
    subgraph MW["Maintainer-Welt"]
        CSV["Quelldatei CSV<br/>(abgeleitetes Artefakt / Notfall-Weg)"]
        WORKING[("Working-DB<br/>faq-kb-working")]
        HCUI["Health-Check-Frontend<br/>Rolle: kb-maintainer"]
    end

    subgraph SW["Staging-Welt"]
        STAGING[("Staging-DB<br/>faq-kb-staging")]
        GS["Golden-Set-Generator<br/>Case-DB"]
        EVFE["Eval-Frontend<br/>Rolle: golden-dataset-maintainer<br/>Golden-Set-Review"]
    end

    subgraph PW["Produktion"]
        PROD[("Production-DB<br/>faq-kb-production")]
        BOT["Chatbot"]
        DASH["Eval-Dashboard<br/>Rolle: admin, read-only"]
    end

    CSV -- "Build bei Bedarf" --> WORKING
    HCUI -- "liest/schreibt" --> WORKING
    WORKING -- "Copy-Button<br/>(Fingerprint + Delta)" --> STAGING
    STAGING -- "pinnt build_id + Fingerprint" --> GS
    GS -- "pending/approved Cases" --> EVFE
    STAGING -- "Preview-Eval" --> EVFE
    EVFE -- "Promotion (Admin-Button)" --> PROD
    CSV -. "Notfall-Rebuild" .-> PROD
    PROD -- "liest" --> BOT
    PROD -- "offizieller Eval" --> DASH
```

### Anmerkungen

- Die gestrichelte Kante CSV → Production ist der dokumentierte Notfall-Weg (zuvor einmal testbar machen: CSV exportieren, Rebuild, Vergleich).
- Die Copy-Politik bei Löschungen (`KB_COPY_ON_DELETE_MODE`) gilt für beide Copy-Schritte (Working→Staging, Staging→Production).
