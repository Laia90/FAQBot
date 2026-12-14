# Golden-Set-Case-Lebenszyklus

```mermaid
stateDiagram-v2
    [*] --> pending_review : Generiert (Trigger je Case-Typ)

    pending_review --> approved : Reviewer bewertet Case als korrekt
    pending_review --> rejected : Reviewer bewertet Case als falsch
    pending_review --> edited : Reviewer korrigiert Case (Label/Antwort-ID/Text)
    edited --> pending_review : Neu in Review

    approved --> stale_label : KB-Änderung erkannt
    approved --> superseded : Negativ-Case zu ähnlich zur neuen KB

    stale_label --> pending_review : Neu bewerten (evtl. Rekategorisierung)
    superseded --> rejected : Alte Version ersetzt (Historie via superseded_by)

    rejected --> [*]

    note right of pending_review
        Trigger je Case-Typ:
        pos/paraphrase: Quell-Hash
        fast_treffer: Thema-Kontext
        negativ: Similarity-Scan
    end note

    note right of stale_label
        Mögliche Rekategorisierung:
        negativ → fast_treffer
        negativ → mehrdeutig
        negativ → positiv/paraphrase
    end note

    note right of superseded
        Ersatz wird generiert, alter Case
        bleibt über superseded_by_case_id
        in der Historie auswertbar.
    end note
```

### Anmerkungen

- `rejected` ist Endzustand – Ersetzen läuft über `superseded`, nicht über Re-Edit. Falls rejected Cases recycelt werden sollen, müsste eine Transition zurück ergänzt werden.
- In `stateDiagram-v2` sind Transition-Labels einspaltig (keine Zeilenumbrüche möglich); die Detail-Infos stehen deshalb in `note`-Blöcken neben den Zuständen.
