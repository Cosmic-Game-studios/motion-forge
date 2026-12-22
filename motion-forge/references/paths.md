# Wege und feste Fußabdrücke

Für einen Weg reicht die Zielliste `steps`. Verwende `to` für die Mittellinie und `at` für einen bestimmten Schuh. Beide Varianten lassen sich in einem Clip mischen. Die Figur startet im Stand, verlagert ihr Gewicht vor dem ersten Abheben und bremst vor dem letzten Aufsetzen.

## Ein erster Weg

Die folgenden Befehle setzen eine lokale Kopie des Skills im Ordner `motion-forge` voraus. Wähle eine freie Ausgabedatei. Halte den Namen des Rezepts getrennt vom Namen der GLB, denn die zweite Ausgabedatei erhält deren Namen mit der Endung `.json`.

```powershell
$mf = (Resolve-Path .\motion-forge).Path
$s = Join-Path $mf 'scripts'
$examples = Join-Path $mf 'assets\examples'
python -B "$s\forge.py" --paths "$examples\paths_stairs.json" --paths "$examples\paths_curve.json" --out .\work\Walk\Motion.glb --fps 120 --html
```

Betrachte den Aufstieg in `Motion.html` von der Seite. Prüfe, ob die Spitze des hinteren Schuhs vor der nächsten Kante ansteigt. Prüfe den Bogen auch von vorn, damit du Gewicht und Armabstand auf der Kurveninnenseite siehst. Behalte `Motion.json` neben der GLB. Darin stehen unter anderem Gelände, Weltpositionen und Kontaktzeiten.

| Geeignetes Beispiel | Was du ändern kannst |
|---|---|
| [Drei Stufen hinauf](../assets/examples/paths_stairs.json) | Setze jede Ferse und jeden Vorfuß gezielt auf eine Stufe. |
| [Automatischer Abstieg](../assets/examples/paths_descent.json) | Gib nur Gelände und Endpunkt an. Der Planer sucht die Zwischenabdrücke. |
| [Einzelner Tritt](../assets/examples/paths_crossing.json) | Überquere einen erhöhten Streifen in einem Schritt pro Seite. |
| [Niedrige Schwelle](../assets/examples/paths_threshold.json) | Hebe beide Schuhe nacheinander über eine zu schmale Trittfläche. |
| [Kurve](../assets/examples/paths_curve.json) | Verteile die Drehung über mehrere Wegpunkte. |
| [Seitwärts und zurück](../assets/examples/paths_side.json) | Ändere die Bewegungsrichtung und halte die Körperausrichtung bei. |
| [Anhalten und neu ausrichten](../assets/examples/paths_turn.json) | Nutze eine Pause und wiederhole den Ort mit neuer Ausrichtung. |

## Von der Spielsituation zum Rezept

Speichere das folgende Beispiel in UTF-8 als `Podest.path.json`. Die Figur setzt den rechten Fuß vor das Podest und den linken Fuß genau auf dessen Oberseite. Anschließend wählt sie selbst die Schritte zum hinteren Ende. Sie geht zuletzt nach links und bleibt auf dem Podest stehen.

```json
{
  "clips": [{
    "name": "AN_Podest",
    "label": "Auf das Podest und zur Seite",
    "terrain": {"boxes": [
      {"center": [0.2, 0.16, 1.65], "size": [1.9, 1.86]}
    ]},
    "steps": [
      {"foot": "right", "at": [-0.09, 0.0, 0.41], "yaw": -5},
      {"foot": "left", "at": [0.09, 0.16, 0.86], "yaw": 5},
      {"to": [0, 1.92], "hold": 0.45},
      {"to": [0.68, 1.92]}
    ]
  }]
}
```

### Koordinaten und Gelände

Verwende Meter, Sekunden und Grad. Das Quellskelett blickt entlang +Z. +Y zeigt nach oben, +X aus Sicht der Figur nach links. Eine Drehung um +90° richtet +Z nach +X. Alle Orte und Winkel sind absolute Angaben im selben Raum. Die Zahlen beziehen sich auf das Quellskelett vor dem Retargeting.

* `[x,z]` übernimmt die Höhe der Oberfläche. Bei `[x,y,z]` prüft der Planer die eingegebene Höhe gegen das Gelände.
* `terrain.base` ist die Grundhöhe, standardmäßig 0. Jeder Eintrag in `terrain.boxes` hat den Mittelpunkt der **Oberseite** als `center: [x,y,z]`, eine `size: [Breite,Tiefe]` und optional `yaw`. Die höchste überlappende Fläche gilt. Für einen Abstieg darf der Start auf der obersten Box liegen.
* Ein `at`-Punkt liegt unter dem Knöchel bei flacher Sohle. Beim Aero-Schuh sitzt die Ferse 7,2 cm dahinter. Ballen und letzter Kontaktpunkt liegen 14,7 und 19,5 cm davor. Die Schuhkappe reicht ungefähr 22,5 cm vor den Punkt. Plane zusätzlich Platz für die Breite und den Drehwinkel ein.
* Für die ersten Versuche eignen sich 38 cm tiefe Tritte und 16 bis 17 cm Höhe. Die Beispiele zeigen auch den Platz für den Anlauf und den letzten Beistellschritt. Prüfe bei anderen Proportionen die Kanten erneut.

### Angaben für den ganzen Clip

| Feld | Wirkung |
|---|---|
| `name`, `label` | Eindeutiges `AN_…` aus ASCII-Buchstaben, Ziffern und Unterstrichen. `label` ist optionaler Anzeigetext. |
| `start`, `heading` | Anfangsmitte zwischen den Schuhen und Blickrichtung des Körpers. Vorgaben sind `[0,0]` und 0°. |
| `first` | `left` oder `right`, standardmäßig `left`. Bei einem Seitwärtsschritt öffnet der Fuß auf der Bewegungsseite. |
| `collect` | Standardmäßig `true`. Vor einer Wegpunktpause und am Ende zieht der andere Fuß nach. `false` lässt einen versetzten Stand zu. |
| `step_time` | Optionaler zeitlicher Abstand pro Schritt. Ohne Angabe ergeben Länge, Richtung, Drehung und Höhenwechsel den Rhythmus. |
| `lead_in`, `lead_out` | Zeit vor dem ersten Abheben und nach dem letzten Aufsetzen. Die Vorgaben sind 0,405 und 0,6 Sekunden. |
| `look_at` | Optionales festes Ziel `[x,y,z]`. Kopf und Oberkörper folgen innerhalb eines begrenzten Drehbereichs. Ohne Ziel schaut die Figur vor Kurven und Stufen etwas voraus. |

### Angaben für einen Schritt

* `to` legt einen Wegpunkt fest. Bei einem normalen Abschluss liegt das letzte Schuhpaar um den letzten Wegpunkt. Zwischenpunkte führen den Schrittverlauf. Die Körpermitte kann diese Punkte beim Ausbalancieren etwas verfehlen.
* `at` legt genau einen Abdruck fest. `foot` wählt `left` oder `right`, sonst wechseln die Füße. `yaw` dreht nur diesen Schuh. Fehlt der Winkel, steht der Schuh 6° nach außen. Ein gesetzter Abdruck bleibt beim Ändern der Schrittlänge bestehen.
* `facing` ist bei beiden Varianten die Körperausrichtung. Ohne Angabe bleibt der bisherige Winkel erhalten. So entstehen Seitwärts- und Rückwärtsschritte. `"travel"` dreht den Körper in die neue Laufrichtung. Für eine weiche Kurve eignen sich mehrere Zwischenrichtungen.
* `duration` ersetzt `step_time` für diesen Schritt oder für jeden automatisch erzeugten Schritt dieses Teilwegs. Ein Teil der Dauer entfällt auf den Abschnitt mit beiden Füßen am Boden. `hold` fügt eine Pause nach dem Ziel ein. `clearance` erhöht den geplanten Schwungbogen in Metern, etwa um `0.025`.
* Mit `--tempo` skaliert Codex die Zeit einschließlich der Pausen. `--stride` beeinflusst die automatische Trittwahl. Verwende den Exportbericht für bildgenaue Ereignisse. Die Zeitpunkte liegen auf dem gewählten Abtastraster.

## Weltpositionen und Schuhe nachmessen

Die erste Prüfung rekonstruiert die exportierten Gelenke aus der GLB und vergleicht jeden belasteten Marker mit seinem Sollpunkt in der Welt. Die zweite prüft mit NumPy die tatsächlichen Schuhdreiecke an den Stufenkanten.

```powershell
python -B "$s\paths_check.py" .\work\Walk\Motion.glb --recipe "$examples\paths_stairs.json" --recipe "$examples\paths_curve.json" --subframes 4
python -B "$s\shoe_check.py" .\work\Walk\Motion.glb --substeps 4
```

`--recipe` ist optional. Gib für die geprüften Namen die passenden Originalrezepte an oder begrenze die Prüfung mit `--only AN_ThreeSteps`. Ohne Rezept dienen die Weltabdrücke im Ergebnisbericht als Referenz. Bei `--in-place` setzt die Prüfung die ausgelagerte Bahn aus `trajectory` wieder ein.

| Messwert | Bedeutung |
|---|---|
| `key_target_mm`, `target_mm` | Größter räumlicher Abstand zum vorgegebenen Kontaktpunkt an den Keys und einschließlich der Zwischenbilder. |
| `root_boundary_mm_s` | Größere der beiden Root-Geschwindigkeiten im ersten und letzten Intervall. |
| `marker_depth_mm`, `hover_mm` | Größte Eindringtiefe und größter Abstand des tiefsten Markers während eines geplanten Kontakts. |
| `min_mid_swing_mm` | Kleinster Markerabstand zur Oberfläche zwischen 25 und 79 Prozent der Schwungphase. |

Für saubere Fußkontakte empfiehlt sich ein Master mit 120 Hz. Bei geringer Abtastrate können interpolierte Gelenkwinkel die Sohle zwischen zwei korrekten Keys in den Boden drücken. Beide zusätzlichen Prüfungen setzen für Zwischenbilder standardmäßig 1 mm an. Mit `--tolerance-mm` lässt sich diese Grenze angeben. An den Keys prüft `paths_check.py` zusätzlich eine Weltzielabweichung bis 0,05 mm und eine Root-Geschwindigkeit am Rand bis 0,1 mm/s. Prüfe den endgültigen Zielclip erneut nach Kompression oder [Retargeting](blender.md).

Das Gelände beschreibt ebene Oberseiten mit senkrechten Kanten. Für unregelmäßige Wege setzt du am besten zusätzliche `at`-Punkte. Bei einer Überschneidung verbreitere den Stand oder rücke den Abdruck von der Kante ab. Bei einer zu weiten Strecke füge einen Zwischenschritt ein. Für Rückwärtsbewegungen oder große Drehungen hilft eine zusätzliche Aufnahme von vorn, um die Knie zu beurteilen.

Der Planer verwendet die Lastwechsel zwischen den Füßen, eine Schätzung des Körperschwerpunkts und eine zeitlich gekoppelte Gelenkanpassung. Die gemessenen Abstände gelten für das geprüfte Skelett und das beschriebene Gelände. Wände, Hindernisse auf Oberkörperhöhe und die Kollisionen des Unreal-Levels musst du im Zielprojekt gesondert beurteilen.
