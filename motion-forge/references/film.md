# Studiofilm mit Motion Forge

Der optionale Renderer erzeugt aus der GLB einen MP4-Film mit Kamera, weichen Schatten, Kontaktanzeige und synthetischen Schritten. Der Film nutzt die exportierten Gelenkbewegungen. Für die Standbilder und den Film braucht er keine Aufnahmen.

## Einmalige Einrichtung

Die PowerShell-Beispiele starten im Projektordner mit `Figur.glb` und dem zugehörigen Bericht `Figur.json`. Setze `$skill` auf den Pfad zum entpackten oder installierten Skill. Die lokale Grafikkarte muss OpenGL 3.3 unterstützen. Für MP4 braucht der Renderer FFmpeg mit libx264 und AAC im Suchpfad, für `--verify` zusätzlich ffprobe.

```powershell
$skill = ".\motion-forge"
$film = Join-Path $skill "scripts\film\film.py"
python -m venv .\work\film-env
$py = ".\work\film-env\Scripts\python.exe"
& $py -m pip install numpy "Pillow>=10.1" moderngl glcontext scipy
& $py $film Figur.glb --list
```

## Film schneiden

Mit allen acht Standardclips entsteht der Regieschnitt mit neun Kapiteln, darunter die Schuhaufnahme bei einem Viertel der Originalgeschwindigkeit. Standard sind 1920 × 1080 Pixel und 60 Bilder pro Sekunde.

```powershell
& $py $film Figur.glb Studio.mp4 --showcase --verify
& $py $film Figur.glb Probe --stills --size 1280x720 --samples 4
```

`--clip` wählt einen exakten Animationsnamen aus der Liste. Für jede weitere Einstellung dieselbe Option erneut angeben. Eigene Namen, Leerzeichen und Wiederholungen sind möglich. Namen mit führendem Minus als `--clip=-Start` übergeben. Mit `--title` lässt sich jeder gewählten Einstellung eine eigene Beschriftung zuweisen.

```powershell
& $py $film Figur.glb Seitlich.mp4 --clip AN_Run --clip AN_Walk --angle -90 --rate 0.5 --repeats 2 --verify
& $py $film Figur.glb Sprung.mp4 --clip AN_Jump --title "Absprung und Landung" --silent
```

Für die **Laufstudie** reicht ein Export mit `AN_Run`. Die Kamera folgt der Figur zuerst seitlich, dann schräg von vorn und zuletzt seitlich mit halbem Tempo. Enthält die Datei zusätzlich `AN_Sprint` oder `AN_Walk`, folgen diese jeweils in Echtzeit und Zeitlupe. Eine kurze Schleife wird so oft wiederholt, dass mindestens vier Schritte des linken Fußes sichtbar sind, sofern Kontaktintervalle vorliegen.

```powershell
& $py $film Figur.glb Laufstudie.mp4 --run-study --samples 8 --preset fast --verify
```

## Actionstudie mit vier Szenen

Der Modus `--action-study` zeigt Antritt, Seitwärtssprung, Aufheben des Scanners und Zweihandgriff. Nach jeder Bewegung in Echtzeit folgt eine eigene Kamerafahrt in Zeitlupe. Vier Szenen ergeben acht direkt anwählbare Filmkapitel. Der Renderer verwendet für diesen Schnitt ein dunkleres Studio, eine gespiegelte Bodenprojektion und eine Schärfeebene auf der Figur oder dem Objekt.

```powershell
& $py "$skill\scripts\forge.py" --out .\work\Action.glb --fps 120 --clips burst skater --poses "$skill\assets\examples\retrieve.json" --poses "$skill\assets\examples\holds.json"
& $py $film .\work\Action.glb .\work\Action-Bilder --action-study --stills --size 1280x720 --samples 8
& $py $film .\work\Action.glb .\work\Action.mp4 --action-study --samples 20 --ss 2 --preset fast --verify
```

Die GLB braucht die vier Clips `AN_Burst`, `AN_SkaterBound`, `AN_Retrieve`, `AN_Ready` und den passenden JSON-Bericht mit Objektspuren. Weitere Clips bleiben bei diesem Schnitt unberücksichtigt. Die Kameras orientieren sich an den Ereignissen für Abbremsen, Absprung, Landung und Zugriff. Bei stark geänderten Posen zuerst mit `--stills` die Ausschnitte prüfen. `--clean` erzeugt die Szenen ohne Aufschriften und Bodenmarkierungen.

## Akrobatik in sechs Kapiteln

Das Skript `stunts.py` zeigt Rückwärtssalto, Liegestütz mit Rotation und 360°-Drehsprung jeweils in Echtzeit und aus einem zweiten Blickwinkel in Zeitlupe. Es verwendet aus einer gemeinsamen GLB nur `AN_Aerial`, `AN_Floorwork` und `AN_Aerial360`. Die mitgelieferte `Motion.glb` und ihre gleichnamige JSON-Datei genügen. Für eine eigene Fassung mit diesen drei Clips verwende beim Export `--clips aerial floorwork trick --fps 120`.

```powershell
& $py "$skill\scripts\film\stunts.py" Motion.glb Akrobatik.mp4 --verify
```

Der Film läuft mit 60 Bildern pro Sekunde. Die Geräusche folgen den Fußereignissen, den Handkontakten und der Geschwindigkeit der Körperteile. `--verify` kontrolliert zusätzlich in jedem Bild den Abstand der Figur zum Rand und zur Schrift. Für einen schnellen Test ergänze `--size 960x540 --ss 1 --samples 4`. Weitere Optionen zeigt `stunts.py --help`.

## Optionen

- `--all` spielt alle Clips in Dateireihenfolge. Für die individuelle Auswahl passt die Kamera den Ausschnitt an die bewegte Figur an. 0° zeigt die Vorderseite.
- `--stills` speichert drei PNG-Bilder je Einstellung im angegebenen Ordner. `--clean` entfernt Text, Raster und Blenden. `--silent` lässt die Tonspur weg.
- `--size 1280x720 --ss 1 --samples 4` beschleunigt Testläufe. `--verify` prüft Bildanzahl, Zeitstempel, Kapitel und die Länge einer vorhandenen Tonspur. `--replace` erlaubt das Ersetzen vorhandener Ziele.
- Die obere türkisfarbene Spur zeigt den geplanten Bodenkontakt des linken Fußes, die untere orangefarbene den des rechten. Bei In-Place-Clips rekonstruiert der Renderer den Weg aus dem Bericht. Mit `--meta Pfad.json` kann der Bericht separat angegeben werden. `--no-meta` verwendet nur eingebettete Ereignisse und lässt ausgelagerte Wege unberücksichtigt.

## Finger, Griffe und Bodenkontakt

Bei Clips mit Objektspur erzeugt der Renderer die passende Requisite aus `scripts/props.py`. Er folgt der Bewegung im zugehörigen JSON-Bericht und berechnet die Schatten zusammen mit der Figur. `--no-meta` lässt diese Requisiten weg. [Geometrie und Kontaktprüfung](props.md) beschreibt den Einzel-Export.

```powershell
& $py $film Figur.glb Fingerbilder --stills --detail right-hand --palm inside --arc 14
& $py $film Figur.glb Finger.mp4 --detail right-hand --angle -55 --tilt 15 --rate 0.5 --verify
& $py $film Figur.glb ZweiWinkel.mp4 --detail right-hand --angle 32 --tilt -9 --replay --replay-angle 74 --replay-tilt 10
& $py $film Figur.glb Fussarbeit.mp4 --clip AN_Walk --detail feet --angle -80 --repeats 2
```

- `--detail` wählt bei einer Requisite die beteiligten Hände und sonst die Füße. `--detail hands`, `--detail feet`, `--detail right-hand` und `--detail left-hand` setzen den Bildbereich ausdrücklich.
- Bei einer Einzelhand wählt `--palm inside` die mittlere Blickrichtung zur Handfläche. `--palm outside` zeigt den Handrücken. Eine freie Gradangabe mit `--angle` und `--tilt` hat Vorrang. Positive Neigung bedeutet einen Blick von oben. Vor dem Film mit drei Standbildern prüfen, ob der Körper die Sicht verdeckt.
- `--arc 14` fährt von −7° bis +7° relativ zur Mittelrichtung. Einzelhände verwenden diese Fahrt automatisch. `--arc 0` hält den Blickwinkel fest. Die Kamera folgt weiterhin der Hand. `--zoom 1.15` vergrößert den Ausschnitt um 15 Prozent. Werte über 1 können Fingerspitzen anschneiden.
- `--replay` ergänzt je Einstellung eine Detailwiederholung mit halbem Tempo. Die Wiederholung zeigt einen Durchlauf des Clips. In Verbindung mit `--detail` übernimmt sie den ausgewählten Bildbereich. Mit `--replay-angle` und `--replay-tilt` kann sie denselben Ablauf aus einer zweiten Perspektive zeigen.

## Zwei Fassungen vergleichen

Für einen fairen Vergleich dieselbe Figur, dieselben Objektspuren und dasselbe Timing verwenden. Die linke Datei enthält die Referenz aus Schlüsselposen, rechts läuft die ausgearbeitete Animation. Das Filmmodul erwartet bereits erzeugte Fassungen. Die Prüfung kontrolliert Namen, Dauer, Schleifenmodus, Requisitentyp und die Bezeichnung und Einheit einer angegebenen Messgröße.

```powershell
& $py $film Complex.glb Vergleich.mp4 --compare Sparse.glb --replay --verify
& $py $film Complex.glb Griffbilder --compare Sparse.glb --detail hands --stills
```

Zu beiden GLBs gehört der gleichnamige JSON-Bericht. Andere Dateipfade lassen sich rechts über `--meta` und links über `--compare-meta` angeben. Beide Bildhälften verwenden identische Zeitpunkte, Brennweite, Kamerabahn, Bodenkoordinaten und Beleuchtung. Die Tonspur stammt aus den Fußereignissen der rechten Fassung. `--clean` blendet auch die Seitenbeschriftungen aus.

Für die Messzeile in beiden Berichten denselben Schlüssel `comparison` pro Clip ergänzen. Der Wert wird aus dem jeweiligen Bericht gelesen und bleibt während der ganzen Einstellung sichtbar. Einen Spitzenwert im Feld `label` entsprechend benennen. Ein mögliches Format ist

```json
{"comparison":{"label":"Max. Griffabweichung","value":2.37,"unit":"mm","focus":"hands"}}
```

`focus` ist optional. Erlaubt sind `hands`, `feet`, `right-hand` und `left-hand`. Fehlt das gesamte Feld auf beiden Seiten, bleiben die Seitenüberschriften ohne Messzeile sichtbar.

## Grenzen

Unterstützt werden Motion-Forge-GLBs mit einem geriggten Mesh, synchron abgetasteten Positions- und Rotationsspuren und höchstens 64 Gelenken. Eine Requisite belegt einen dieser 64 Plätze. Fehlen Fußereignisse, bleibt der Film stumm. Der Renderer verwendet lokale Systemschriften. Mit `--font Pfad.ttf` lassen sich zusätzliche Schriftzeichen für die Cliptitel abdecken.
