# Körperposen, Hände und Griffe

## Ein Stoppsignal in 2,4 Sekunden

Die Figur schaut zuerst zum Gegenüber. Dann verlagert sie ihr Gewicht, hebt die rechte Hand und spreizt bei 0,82 s die Finger. Nach einer kurzen Pause sinkt der Arm. Die letzte Pose schließt an die erste an. Die passende [Gesichtsanimation](face.md) setzt ihren Akzent im selben Moment.

Speichere dieses Rezept als `Halt.pose.json` im Arbeitsverzeichnis. Verwende UTF-8 und Dezimalpunkte.

```json
{
  "clips": [{
    "name": "AN_Halt", "duration": 2.4, "loop": true,
    "body": {
      "hips": [[0,0,0.971,-0.01],[0.65,0.025,0.965,-0.022],[1.5,0.019,0.97,-0.018],[2.4,0,0.971,-0.01]],
      "chest": [[0,2,2,0],[0.6,-7,4,1],[1.4,-5,2,1],[2.4,2,2,0]]
    },
    "gaze": [[0,0,1.65,2,0],[0.34,-0.8,1.68,2,0.8],[1.58,-0.8,1.68,2,0.8],[2.4,0,1.65,2,0]],
    "hands": {
      "right": {
        "position": [[0,-0.34,1.35,0.33],[0.78,-0.32,1.47,0.36],[1.46,-0.32,1.46,0.35],[2.2,-0.34,1.25,0.34]],
        "rotation": [[0,71,7,-164]],
        "pole": [[0,-0.55,-1.15,-0.15]],
        "weight": [[0,0],[0.16,0],[0.78,1],[1.46,1],[2.28,0]],
        "shape": [[0,"rest"],[0.63,"open"],[0.82,"spread"],[1.46,"open"],[2.26,"rest"]]
      }
    },
    "events": [{"time":0.82,"event":"stop_signal","side":"right"}]
  }]
}
```

Setze `$mf` auf das Skill-Verzeichnis. Das Beispiel nimmt an, dass es im Arbeitsverzeichnis als `motion-forge` liegt. Wähle einen neuen Ausgabeordner.

```powershell
$mf = (Resolve-Path .\motion-forge).Path
$s = Join-Path $mf 'scripts'
python -B "$s\forge.py" --poses .\Halt.pose.json --out .\work\Halt\Motion.glb --fps 120 --html
```

Öffne `Motion.html` und betrachte die Bewegung von vorn und von der Seite. Bei 0,82 s zeigt die Handfläche nach vorn. In `Motion.json` stehen die Marke `stop_signal` unter `events` und die Messwerte unter `metrics`. Bewahre den Bericht neben der GLB auf. Mit installiertem NumPy prüft dieser Befehl alle Schlüsselbilder und zusätzlich die Mitte jedes der 288 Intervalle.

```powershell
python -B "$s\hand_check.py" .\work\Halt\Motion.glb --elbows --substeps 2
```

## Ein eigenes Rezept aufbauen

Wähle für jeden Eintrag in `clips` einen eindeutigen Namen `AN_…` aus Buchstaben A–Z, a–z, Ziffern und Unterstrichen. `label` ist der frei lesbare Titel. Pro Spur müssen die Zeiten innerhalb des Clips liegen und streng steigen. Ein einzelner Schlüssel hält einen Wert. Außerhalb der gesetzten Schlüssel bleiben die Randwerte erhalten. Die Werte dazwischen folgen einer formtreuen kubischen Interpolation.

- Für einen eigenen Bewegungsablauf verwende `duration` in Sekunden von 0,04 bis 120 und `body`. Ausgelassene Körperkanäle übernehmen die Standhaltung. Bei `loop: true` müssen Haltung und lokale Gelenkwinkel am Ende wieder anschließen.
- Für eine Geste auf einem bestehenden Clip ersetze `duration` und `body` durch etwa `"base":"walk","style":{"cycles":3},"time_unit":"phase"`. In diesem Modus läuft die Zeit aller Zusatzspuren und Ereignisse von 0 bis 1 über den **gesamten** Clip. Ohne `time_unit` gelten Sekunden. Siehe [Grüßen und Zweihandgriff im Gehen](../assets/examples/signals.json).
- Mehrere Rezepte lassen sich mit wiederholtem `--poses` kombinieren. Die zusätzlich mit `--clips` gewählten Basisanimationen erscheinen als eigene Clips.

## Koordinaten und Spuren

Längen stehen in Metern, Drehwinkel in Grad. +Y zeigt nach oben, +Z nach vorn, +X zur anatomisch linken Seite. Der Boden liegt bei Y = 0. Jede Zeile beginnt mit der Zeit `t`.

| Spur | Schlüssel und Bezug |
|---|---|
| `body.root` | `[t,x,z,heading]` für den Weg am Boden und die Drehung um Y. |
| `body.hips` | `[t,x,y,z]` für die Beckenmitte in Weltkoordinaten. |
| `body.pelvis`, `body.chest`, `body.head` | `[t,yaw,pitch,roll]` als absolute Orientierung um Y, X und Z. |
| `body.left_arm`, `body.right_arm` | `[t,Schwung,Ellenbogenbeugung,Abspreizung,Einwärtsdrehung,Handgelenkwinkel]`. |
| `body.left_foot`, `body.right_foot` | `[t,x,z,yaw,pitch,Hub]` für den Fußanker in der Welt. Optional folgt der absolute Zehenwinkel. Gleiche Spaltenzahl für die ganze Spur verwenden. |
| `gaze` | `[t,x,y,z,Gewicht]` für ein Blickziel relativ zu `Root`. Bewegt Hals und Kopf. |
| `joints` | Objekt mit AERO-Knochennamen wie `RightIndex2`. Je Spur `[t,yaw,pitch,roll]` als zusätzliche lokale Drehung **nach** der IK. |

Halte Fußanker und Fußrichtung in der Standphase fest. Positiver Hub löst den Bodenkontakt. Positiver Pitch hebt die Ferse. Für den optionalen Zehenwinkel gilt beim Abrollen `0 ≤ Zehenwinkel ≤ Pitch ≤ 100`. Für AEROs Schuh die Differenz zwischen Fuß und Zehen möglichst unter 65° halten. Bei bewegter Wurzel die Weltbahnen für Becken und Füße mitplanen. [Knien und Aufheben](../assets/examples/retrieve.json) zeigt einen vollständigen Ablauf.

## Hände und Gegenstände

Unter `hands.left` oder `hands.right` steuert `position` das Handgelenk relativ zu `Root`. `rotation` verwendet dieselben drei Winkel wie der Kopf, hier relativ zu `Root`. `pole` gibt die gewünschte Ellenbogenrichtung als Vektor an. `weight` blendet von der Ausgangsbewegung bei 0 zum Ziel bei 1. Ohne Gewicht gilt 1. Bei einem Reichweitenfehler über standardmäßig 2 mm zuerst Ziel oder Oberkörper versetzen. `reach_mm` ändert die Fehlerschwelle.

- `shape` versteht `rest`, `relaxed`, `open`, `spread`, `fist`, `grip`, `ready`, `pinch`, `point`, `two` und `thumbs_up`. Eigene Werte wie `[0.6,[0.29,0.21,0.29,0.34,0.4,0.09]]` setzen ab der Zeitangabe die Beugung von Daumen bis Kleinfinger in 0 bis 1 und die Spreizung in −1 bis 1.
- Alternativ führt `"opposition":[[0,0],[5,1]]` in einem fünfsekündigen Clip den Daumen zu allen vier Fingerkuppen und zurück. Pro Hand nur eine der beiden Fingerspuren setzen. Der eingebaute Clip `--clips opposition` enthält zusätzlich die sieben Kontaktmarken für den Prüfer.
- Für ein Objekt verwende `prop.position` und `prop.rotation` relativ zu `Root` sowie `prop.grips.right` oder `left` mit einem objektlokalen `center`. Das ersetzt die freien Positions- und Rotationsspuren der betreffenden Hand. `hands.right.approach` kann die Hand beim Annähern relativ zu `Root` versetzen. `prop.attached` begrenzt das Messfenster für den Griff. Anfahrt und Loslassen über Gewicht, Versatz und Fingerform animieren. Siehe [Griffrezepte](../assets/examples/holds.json) und [Objektprüfung](props.md).

## Abnahme auf dem Zielrig

Prüfe `slip_mm`, `penetration_mm`, bei vollem Handgewicht `wrist_mm` und im Griffzeitraum `grip_mm`. Nachträgliche Gelenkdrehungen können einen Kontakt wieder lösen. Die Messungen betreffen definierte Punkte. Prüfe [Handflächen und Finger](hands-check.md) sowie die sichtbaren Sohlen und Stofffalten separat. Nach dem [Retargeting](blender.md) Fingerzuordnung, Zehen, Reichweite und Griffweite am Zielmodell erneut kontrollieren. Fehlende Fingerknochen und abweichende Handproportionen können die Auflage verändern.
