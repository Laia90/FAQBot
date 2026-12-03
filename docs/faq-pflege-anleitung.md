# FAQ-Pflege-Anleitung

Diese Anleitung richtet sich an alle, die die FAQ-Datei pflegen — die
Antwortdatei, aus der der Chatbot sein Wissen bezieht. Sie beschreibt,
wie die Datei aufgebaut sein muss, wann der Health-Check läuft und was
seine Ergebnisse bedeuten.

Der Health-Check wird über ein eigenes Portal bzw. über Teams gestartet
(Die Bedienung dafür wird noch festgelegt; dieser Abschnitt wird dann
ergänzt.) Die FAQ-Datei selbst liegt auf SharePoint; an dieser Ablage
und am Format ändert sich nichts.

Technische Hintergründe zum Format (CSV-Layout, Versions-IDs,
Import-Logik) stehen in der [FAQ-Wissensbasis](wissensbasis.md) — diese
Anleitung hier enthält nur, was du zum Pflegen der Datei brauchst; bei
Abweichungen ist die Wissensbasis die Referenz.

---

## 1. Die FAQ-Datei

Die Datei ist eine Tabelle (CSV) mit **einer Zeile je Frage** und diesen
Spalten:

| Spalte | Pflicht? | Inhalt |
|---|---|---|
| `ID` | ja | Eindeutige Kennung der Frage (z. B. `urlaub-01`). Nie wiederverwenden, nie doppelt vergeben. |
| `Frage` | ja | Die Frage so, wie Nutzer sie stellen könnten. |
| `Antwort` | ja | Die Antwort, die der Bot geben soll. |
| `Themen` | nein | Stichwörter zum Thema, durch Leerzeichen getrennt. |
| `Fragetyp` | nein | Art der Frage (z. B. Zuständigkeit, Zeit, Ort) — passend zur Frage gewählt. |
| `Schlüsselwörter` | nein | Zusätzliche Suchbegriffe, durch Leerzeichen getrennt. |

## 2. Regeln beim Bearbeiten

Diese Regeln sind wichtig — die häufigsten Probleme entstehen hier:

1. **ID behalten.** Eine bestehende Frage wird bearbeitet, indem man die
   Zeile mit ihrer alten `ID` ändert. Nicht löschen und neu anlegen —
   sonst behandelt der Bot sie als neue Frage und die alte bleibt
   möglicherweise als Überbleibsel hängen.
2. **Neue Frage = neue ID.** Eine neue Zeile bekommt eine noch nie
   verwendete `ID`. IDs werden nie recycelt.
3. **Eine Frage, ein Thema, eine Antwort.** Wenn eine Zeile zwei
   unterschiedliche Fragen beantwortet, teile sie auf.
4. **Keine Leerzeichen in Themen-/Schlüsselwort-Begriffen.** Die Felder
   werden an Leerzeichen zerlegt: `Urlaub Genehmigung` sind zwei
   Stichwörter, `Urlaubsantrag` ist eines. Mehrteilige Begriffe wie
   `Sachgrund Urlaub` funktionieren nicht als ein Stichwort.
5. **Frage und Antwort müssen zusammenpassen.** Die Antwort soll die
   Frage direkt beantworten, ohne Zusatzannahmen und ohne Verweis auf
   Dinge, die nirgendwo stehen („siehe Intranet" ohne Adresse).
6. **Fragetyp passend wählen.** Eine Frage nach einer Person/Zuständigkeit
   ist ein anderer Typ als eine Frage nach einem Datum — der Fragetyp
   hilft dem Bot, ähnliche Fragen auseinanderzuhalten.
7. **Keine vertraulichen Daten.** Keine Passwörter, keine Zugangsdaten,
   keine personenbezogenen Details in der Datei.
8. **Dateiformat nicht ändern.** UTF-8, Semikolon als Spaltentrenner,
   Spaltenüberschriften wie oben. Am besten direkt in der bestehenden
   SharePoint-Datei arbeiten und sie nicht unter neuem Namen/Nach neuem
   Pfad speichern.

## 3. Wann läuft der Health-Check?

**Nach jeder Änderung an der Datei**, bevor der neue Stand in den Bot
übernommen wird. Der Health-Check testet die Datei in einer geschützten
Kopie — er verändert den laufenden Bot nicht. Erst wenn der Health-Check
in Ordnung ist und der Import angestoßen wurde, sind Änderungen im
Chatbot sichtbar.

Kurz gesagt:

> Datei ändern → Health-Check → Ergebnis prüfen (siehe unten) →
> bei „in Ordnung" Import veranlassen → fertig.

## 4. Die Health-Check-Ergebnisse verstehen

Der Report endet mit einem Gesamtstatus: **PASS** (alles in Ordnung),
**WARNING** (nutzbar, aber Verbesserungsbedarf) oder **FAIL**
(erst fixen, dann importieren). Dahinter stehen sieben Prüfungen: die
vier aus den Abschnitten 4.1–4.4 können FAIL auslösen, die drei aus
4.5–4.7 nur WARNING — sie markieren Verbesserungspotenzial, das den
Import nicht blockiert. Wurde die Datei seit dem letzten Check nicht
verändert, liefert der Check das bisherige Ergebnis sofort wieder
(erkannt am Inhalt der Datei und der Bot-Konfiguration).

### 4.1 Selbst-Fund-Rate (Self-Retrieval)

**Was geprüft wird:** Findet der Bot jede Frage aus der Datei, wenn man
sie ihm genau so stellt? Das ist die Grundlage dafür, dass echte
Nutzerfragen überhaupt eine Chance haben.

**Woran du es erkennst:** Der Report nennt Fragen, die ihre eigene
Antwort **nicht** als Treffer hatten, mit Rate und Gesamtzahl. Alles
unter etwa 95 % ist ein Warnsignal.

**Typische Ursachen und Fixes:**

- Frage ist sehr allgemein formuliert („Urlaub") → konkreter
  umformulieren, wie ein Nutzer fragen würde.
- Frage enthält Tippfehler oder Sonderzeichen → korrigieren.
- Die Antwort steht an einer anderen Stelle (z. B. eine zweite, sehr
  ähnliche Frage „stiehlt" den Treffer) → siehe Duplikate/Margins.

### 4.2 Ähnliche Fragen-Paare (Duplikate)

**Was geprüft wird:** Gibt es zwei Fragen, die inhaltlich fast
identisch sind? Der Bot kann solche Paare oft nicht auseinanderhalten
und liefert dann willkürlich eine der beiden Antworten — oder gar keine
sichere.

**Woran du es erkennst:** Der Report listet Paare mit den beiden Fragen
und ihren IDs.

**Fix:** Entscheide je Paar:

- Es ist **wirklich dieselbe Frage** → eine der beiden Zeilen löschen
  (die bessere formuliert behalten).
- Es sind **unterschiedliche Fragen mit ähnlichem Wortlaut** → beide
  behalten, aber deutlicher unterscheiden: präzisere Formulierung,
  andere Schlüsselwörter, ggf. unterschiedlicher Fragetyp.

### 4.3 Geringer Abstand zu Nachbar-Fragen (Margins)

**Was geprüft wird:** Wie deutlich liegt die beste Antwort vor der
zweitbesten? Ein geringer Abstand heißt: Diese Frage ist grenzwertig —
kleine Formulierungsunterschiede können den Bot auf die falsche Antwort
schieben.

**Woran du es erkennst:** Der Report listet Queries mit ihrem Abstand
(Margin); alles unter der konfigurierten Schwelle wird gemeldet,
der Durchschnitt steht im Kopf des Reports.

**Fix:** Die gemeldete Frage von ihrer „Konkurrenz"-Frage
sprachlich entfernen — andere Begriffe verwenden, die Frage
spezifischer machen, oder prüfen, ob die beiden Einträge inhaltlich
doch zusammengehören (dann zusammenlegen).

### 4.4 Technische Embedding-Prüfung

**Was geprüft wird:** Ob die internen Vektoren der Fragen sauber
berechnet wurden (keine leeren/kaputten Werte). Das ist ein
technischer Selbsttest — **stellt er etwas fest, liegt es fast immer
nicht an deiner Bearbeitung**, sondern an einem Import- oder
Systemproblem. Meldung an die IT-Begleitung weitergeben, nichts an der
Datei ändern.

### 4.5 Konfusionscluster (mehrere sehr ähnliche Fragen) — nur Hinweis

**Was geprüft wird:** Gruppen von drei oder mehr Fragen, die untereinander
alle sehr ähnlich sind. Solche Cluster sind die schärfere Form des
Duplikat-Problems aus 4.2: Der Bot kann zwischen den Mitgliedern kaum
unterscheiden, und eine Frage „stiehlt“ den Treffer der anderen.

**Woran du es erkennst:** Der Report listet die Cluster mit allen
beteiligten Fragen und IDs. Paare, die nur knapp unter der
Cluster-Schwelle liegen, werden zusätzlich als „Grenzfälle“ genannt.

**Fix:** Je Cluster klären — gehören die Fragen inhaltlich
zusammen (→ zusammenlegen oder in eine Frage überführen) oder sind es
verschiedene Themen mit ähnlichem Wortlaut (→ umformulieren,
Schlüsselwörter trennen, ggf. Fragetyp ändern). Dieselbe Regel wie bei
Duplikaten, nur eben für ganze Gruppen.

### 4.6 Eine Frage, ein Thema (Fragetyp-Mix) — nur Hinweis

**Was geprüft wird:** Ob eine Frage mehrere Fragetypen gleichzeitig
behandelt — z. B. „Wer muss das Urlaubsformular unterschreiben und bis
wann muss es eingereicht sein?“ (Zuständigkeit + Zeit). Mischfragen
sind für Nutzer schwer zu treffen und für den Bot schwer
einzuzuordnen.

**Woran du es erkennst:** Der Report nennt die Frage und die gefundenen
Typ-Anteile.

**Fix:** Die Frage in je eine Frage pro Thema aufteilen (eine Zeile pro
Teilfrage) — oder auf den Aspekt kürzen, der die eigentliche
Nutzerfrage ist. Als Arbeitsregel gilt: **eine Frage = ein Thema**.

### 4.7 Schlüsselwörter-Prüfung — nur Hinweis

**Was geprüft wird:** Ob Schlüsselwörter gesetzt sind und ob sie zur
Sprache der Frage passen. Auffällig sind: leere Schlüsselwörter-Felder
und Wörter, die wie Tippfehler oder Fremdwörter aussehen (z. B.
„Urlaubsantragg“ neben „Urlaubsantrag“ oder englische Begriffe in einer
deutschen Frage). Kurz-Token unter vier Buchstaben werden ignoriert.

**Woran du es erkennst:** Der Report listet die betroffenen IDs mit dem
jeweiligen auffälligen Wort.

**Fix:** Fehlende Schlüsselwörter ergänzen (Wörter, die ein Nutzer
wirklich schreiben würde), Tippfehler in den Schlüsselwörtern
korrigieren, fremdsprachige Begriffe durch die deutsche Form ersetzen —
oder als bewusste Zusatz-Keywords behalten, wenn Nutzer tatsächlich
beide Sprachen verwenden.

### 4.8 Abgleich mit dem laufenden Bot (Fingerprint)

Der Report zeigt, ob die geprüfte Datei mit dem Stand übereinstimmt,
den der Bot aktuell importiert hat. Das ist eine Buchhaltung: Danach
siehst du sofort, ob ein Import noch aussteht.

## 5. Wenn der Report Probleme meldet

Vorgehen in dieser Reihenfolge:

1. **Probleme in der Datei fixen** (Abschnitt 4: Frage präzisieren,
   Duplikat klären, Margin-Abstand schaffen).
2. **Health-Check erneut ausführen.** Wiederholen, bis der Status PASS
   ist (oder WARNING mit bekannten, akzeptierten Punkten).
3. **Import veranlassen** (Team/Begleitung informieren, sobald der
   Auslöseweg steht).
4. **Stichprobe:** Ein bis zwei der geänderten Fragen im Chatbot
   testen und schauen, ob die richtige Antwort kommt.

Bei Fragen zu Ergebnissen, die sich mit den Fixes oben nicht lösen
lassen: Report (oder Screenshot) an die IT-Begleitung weitergeben —
insbesondere bei Meldungen aus Abschnitt 4.4.
