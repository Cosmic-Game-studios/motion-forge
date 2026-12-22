# Mimik, Blick und Mundformen

## Den Blick vor die Geste setzen

Dieses 2,4 Sekunden lange Beispiel passt zum [Stoppsignal](poses.md). Die Augen bewegen sich zuerst, dann dreht sich der Kopf. Bei 0,82 s betonen die Brauen den Handimpuls. Ein Lidschlag begleitet die Rückkehr zur Ruhe. Die Mundformen skizzieren das Wort „Stopp“ anhand frei gesetzter Zeiten. Es gibt keine Tonspur.

Speichere das Rezept als `Halt.face.json` in UTF-8. Setze `$mf` auf das Skill-Verzeichnis und wähle einen neuen Ausgabeordner.

```json
{
  "clips": [{
    "name": "AN_HaltFace", "duration": 2.4, "loop": true,
    "poses": [
      {"t":0,"head":[0,0,0],"curves":{}},
      {"t":0.34,"head":[-12,-1,0],"curves":{"browInnerUp":0.31,"eyeWide":0.27}},
      {"t":0.82,"head":[-16,3,1],"curves":{"browDown":0.42,"eyeSquint":0.17}},
      {"t":1.46,"head":[-14,1,1],"curves":{"browDown":0.21,"eyeSquint":0.08}},
      {"t":2.4,"head":[0,0,0],"curves":{}}
    ],
    "gaze": [[0.10,-0.36,0.04],[0.44,-0.11,0],[1.59,0,0]],
    "blinks": [[1.63,0.18,1]],
    "visemes": [[0,"rest"],[0.59,"SH"],[0.67,"TDN"],[0.82,"OH",0.9],[0.99,"MBP"],[1.15,"rest"]]
  }]
}
```

```powershell
$mf = (Resolve-Path .\motion-forge).Path
$s = Join-Path $mf 'scripts'
python -B "$s\face.py" .\Halt.face.json .\work\Mimik\Face.json --fps 120 --html
```

Öffne `Face.html` lokal. Kontrolliere den Blick bei 0,1 bis 0,44 s, die Mundrundung um 0,82 s und den Lippenschluss um 0,97 s. Das Rezept erzeugt 30 aktive Gesichtskanäle und 289 Abtastwerte je Spur einschließlich Schlussbild. Eine im Editor gespeicherte Einzelpose enthält `head` und `curves`. Ergänze `t` und setze sie an der passenden Stelle in die Quellliste `poses` ein. Enthält die Pose bereits einen Lidschlag oder ein Visem, prüfe die Überlagerung mit den Ereignisspuren.

Für Körper und Gesicht im selben Durchlauf beide Rezepte im Arbeitsverzeichnis ablegen.

```powershell
python -B "$s\pipeline.py" --out .\work\HaltGesamt --poses .\Halt.pose.json --face .\Halt.face.json --fps 120
```

Die Pipeline erzeugt getrennte Vorschauen `Motion.html` und `Face.html`. Der Helm von AERO hat keine Gesichtskanäle. Für die Kombination auf einer eigenen Figur beide Clips bei derselben Zeit starten und festlegen, welche Spur den Kopf führt. Sonst kann die Kopfdrehung doppelt wirken.

## Spuren planen

Das Quelldokument enthält nur die Liste `clips`. Ein Clip braucht einen eindeutigen Namen wie `AN_HaltFace` und `duration` von 0,1 bis 120 Sekunden. `label` ist optional. Setze alle Zeitpunkte innerhalb der Dauer. Posen und Blickziele müssen je Spur streng aufsteigen.

| Feld | Aufbau und Verhalten |
|---|---|
| `poses` | Jede Pose ist ein vollständiges Ziel mit `t` in Sekunden. Ausgelassene Kanäle in `curves` gehen dort auf 0 zurück. Ausgelassenes `head` setzt alle Kopfwinkel auf 0. |
| `head` | `[yaw,pitch,roll]` in Grad. Jeder Betrag muss unter 120° liegen. Kleine Drehungen lassen genug Spielraum für die Augen. |
| `curves` | Morph-Gewichte von 0 bis 1. Für ein kurzes einseitiges Lächeln etwa `{"mouthSmileLeft":0.44,"mouthSmileRight":0.17}` setzen. |
| `gaze` | `[Start,x,y]` mit normierten Zielen von −1 bis 1. Positives x führt zur linken Seite der Figur, positives y nach oben. Der Generator setzt die Blickbewegung mit kurzem Überschwingen um. |
| `micro` | Stärke der zusätzlichen kleinen Augenbewegungen von 0 bis 0,08. Standard 0,014. Für einen unbewegten Testblick auf 0 setzen. |
| `blinks` | `[Start,Dauer,Stärke]` in Sekunden, Sekunden und 0 bis 1. Dauer 0,075 bis 0,8 s. Rechts beginnt die Bewegung 6 ms später. |
| `visemes` | `[Zeit,Name]` oder `[Zeit,Name,Stärke]` mit Stärke 0 bis 1,5. Standard 1. Die Zeiten geben die Zielmomente der Lautformen an. |

Für `"loop":true` setze gleiche vollständige Posen bei 0 und am Ende. Führe den Blick rechtzeitig nach `[0,0]` zurück und rahme eine Sprechfolge mit `rest` ein. Die Schleifenprüfung vergleicht auch die endgültigen Kurven nach Blick, Blinzeln und Mundbewegungen.

## Verschlüsse planen

Für einen vollständigen Lidschlag setze die Stärke auf 1. Plane die gesamte Bewegung innerhalb des Clips ein. Für einen Zwinkerimpuls animiere `eyeBlinkLeft` oder `eyeBlinkRight` direkt in den Posen. Mit `mouthClose` auf 1 bleiben die Lippen auch beim Lächeln geschlossen. Setze zwei volle Posen an den Anfang und das Ende einer längeren Haltezeit.

Für M, B und P nutze `MBP` mit Stärke 1. Der Verschluss liegt 25 ms vor der Lautmarke. Die Stärke steuert auch den Kontakt. Bei 0,7 darf ein Spalt bleiben. Für ein leiseres, vollständig geschlossenes „M“ behalte die Stärke 1 und reduziere die Intensität der angrenzenden Laute.

Der Generator sichert den nächstliegenden Abtastwert für den gemeinsamen Blinkhöhepunkt, für `MBP` und für direkt gesetzte volle Verschlüsse. Bei 24 Hz beträgt der halbe Bildabstand rund 21 ms, bei 120 Hz rund 4 ms. Für präzise Vergleiche die Dauer so wählen, dass Dauer mal Bildrate ganzzahlig ist. Bei einer anderen Dauer verteilt der Generator das gerundete Bildraster über die Quellzeit. Kurze Ereignisse können bei niedriger Rate auf dasselbe Bild fallen. Prüfe nach jeder Konvertierung mit reduzierter Bildrate erneut, ob der Kontakt erhalten blieb.

## Die 52 Gesichtskanäle

Bei den folgenden 18 Paaren bezeichnet der Grundname in der Quelle beide Seiten. Für eine einzelne Seite `Left` oder `Right` direkt anhängen. Im Ergebnis stehen getrennte Kanäle, zum Beispiel `eyeBlinkLeft` und `eyeBlinkRight`.

- Augen und Brauen verwenden `eyeBlink`, `eyeLookDown`, `eyeLookIn`, `eyeLookOut`, `eyeLookUp`, `eyeSquint`, `eyeWide`, `browDown` und `browOuterUp`.
- Mund, Wangen und Nase verwenden `mouthSmile`, `mouthFrown`, `mouthDimple`, `mouthStretch`, `mouthPress`, `mouthLowerDown`, `mouthUpperUp`, `cheekSquint` und `noseSneer`.

Die 16 Einzelkanäle heißen `jawForward`, `jawLeft`, `jawRight`, `jawOpen`, `mouthClose`, `mouthFunnel`, `mouthPucker`, `mouthLeft`, `mouthRight`, `mouthRollLower`, `mouthRollUpper`, `mouthShrugLower`, `mouthShrugUpper`, `browInnerUp`, `cheekPuff` und `tongueOut`.

## Sprachbewegung und Übertragung

Setze Viseme nach einem vorliegenden Sprechzeitplan. Die verfügbaren Ziele heißen `rest`, `MBP`, `FV`, `AH`, `EH`, `EE`, `OH`, `OO`, `L`, `TDN`, `SH`, `SZ` und `KG`. Plane mindestens 30 ms zwischen Zielen ein. Der Generator zieht `MBP` und `FV` um 25 ms, `OO` und `OH` um 12 ms vor. Danach muss die Zeitfolge noch streng steigen. Für ein neues Wort zuerst die Schließlaute prüfen und dann Vokale und Betonung anpassen. Das Skript liest kein Audio ein.

Bei überlagerten Ausdrucks- und Lautkurven übernimmt der Generator zunächst je Kanal den größeren Wert. Danach stimmt er zusammenwirkende Kanäle ab. Ein Lächeln kann die Lippen leicht öffnen und die Augen verengen. Die verbleibende Lidöffnung begrenzt `eyeWide` und `eyeSquint`. Gegenläufige Blickwerte heben sich anteilig auf. Der Lippenschluss begrenzt Kieferöffnung, Trichterform, Zungenaustritt und das Auseinanderziehen der Lippen. Mundwinkel, Brauen und Blickrichtung bleiben unabhängig beweglich. Auf diese Weise kann ein einzelner Ausdruck mehrere der 52 Kurven aktivieren.

`Face.json` enthält `fps`, die aktiven Kurven und drei getrennte Kopfspuren je Clip. Jeder Eintrag bei Index `i` gehört zur Zeit `i / fps`. Fehlende Kurven sind neutral. Beim Übertragen auf eigene Morph Targets die Namen und anatomischen Seiten zuordnen. Teste zunächst einseitiges Blinzeln, Kieferöffnung und einseitiges Lächeln. Prüfe danach Zähne, Lippenkontakt und Lidabdeckung in der tatsächlichen Spielansicht. Eine lineare Morph-Mischung kann anders aussehen als die korrigierte HTML-Vorschau.

Weitere Beispiele stehen in [acting.json](../assets/examples/acting.json). Die animierte Büste lässt sich als [GLB exportieren und auf Kontakt prüfen](face-glb.md). Für den [FBX-Export](fbx.md#gesichtsbüste-mit-52-morph-targets) verwende das neutrale Gesichtsrig und übertrage die Kurven separat. Erzeuge Kurven, Vorschau und Büste mit derselben Skill-Version neu. Die Korrekturen an Lidern und Lippen stecken auch in der Geometrie.
