# Ablauf einer Chat-Anfrage

Diese Übersicht ergänzt den KB-Update-Flow um den Laufzeitpfad für eine
Nutzerfrage. Sie fasst die Abläufe für Quick Chat und generativen Chat zusammen.

```mermaid
flowchart TD
    portalQuestion[Portal-Frage]
    teamsActivity[Teams-Aktivität]
    chatApi[Chat-Zugang prüft Anfrage]
    teamsFlow[Teams-Kanalsteuerung ordnet Activity zu]
    choice{Antwortmodus im Portal}

    portalQuestion --> chatApi --> choice
    teamsActivity --> teamsFlow

    choice -- Quick Chat --> quickRetrieve[Gemeinsames RAG: Kandidaten suchen und bewerten]
    teamsFlow --> quickRetrieve
    quickRetrieve --> quickGate{Antwort ausreichend?}
    quickGate -- Nein --> quickFallback[Konfigurierten Fallback zurückgeben]
    quickGate -- Ja --> quickAnswer[FAQ-Antwort zurückgeben]

    choice -- Generativ --> history[Gesprächsverlauf laden]
    history --> genRetrieve[Gemeinsames RAG: Kandidaten suchen und bewerten]
    genRetrieve --> contextGate{Genug passender Kontext?}
    contextGate -- Nein --> genFallback[Fallback ohne Modellaufruf]
    contextGate -- Ja --> prompt[Prompt mit FAQ-Kontext und Verlauf aufbauen]
    prompt --> generate[Antwort mit Chat-Modell erzeugen]
    generate --> save[Gesprächsverlauf bei aktivierter Speicherung aktualisieren]
    genFallback --> save

    quickAnswer --> response[Antwort an den Kanal]
    quickFallback --> response
    save --> response
```

Die beiden RAG-Knoten stehen für dieselbe gemeinsam genutzte Komponente; sie
erscheinen zweimal, damit die unterschiedlichen Gates der Modi lesbar bleiben.
Im Teams-Kanal übersetzt die Kanalsteuerung die Activity in eine Frage und
formatiert die Antwort für den Bot-Connector oder — bei `expectReplies` — für
die HTTP-Antwort. Die Portal-Endpunkte geben die Chat-Antwort direkt zurück.
