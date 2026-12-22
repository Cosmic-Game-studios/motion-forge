# Bewegungen mit Bodenkontakt verbinden

Eine Sequenz wird als **ein durchgehender, nicht zyklischer Clip** gebacken. Dabei bleiben die gewählten Quellabschnitte erhalten. Die Übergänge kommen als zusätzliche Schritte oder Standphasen dazwischen. Die Dauer ist deshalb länger als die Summe der Abschnitte.

## Erster Tempowechsel

Alle folgenden Aufrufe verwenden relative Pfade ab dem Skill-Verzeichnis. Wähle für den Export ein eigenes Projektverzeichnis außerhalb des Skills.

```powershell
python -B scripts/forge.py --out ../Projekt/Tempo.glb --clips walk run --sequence assets/examples/sequence.json --only AN_PaceChange --fps 120 --html
```

In der Offline-Vorschau lässt sich der Übergang bei halber Geschwindigkeit und in der Seitenansicht kontrollieren. Die JSON-Datei neben der GLB enthält Zeiten und Diagnosen für jeden Wechsel. Ohne `--only` bleiben sämtliche Quellclips in der Ausgabe. Bei `--in-place` steht die Verschiebung in `trajectory`, die Körperdrehung bleibt animiert. Zum Überschreiben einer vorhandenen Ausgabe dient `--replace`.

Die Vorlage [sequence.json](../assets/examples/sequence.json) lässt sich in ein Projekt kopieren und dort ändern.

```json
{
  "sequences": [
    {
      "name": "AN_PaceChange",
      "label": "Gehen · Laufen · Gehen",
      "segments": [
        {"clip": "AN_Walk", "repeat": 2},
        {"clip": "AN_Run", "repeat": 3},
        {"clip": "AN_Walk", "repeat": 2}
      ]
    }
  ]
}
```

## Richtung, Tempo und eigene Gesten

Die [zweite Vorlage](../assets/examples/sequence_routes.json) enthält den Kurvenlauf `AN_Bend` sowie `AN_PivotJump` mit Anlaufen, Anhalten, einer Drehung im Stand und einem Sprung.

```powershell
python -B scripts/forge.py --out ../Projekt/Kurven.glb --clips walk run sprint idle turn jump --sequence assets/examples/sequence_routes.json --only AN_Bend AN_PivotJump --fps 120 --html
```

Die [Grußfolge](../assets/examples/sequence_greet.json) nutzt einen eigenen Gangclip aus [signals.json](../assets/examples/signals.json). Das Ereignis `greet` und die Handziele des Grußes wandern an die entsprechenden Zeiten in der Folge.

```powershell
python -B scripts/forge.py --out ../Projekt/Gruss.glb --clips run --poses assets/examples/signals.json --sequence assets/examples/sequence_greet.json --only AN_GreetAndRun --fps 120 --html
```

Mehrere Dateien können nacheinander mit `--sequence` geladen werden. Die verwendeten Clips müssen über `--clips`, `--poses` oder eine bereits erzeugte Sequenz vorliegen. Verwende in der JSON die exakten Namen wie `AN_Walk`. Die Kurzform `walk` gehört nur zu `--clips`.

## Felder einer Folge

| Feld | Bedeutung |
|---|---|
| `name`, `label` | Eindeutiger Name der Form `AN_Name` und optionaler Anzeigetext. |
| `segments` | Mindestens zwei Abschnitte in der gewünschten Reihenfolge. |
| `origin` | Optionaler Startpunkt `[x, z]` in Metern, standardmäßig `[0, 0]`. |
| `heading` | Optionale Anfangsrichtung in Grad. 0° zeigt nach +Z, +90° nach +X, also zur linken Seite der Figur. Ohne Angabe gilt die Startrichtung der ersten Quelle. |

| Feld eines Abschnitts | Verwendung |
|---|---|
| `clip` | Exakter Name der Quelle. Alle Quellen verwenden dasselbe Skelett und dieselbe Abtastrate. |
| `repeat` | Ganze Anzahl vollständiger Durchläufe. Mehr als ein Durchlauf setzt eine Schleife voraus. Ein Quellclip mit mehreren Doppelschritten wird als Ganzes wiederholt. |
| `phase` | Gewünschter Schnitt in einer bewegten Gangschleife, von 0 bis unter 1. Gewählt wird der zeitlich nächste Fußaufsatz auf dem Kreis. Der Abschnitt endet nach ganzen Durchläufen wieder an diesem Aufsatz. |
| `support` | `left`, `right` oder `auto`. Schränkt die möglichen Fußaufsätze für `phase` ein. Ohne Angabe werden freie Aufsätze nahe dem Schleifenanfang bevorzugt. |
| `start`, `end` | Zeitbereich in Sekunden bei Aktionen oder unbewegten Schleifen. Zeiten werden auf das Abtastraster gerundet. An jeder Verbindungsstelle müssen beide Sohlen flach aufliegen. Der erste Anfang und das letzte Ende bleiben frei. |
| `join` | Optionaler Wechsel **in** diesen Abschnitt, frühestens beim zweiten Abschnitt. |

### Gangwechsel

Für einen Bogen nach links kann ein Abschnitt etwa `{"clip":"AN_Run","support":"right","join":{"turn":40}}` lauten. `turn` erlaubt −90° bis +90°. Der gesamte folgende Clip erhält die erreichte Ausrichtung. Für eine enge Drehung auf der Stelle eignet sich ein eigener Abschnitt mit `AN_Turn`.

Lass `join.steps` zunächst weg. Die Planung berücksichtigt die Schrittfrequenz, die Geschwindigkeitsänderung und die Krümmung. Sie kann bei einer engen Kurve weitere Schritte einfügen. Falls eine genaue Schrittzahl benötigt wird, gilt Folgendes.

* Zwischen Gangschleifen sind mindestens vier Schrittintervalle nötig. Gleicher Stützfuß am Anfang und Ende erfordert eine gerade Zahl, entgegengesetzte Füße eine ungerade Zahl.
* Bei einem Wechsel aus dem Stand oder zurück in den Stand reichen mindestens drei Intervalle. Die äußerste Phase enthält dabei auch die Gewichtsverlagerung.
* Eine Vorgabe ist auf 24 Intervalle begrenzt. Ein zu enger Plan löst mit Abschnittsnummer, betroffenen Clips und Grund einen Fehler aus. Bei überhöhter Beschleunigung oder Drehgeschwindigkeit die Schrittzahl erhöhen oder die Drehung verkleinern.

Mit `support: "auto"` und ohne `phase` darf die Planung die Seite wählen. Dabei berücksichtigt sie auch nachfolgende Abschnitte. Bei fünf Schritten zwischen Gehen und Laufen wechselt der Stützfuß, bei sechs bleibt er derselbe. Eine angegebene `phase` legt den nächstgelegenen passenden Aufsatz fest.

### Wechsel im Stand

Bei passendem Doppelstütz bleiben beide Füße fixiert. Abweichende Fußstellungen lassen sich durch ein oder zwei kleine Umsetzschritte verbinden. `join.duration` gibt die gewünschte Dauer in Sekunden an, von 0,1 bis 3. Die Planung meldet, wenn der nötige Schritt mehr Zeit braucht. Bei über 32° Winkeldifferenz oder 32 cm Versatz einen eigenen Geh- oder Drehabschnitt ergänzen.

## Prüfung und Grenzen

Die Übergangsplanung synchronisiert die Aufsatzzeiten der Quellclips. Sie integriert die Root-Geschwindigkeit, plant die Sohlen in Weltkoordinaten, lässt die Füße über Ferse, Ballen und Spitze abrollen und rekonstruiert beide Beine per inverser Kinematik. Führt der Schnitt aus einer laufenden Geste in eine Gangschleife, klingt die Bewegung von Armen, Kopf und Becken während des Anlaufens ab. Umgekehrt bereitet die letzte Standphase den Einstieg in eine Geste vor. Bei einer Flugphase wird der geschätzte Körperschwerpunkt zusätzlich an eine ballistische Bahn angenähert. Das Verfahren ist eine kinematische Näherung.

Für kurze Sprints, Bodennähe und Zeitlupe empfiehlt sich ein Export mit **120 Hz**. Bei niedrigen Abtastraten kann die lineare Interpolation der Positionen zusammen mit der Quaternioneninterpolation zwischen zwei gültigen Stützposen deutlich größere Bodenfehler erzeugen.

* In `clips[].sequence.segments` stehen Start, Ende, gewählter Quellenbeginn, Phase und Stützfuß. `transitions` nennt die Zeitgrenzen, die Art des Übergangs, die Schrittzahl und die Drehung. `step_times` gibt lokale Zeitmarken ab dem Übergangsbeginn an. Maßgeblich für tatsächliche Fußereignisse sind `events` und `contacts` der fertigen Folge.
* `seam_deg` beschreibt die Winkelabweichung unmittelbar am Schnitt. `adjacent_pose_error_deg` vergleicht bei Gangschleifen zusätzlich die jeweils erste benachbarte lokale Gelenkpose mit der Quelle. `peak_root_acceleration_mps2` und `peak_yaw_speed_deg_s` beziehen sich auf die Root-Spur. `swing_lateral_mm`, `pelvis_margin_mm` und `balance_adjustment_mm` beschreiben die größten zusätzlichen Korrekturen des Schwungfußes und des Beckens.
* `metrics.slip_mm` und `metrics.penetration_mm` werden an den exportierten Markern einschließlich der interpolierten Zwischenposen gemessen. Sie beschreiben die Sohle an drei Stellen. Zusätzlich auf Knie, Schrittbreite und den sichtbaren Schuh achten. Nach einem Retargeting am Zielmodell erneut prüfen.
* Handziele müssen am Schnitt inaktiv sein. Für die Verbindungsbewegung um eine Geste herum wird ein freier Doppelschritt in der Gangschleife benötigt. Für durchgängige Gesten zuerst die Folge erstellen und danach `--layers` anwenden. Mitgeführte Requisiten oder Geländeprofile erfordern eigene Objekt- bzw. Bodenbahnen und können nicht direkt verbunden werden.
* Eine Aktion darf während des intakten Abschnitts springen, rollen oder auf Händen gestützt sein. Schnitte mitten im Sprung oder auf einem einzelnen Standbein benötigen eine eigens entworfene Bewegung. Bei Gangschleifen wählt die Phasenplanung die Schnittstellen automatisch.
* Lange Folgen in mehrere Clips aufteilen. Bei den unterstützten Abtastraten kann die GLB-Zeitspur jenseits von 256 Sekunden die erforderliche Genauigkeit verlieren. Die Prüfung kontrolliert das Raster vor dem Export.

## Python

`sequence.compose(spec, clips)` erstellt einen unabhängigen Clip aus einem einzelnen Sequenzobjekt und einer Sammlung von `Clip`-Objekten. `sequence.load_sequences(path, clips)` liest eine ganze Datei. Beide Funktionen erwarten Weltkoordinaten vor `Clip.immobilize()`. Im eigenen Python-Aufruf anschließend genau einmal `measure.mark_events(clip)` ausführen. Die Kommandozeile übernimmt das automatisch.
