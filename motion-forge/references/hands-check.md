# Hände und Finger prüfen

Bei Rezepten mit Fingerspuren plant Motion Forge die Wege der Finger nach der Arm-IK. Anschließend prüft `scripts/hand_check.py` die tatsächlich gespeicherte Bewegung an den verformten Dreiecken der GLB. Für den Export genügt Python. Das separate Prüfskript benötigt zusätzlich NumPy und die aktuelle Aero-Bindepose mit 53 Gelenken.

## Probelauf in PowerShell

Setze `$skill` auf das Verzeichnis der Skill-Datei und wähle einen neuen Ausgabeordner. Installiere NumPy bei Bedarf mit `python -m pip install numpy`.

```powershell
$skill = (Resolve-Path .\motion-forge).Path
$s = Join-Path $skill 'scripts'
$e = Join-Path $skill 'assets\examples'
python -B "$s\forge.py" --out .\work\Gesten01\Take.glb --clips fingers opposition --poses "$e\cadence.json" --fps 120 --html
python -B "$s\hand_check.py" .\work\Gesten01\Take.glb --json .\work\Gesten01\Handpruefung.json
python -B "$s\hand_check.py" .\work\Gesten01\Take.glb --clip AN_Cadence --substeps 4 --elbows --json .\work\Gesten01\Detail.json
```

In `Take.html` zeigt **AN_Cadence** vier Klatschkontakte und eine beidseitige Handzeichenfolge. Die rechte Hand beginnt jeweils etwas früher. Beim Wechsel von der Faust über Daumen hoch, Zeigen und V-Zeichen zum Pinzettengriff arbeiten Schlüsselbeine, Handgelenke und Blick zusammen. Für die Nahansicht die Geschwindigkeit reduzieren. Die erste Berührung liegt bei etwa 0,95 s, die beiden Pinzettengriffe bei 3,94 und 4,07 s.

## Was im Rezept passiert

- Bei `hands.left.shape` und `hands.right.shape` prüft der Planer die Quaternionen zwischen den Exportbildern. Kommt der Daumen einer Fingerkuppe zu nahe, hebt sich seine Basis bereits vor dem Engpass. Die Korrektur klingt danach wieder aus. Die Berechnung verwendet kleine konvexe Abschnitte des verformten Aero-Handschuhs.
- Ein `pinch` zwischen zwei Bildern erhält bei Bedarf eine kurze Haltephase. Bei der Spur `opposition` kann der Planer eine zu kurze Kontaktpause auf beide benachbarten Bilder verteilen, wenn die Marke im vorgesehenen Kontaktfenster liegt. Die übrigen Finger behalten ihre Bewegung.
- Bei zwei positionierten, offenen Händen mit zueinander zeigenden Handflächen passt der Planer vor dem Kontakt die Fingerstreckung an. Seitlich versetzte Hände prüft er zusätzlich an den einzelnen Fingerabschnitten. Wechseln die Handgelenke innerhalb eines Bildintervalls die Seiten, untersucht er den Weg dazwischen mit zusätzlichen Stichproben. Handgelenke und Griffziele bleiben an ihren vorgegebenen Positionen. Bei zu engem Handabstand nennt die Fehlermeldung den Zeitpunkt und den für die Ausrichtung geschätzten Mindestabstand.
- Für bestehende Objektgriffe und direkte Überschreibungen der Fingergelenke bleibt die gezielt bearbeitete Hand geschützt. Verschränkte Finger, ein Händedruck und andere komplexe Kontaktformen benötigen eine eigene Bewegungsplanung. Die nachgeschaltete Prüfung erfasst auch bei ihnen Kreuzungen der Handflächen und Finger.
- In der begleitenden JSON dokumentiert `clips[].finger_plan` tatsächlich angewandte Korrekturen. `max_thumb_lift_deg` und `frames_lifted` beschreiben die zusätzliche Daumenhebung. `pinch_holds` und `opposition_holds` zählen angepasste Zielphasen. `open_contact_frames` zählt pro Seite und Finger die für die Annäherung geänderten Bilder.

Für schnelle Fingerspuren gilt eine technische Grenze von 2.400 Grad/s je lokalem Gelenk. Das entspricht 20 Grad pro Bild des 120-Hz-Masters. Hinzu kommt die allgemeine Obergrenze von 55 Grad pro Exportintervall. Die erste Grenze begrenzt die Bewegungsgeschwindigkeit im Werkzeug, die zweite den Winkelsprung bei niedriger Abtastrate. Beide Werte sind technische Vorgaben. Bei Überschreitung der Geschwindigkeit die Übergänge verlängern. Bei zu großen Winkelsprüngen kann auch eine höhere Abtastrate helfen.

## Kontakte markieren

Die folgenden beiden Größen beziehen sich auf verschiedene Stellen der Oberfläche. Verwende die zur Aufgabe passende Marke im Feld `events` des [Posenrezepts](poses.md).

```json
[
  {"time": 0.95, "event": "hand_contact"},
  {"time": 3.935, "event": "opposition", "side": "right", "digit": "Index"}
]
```

`hand_contact` verlangt am markierten Zeitpunkt eine Berührung zwischen den beiden Handschuhen. Der Prüfer berechnet den kleinsten Abstand zweier Dreiecke einschließlich Kanten und Flächeninneren. `contacts[].pair` nennt die beteiligten Bereiche. Bei einer Klatschbewegung dort auf `LeftHand` und `RightHand` achten, wenn tatsächlich die Handflächen zusammentreffen sollen. Eine Kreuzung am markierten Zeitpunkt ist auch bei Abstand null ein Fehler. Eine Marke allein verschiebt keine zu weit entfernten Handgelenke.

`opposition` vergleicht den Spitzenpunkt des Daumens mit der Kuppe von `Index`, `Middle`, `Ring` oder `Little` derselben Hand. Für beide Markentypen beträgt die Standardtoleranz 0,5 mm. `--tolerance-mm` ändert sie. Ohne Kontaktmarke gibt es keine Abstandsvorgabe.

## Prüfdichte und Befunde

Ohne weitere Optionen prüft das Werkzeug beide Hände einzeln und gegeneinander. Es untersucht alle Schlüssel und fügt bei schnellen Gelenkdrehungen oder rascher Annäherung Zwischenbilder ein. Die adaptive Unterteilung orientiert sich an 3,5 Grad lokaler Drehung oder 6 mm relativer Handbewegung im Nahbereich und ist auf 16 Schritte pro Intervall begrenzt.

| Option | Wirkung |
|---|---|
| `--clip AN_FingerWave` | Einen Clip auswählen. Die Option darf wiederholt werden. |
| `--side right` oder `--side left` | Nur eine Hand und deren eigene Kontaktmarken prüfen. Für Hand-Hand-Kontakte die Voreinstellung `both` beibehalten. |
| `--elbows` | Zusätzlich jeden ausgewählten Ellenbogen auf Eigenüberschneidungen prüfen. |
| `--step 8` | Jeden achten Schlüssel und den letzten prüfen. `--step 1` prüft ausschließlich die Schlüssel. |
| `--substeps 8` | Jedes Intervall in acht Schritte teilen, einschließlich sieben Zwischenbildern. Das ist bei schnellen Zeichenfolgen mit 24 Hz sinnvoll. |

`--step` und `--substeps` ersetzen die adaptive Abtastung und schließen einander aus. Markierte Kontakte werden immer separat zum Ereigniszeitpunkt gemessen, soweit die jeweilige Hand ausgewählt ist. Auch bei einer groben Abtastung prüft das Werkzeug dann alle Finger der beteiligten Hand auf Durchstöße und Falten. So fällt beim Pinzettengriff auch ein Mittelfinger auf, der den Ringfinger schneidet.

| Feld im Prüfbericht | Bedeutung |
|---|---|
| `regions.LeftHand`, `regions.RightHand` | Jede Hand für sich, mit eventuellen Eigenüberschneidungen. |
| `between_hands` | Kreuzungen zwischen linkem und rechtem Handschuh. Bei einseitiger Prüfung ist das Feld `null`. |
| `max_pairs`, `peak_time_s`, `example_pair` | Größte Zahl gleichzeitig kreuzender Dreieckspaare, Zeitpunkt und Beispiel mit dominanten Gelenken. |
| `bad_samples` | Zahl der untersuchten Zeitpunkte mit einem Fehler im jeweiligen Bereich. |
| `max_flipped`, `min_dot`, `min_dot_face` | Entartete oder nach innen gekippte Flächen. Ein Skalarprodukt ≤ 0 zwischen Dreiecksnormaler und gemittelten verformten Ecknormalen weist auf eine Falte oder fehlerhafte Schattierung hin. |
| `contacts[].gap_mm`, `contacts[].passed` | Gemessener Kontaktabstand in Millimetern und Ergebnis der jeweiligen Marke. |
| `contacts[].surface_errors`, `contacts[].crossings` | Fehler je Handschuh am exakten Kontaktzeitpunkt und bei `hand_contact` zusätzlich die Zahl der Schnittpaare zwischen den Handschuhen. |

Der Prozess endet mit Code 0 bei bestandener Prüfung, 1 bei einem Befund und 2 bei ungültigen Eingaben. `--replace` ersetzt einen vorhandenen Prüfbericht. Die begleitende Animations-JSON bleibt geschützt.

Der Prüfer erkennt transversale Flächenkreuzungen an den untersuchten Zeitpunkten. Bloße Berührungen und koplanare Überlagerungen gelten nicht als Durchstoß. Zwischen den Stichproben können kurze Fehler verborgen bleiben. Kontakte mit dem übrigen Körper, Oberflächen eines anderen Zielmodells und [Requisiten](props.md) benötigen eigene Prüfungen. Bei einem Befund die Stelle in der [Nahaufnahme](film.md) betrachten, den Griffwinkel oder die zeitliche Staffelung korrigieren und die exportierte Datei erneut prüfen.
