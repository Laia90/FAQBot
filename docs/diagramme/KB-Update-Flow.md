# KB-Update-Gesamtworkflow

```mermaid
flowchart TD
    M[KB-Maintainer: Working-DB bearbeiten\nvia Health-Check-UI] --> HC{Health-Check ok?}
    HC -- Nein --> M
    HC -- Ja --> SIG[Maintainer signalisiert:\nQuelldatei fertig]
    SIG --> COPY[Copy-Button:\nWorking-DB → Staging-DB\nmit Fingerprint-Metadaten]
    COPY --> FPC{Quell-Fingerprint\ngleich?}
    FPC -- Nein: Delta --> DELTA[Delta aus Datei re-embedden] --> GEN
    FPC -- Ja --> GEN[Golden-Set-Generierung auf Staging\ninkl. Negativ-Case-Similarity-Scan]
    GEN --> PREV[Preview-Eval gegen Staging-DB]
    PREV --> REV[Golden-Set-Review im Eval-Frontend]
    REV -- Cases rejected/changed --> GEN
    REV -- Approved --> PROMO[Admin: Staging → Production\npromovieren]
    PROMO --> EVAL[Offizieller Eval-Run gegen Production\nmit approviertem Set]
    EVAL --> CMP{FP = 0, Wrong = 0,\nF0.5 vs. Baseline ok?}
    CMP -- Ja --> DONE[Fertig: neue Baseline]
    CMP -- Nein --> BACK[Regression: KB-Stand/\nTuning prüfen, ggf. Rollback]
```
