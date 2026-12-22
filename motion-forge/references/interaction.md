# Umgreifen, Geräteübergabe und Tasten bedienen

Eine `interaction` beschreibt ein starres Objekt und die Zeitfenster, in denen eine Hand einen Griff hält oder mit der Zeigefingerspitze eine Fläche berührt. Motion Forge löst die beiden Arme gemeinsam über die vorgegebene Objektbahn. Die Finger bleiben während eines Grifffensters relativ zum Objekt fest. Zum Umgreifen hebt die Hand ab und schließt sich am nächsten Griff.

## Rezepte ausprobieren

PowerShell im Ordner mit dem Skill-Verzeichnis öffnen. Für neue Versuche einen freien Dateinamen wählen. `--replace` ersetzt vorhandene Ergebnisse.

```powershell
$skill = ".\motion-forge"
$s = Join-Path $skill "scripts"
$e = Join-Path $skill "assets\examples"
python -B "$s\forge.py" --out .\work\Geraete.glb --fps 120 --html --poses "$e\interaction.json" --poses "$e\interaction_custom.json" --poses "$e\interaction_panel.json"
python -B "$s\forge.py" --out .\work\Stufen.glb --fps 120 --html --paths "$e\paths_stairs.json" --layers "$e\interaction_stairs.json"
```

| Rezept | Bewegung | Geeignet zum Anpassen |
|---|---|---|
| [interaction.json](../assets/examples/interaction.json) | `AN_Transfer` | Eine Stereokamera anheben, die optische Achse führen, mit der zweiten Hand übernehmen und rechts versetzt nachgreifen |
| [interaction_custom.json](../assets/examples/interaction_custom.json) | `AN_CarryCell` | Eine Energiezelle mit 28 und 40 mm dicken, geneigten Griffen beim Gehen tragen |
| [interaction_panel.json](../assets/examples/interaction_panel.json) | `AN_Panel` | Gerät rechts halten, links drei Sensorflächenkontakte auf zwei Tasten ausführen |
| [interaction_stairs.json](../assets/examples/interaction_stairs.json) | `AN_StairsCell` | Einem geplanten Treppenaufstieg eine Transportkiste hinzufügen |
| [contacts.json](../assets/examples/contacts.json) | `AN_Scanner`, `AN_Ready`, `AN_Retrieve` | Feste Ein- und Zweihandgriffe sowie ein auf dem Boden liegendes Gerät |

`.html` enthält eine lokale Vorschau. Die Figur liegt in der `.glb`. Die gleichnamige `.json` enthält die Objektbahn und die Kontaktfenster. Eine lose Requisiten-GLB lässt sich mit [props.py](props.md) erzeugen. Für Unreal beschreibt [props-fbx.md](props-fbx.md) die Grenzen der Bindung an einen Handknochen.

## Ein kurzer eigener Clip

Dieses Beispiel als UTF-8-JSON speichern und mit `--poses` an `forge.py` übergeben. Die linke Hand hat 0,7 s Zeit, den Griff zu erreichen. Sie übernimmt das Gewicht, bevor die rechte Hand loslässt.

```json
{
  "clips": [{
    "name": "AN_Give",
    "duration": 3.2,
    "interaction": {
      "model": "survey",
      "pivot": [0.136, 0, 0],
      "position": [[0,-0.05,1.08,0.36],[1.2,0,1.2,0.43],[3.2,0.07,1.08,0.36]],
      "rotation": [[0,3,12,4],[1.2,0,1,0],[3.2,-4,12,-4]],
      "contacts": [
        {"side":"right","socket":"main","end":1.85,"withdraw":0.8},
        {"side":"left","socket":"front","start":1.1,"reach":0.7}
      ]
    }
  }]
}
```

### Objektraum und Timing

- Längen in Metern, Drehungen in Grad als `[Yaw um Y, Pitch um X, Roll um Z]`. X zeigt zur linken Körperseite, Y nach oben, Z nach vorn. Eine Spur enthält aufsteigende Schlüssel `[Zeit, …]`.
- `space: "root"` ist voreingestellt. `position` und `rotation` folgen dem Root-Knochen. Mit `space: "world"` stehen sie im Szenenraum. Ein einzelner dauerhafter Schlüssel reicht für eine feste Bedientafel.
- `position` bewegt den optionalen lokalen Punkt `pivot`. Beim Drehen um die Gerätemitte bleibt der Objektursprung erhalten. Ohne `pivot` wird der Ursprung bewegt.
- `duration` gilt in Sekunden. Bei `base` oder in einer Ebene kann `time_unit` auf `phase` gesetzt werden. Dann gelten alle Zeitwerte, einschließlich `reach` und `withdraw`, als Anteile von 0 bis 1. Ebenen verwenden voreingestellt `phase`. Standardwerte für die Griffannäherung und das Abheben entsprechen 0,68 bzw. 0,72 Sekunden.
- Ein bewegtes Objekt braucht eine tragende Hand. Beim Absetzen die Objektspur ab dem Loslassen konstant halten. `external_support: true` ist für eine von außen bewegte Halterung vorgesehen. Ein reiner Fingertipp zählt als Berührung.
- `body`, `gaze` und freie Handposen folgen dem Posenformat. Ein explizites Handziel für dieselbe Griffhand würde den Kontakt doppelt bestimmen und wird abgewiesen. `shoulder_deg` begrenzt das zusätzliche Mitführen des Schlüsselbeins, voreingestellt 29°, zwischen 0 und 40°. Bei unerreichbaren Zielen den Oberkörper ausrichten oder die Objektbahn ändern.

### Griffphasen

`contacts` ist eine Liste. Eine Hand darf mehrere Fenster mit verschiedenen Griffen haben. Fenster derselben Seite benötigen mindestens 0,12 s Abstand. Für eine gut lesbare vollständige Griffänderung sind etwa 0,6 bis 1,1 s meist günstiger. Überlappen sich Abheben und nächster Anflug, verbindet Motion Forge die geöffneten Handhaltungen direkt. Bei längeren Pausen kehrt die Hand zur freien Armhaltung zurück.

| Feld | Bedeutung |
|---|---|
| `side` | `left` oder `right` |
| `start`, `end` | Beginn und Ende des festen Kontakts, einschließlich beider Grenzen. Ohne Angabe gelten Clipanfang und Clipende |
| `socket` | Grifffeld am Objekt. Die mitgelieferten Modelle verwenden `main` und bei zwei Griffen `front`. Eigene Griffe verwenden ihre `id` |
| `shape` | `grip` schließt alle Finger. `ready` lässt den Zeigefinger frei. `press` berührt eine Fläche |
| `yaw` | Winkel um die Griffachse, `"auto"` oder Suchbereich wie `[10,20]`. Ohne Angabe minimiert eine Suche über bis zu 21 Zeitpunkte die erforderliche Handgelenksbeugung. Der gewählte Winkel bleibt je Fenster konstant |
| `slide` | Fester Versatz entlang der lokalen Griffachse. Zum Verschieben bei einer Bewegung zwei Fenster mit einer Lösephase verwenden |
| `reach`, `withdraw` | Annäherungszeit vor `start` und Rückzugszeit nach `end` |
| `arc` | Zusätzlicher Bogen der freien Hand im Root-Raum, z. B. `[-0.009,0.095,-0.024]` beim Aufheben vom Boden |
| `pole` | Optionale Führung des Ellenbogens als Richtungsvektor im Root-Raum oder Vektorspur |
| `radius` | Kalibrierradius in Metern zwischen 0,011 und 0,022. Standard aus der Griffgeometrie, bei profilierten Griffen der Bestandsmodelle 0,01595 |
| `center`, `rotation`, `palm` | Direkte Vorgaben für den Objektkontaktpunkt, die Handrotation relativ zum Objekt und den Versatz vom Handgelenk zur Griffachse im lokalen Handraum. `center` ersetzt `slide`, `rotation` ersetzt `yaw`. Manuelle Vorgaben erneut am Mesh prüfen |

### Sensorflächen und Tasten

Bei `shape: "press"` steht `center` für den tatsächlichen Kontaktpunkt auf der Fläche im lokalen Objektraum. `normal` zeigt von dieser Fläche zur ankommenden Hand. `up` richtet die Hand entlang der Fläche aus. `twist` dreht sie zusätzlich um die Normale. Die Pose lässt den Zeigefinger beim Wechsel benachbarter Tasten gestreckt. Am Aero-Handschuh ist ein Abstand von 0,15 mm als Spiel vorgesehen.

```json
{
  "side":"right", "shape":"press", "control":"call",
  "center":[0,0,-0.028], "normal":[0,0,-1],
  "start":1.02, "end":1.22
}
```

Diese Einzelphase passt beispielsweise zu einer fest montierten Fläche bei `space: "world"` und `position: [[0,-0.09,1.22,0.514]]` mit einer Scheibe bei `center: [0,0,-0.022]`, `length: 0.012`, `radius: 0.028` und `rotation: [0,-90,0]`. Ein stationäres Modell darf ausschließlich aus `box` und `disc` bestehen. `section` bezeichnet die gemessene Teilfläche, voreingestellt `housing`. `control` benennt das Bedienelement in den Ereignissen `touch` und `untouch`. Einen sichtbaren Tastenhub oder eine Reaktion der Anzeige im Spiel an diese Ereignisse binden.

### Optik und Körperbewegung

`aim.target` enthält `[Zeit, X, Y, Z, Gewicht]` im Raum der Objektspur. `origin` und `axis` liegen im lokalen Objekt. Die Kamera `survey` verwendet das Zentrum des großen Objektivs bei `[0.117,0.002,0.105]` und blickt entlang +Z. Bei Gewicht 1 gleicht der Löser den Abstand zwischen Drehpunkt und Linse aus, bei 0 gilt die vorgegebene Rotation. Der Drehpunkt bleibt an seiner Position. Bei einer Gegenrichtung zuerst den Körper und die Grundrotation mitführen.

`carry` überträgt einen gedämpften Anteil des Körperwegs auf das Gerät. `bone` darf `UpperChest`, `Chest` oder `Hips` sein. `translation` gewichtet die drei Achsen einzeln, `rotation` die Drehung. `lag_ms` setzt die Verzögerung zwischen 0 und 500 Millisekunden. Die Filter erhalten die Naht einer Schleife. `carry` benötigt `space: "root"`. Die Werte regeln die sichtbare Nachgiebigkeit. Es erfolgt keine Berechnung von Muskelkräften oder Objektmasse.

### Aus einer bestehenden Bewegung eine Variante erzeugen

`--layers` wendet die Interaktion nach dem Erzeugen von Pfaden und Bewegungsfolgen an. Das Beispiel `interaction_stairs.json` verweist per `source` auf `AN_ThreeSteps`. Die Ebene behält die Root-Bahn, Beinrotationen und Standkontakte. Die Quelle muss frei von bereits gebundenen Händen, Handstützen und Objektspuren sein. Für den Export nur der neuen Bewegung `--only AN_StairsCell` ergänzen.

Für einen Tempowechsel in einer Kopie des Ebenenrezepts `source` auf `AN_PaceChange` und `name` auf `AN_CarrySequence` setzen. Anschließend gilt der Aufruf

```powershell
python -B "$s\forge.py" --out .\work\Wechsel.glb --clips walk run --sequence "$e\sequence.json" --layers .\work\NeueEbene.json --only AN_CarrySequence --fps 120
```

## Prüfung und Grenzen

1. Im Bericht `prop.contacts` je Fenster auf `side`, `start`, `end`, `center`, `palm` und `max_wrist_bend_deg` achten. `prop.grips` enthält lediglich das erste Fenster jeder Seite für kompatible Leser. `prop.loads` enthält die normierten Anteile der stützenden Hände in der Reihenfolge links, rechts. Ohne tragende Hand stehen dort zwei Nullen.
2. `metrics.grip_mm` kontrolliert den kinematischen Kontaktpunkt. Die Auflage der tatsächlichen Handflächen und Finger lässt sich mit [prop_check.py](props.md) messen. Für eine genaue Prüfung `--substeps 2 --touch-mm 0.75 --tolerance-mm 0.5` wählen, bei Zielspuren zusätzlich `--aim-deg 0.005`. Für Hand- und Ellenbogen-Selbstkontakte `hand_check.py Datei.glb --elbows --substeps 2` ausführen.
3. Bei schnellen Bewegungen 120 Hz bevorzugen. In einem Test mit `AN_Retrieve` stieg der maximale Auflageabstand bei 24 Hz von 0,672 auf 0,916 mm, gemessen einschließlich der Intervallmitten. Nach Export, Kompression oder Übertragung auf ein anderes Handskelett erneut prüfen.
4. Eine neue Figur kann andere Handflächen, Fingerlängen oder eine andere Ruhepose haben. Die Kalibrierung gilt für den mitgelieferten Handschuh und zylindrische Griffe. Beliebige konkave Formen, elastisches Nachgeben und Kollisionen mit der umgebenden Spielwelt benötigen eine eigene Prüfung.

Ältere Rezepte mit `prop.grips` lassen sich in eine neue JSON-Datei übersetzen. Die Umstellung übernimmt Körper, Gerätebahn und Blick. Sie berechnet die Anflugbahn, Fingerstellung und die Ausrichtung an der Griffachse neu. Spezielle Handkorrekturen aus dem alten Rezept anschließend vergleichen.

```powershell
python -B "$s\interaction_upgrade.py" "$e\holds.json" "$e\retrieve.json" --out .\work\NeueKontakte.json
```
