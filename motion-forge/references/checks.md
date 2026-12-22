# Kontakte, Export und Bildqualität prüfen

So prüfst du eine Szene nach einem Eingriff. Für endgültige schnelle Bewegungen verwende 120 Hz. Speichere Bericht und GLB mit demselben Basisnamen im selben Verzeichnis. Nutze einen frischen Ausgabepfad für jeden Versuch.

## Kurzer Durchlauf

```powershell
$mf = (Resolve-Path .\motion-forge).Path
$s = Join-Path $mf 'scripts'
python -B "$s\selftest.py"
python -B "$s\selftest.py" --matrix --report .\Matrix.json
python -B "$s\pipeline.py" --out .\Probe --demo --fps 120 --cycles 4
python -B "$s\hand_check.py" .\Probe\Motion.glb --elbows --json .\Probe\Haende.json
python -B "$s\prop_check.py" .\Probe\Motion.glb --substeps 2 --json .\Probe\Objekte.json
```

Der Selbsttest benötigt nur die Standardbibliothek. Er testet die erzeugten Dateien und die Nutzdaten der Vorschau. Die Matrix wiederholt den Körper- und Gesichtsexport mit 24, 25, 30, 48, 50, 60, 90 und 120 Hz. Ein eigenständiger Test im Browser bleibt nötig. Die beiden Geometrieprüfungen benötigen NumPy. [Handprüfung](hands-check.md) und [Requisiten](props.md) beschreiben die gemessenen Teilflächen und Einschränkungen.

## Bericht lesen

`forge.py` liest die ausgegebenen Gleitkommazahlen der GLB zurück. `measure.py` baut die Gelenkwelt aus den lokalen Transformationen auf und prüft je Intervall vier Zeitpunkte einschließlich Anfang. Der letzte Schlüssel wird zusätzlich geprüft. Translationen werden linear interpoliert, Rotationen sphärisch. Bei einer ortsfesten Variante berücksichtigt die Messung den ausgelagerten Weg.

| Feld je Clip | Bedeutung | Wenn der Wert zu groß ist |
| --- | --- | --- |
| `slip_mm` | Größter horizontaler Versatz einer als fix markierten Ferse, eines Ballens oder einer Spitze während desselben Kontakts | Den Drehpunkt zwischen Ferse, Ballen und Spitze passend zur Phase wechseln. |
| `penetration_mm` | Größte Bodentiefe der drei Sohlenmarker über alle Zeitpunkte | Schuhprofil, Fußwinkel und tatsächliche Meshsohle prüfen. |
| `contact_height_error_mm` | Betrag der Höhenabweichung eines aktiven Kontaktpunkts | Abhebezeit und Fußpol prüfen. |
| `key_slip_mm`, `key_penetration_mm` | Dieselben Maxima nur an gespeicherten Schlüsseln | Sind nur die Zwischenbilder auffällig, Abtastrate erhöhen und Kurven glätten. |
| `wrist_mm`, `grip_mm` | Abstand von Handgelenk und Griffzentrum zu den Zielen bei voller Bindung | Reichweite, Polrichtung, Handflächenversatz und Objektorientierung prüfen. |
| `seam_deg`, `seam_mm` | Sprung der lokalen Gelenkwinkel und der Beckenposition an einer Schleifengrenze | Endpose und Geschwindigkeit zum Anfang abstimmen. Der absolute Root-Weg darf weiterlaufen. |
| `max_step_deg` | Größte lokale Winkeldifferenz zwischen zwei Schlüsseln | Kurvensprünge oder Wechsel der Lösungsseite untersuchen. |

Die technischen Abbruchgrenzen stehen in `measure.violations`. Gespeicherte Sohlenmarker dürfen maximal 0,05 mm driften oder eindringen. Zwischen Schlüsselbildern gilt für beide Größen ein frequenzabhängiges Limit von `3 × (60 / fps)²` mm. Bei 120 Hz sind das 0,75 mm, bei 24 Hz bereits 18,75 mm. Ein bestandener 24-Hz-Test kann deshalb sichtbare Fehler enthalten. Für Griffe zusätzlich `unreachable_mm`, `wrist_mm`, `grip_mm`, die Geometrie und die reale Handform prüfen. Ohne Kontaktmarkierungen kann ein Wert von null auch bedeuten, dass es keinen markierten Kontakt gab.

## Was das Auge beurteilen muss

- **Gang** In der Seitenansicht Ferse, Sohlenkante, Zehen, Kniestreckung und die Bewegung des Kopfes über dem Standbein verfolgen. Von vorn prüfen, wohin sich das Becken verlagert. Ein durchgehend gleich stark schwingender Rumpf kann mechanisch wirken.
- **Sprung** Erst Gewicht absenken, dann zügig abdrücken. Bei `aerial` und `trick` den Schwerpunkt, die freie Flugphase und das Abfangen nach dem ersten Kontakt prüfen. Das zugrunde liegende Massenmodell ist eine Näherung.
- **Stütz und Finger** Beide Hände von innen und von außen ansehen. Prüfe Fingerkuppen, den Raum zwischen Daumen und Zeigefinger, die Ellenbogen und die Schulter vor dem Lastwechsel. Beim Aufheben auch den Moment unmittelbar vor und nach dem Andocken prüfen.
- **Gesicht** Blick, Kopf und Lider getrennt sowie zusammen beurteilen. Achte beim Blinzeln auf sichtbare Augäpfel und bei Lippenverschluss auf die Zähne. Starke gleichzeitige additive Morph Targets können sich vom prozeduralen Gesicht im Viewer unterscheiden.
- **Eigene Figur** Die echte Geometrie im Zielprogramm in der vorgesehenen Spielkamera prüfen. Ein bestandener Test mit Aero deckt weder Kleidung noch andere Sohlen oder eine fremde Bindepose ab.

## Vergleich und Übergabe

```powershell
python -B "$s\compare.py" .\Probe\Motion.glb .\Probe\Grob.glb --hz 5
```

Die Kontrolle nutzt ausgewählte Posen desselben Clips und interpoliert dazwischen. Die Originaldaten enthalten bereits die ausgearbeitete Choreografie. Die Gegenüberstellung zeigt, was bei einer groben zeitlichen Abtastung und ohne erneutes Lösen der Zwischenkontakte verloren geht. Sie misst keinen Qualitätsabstand zu einem Menschen.

Nach einem Blender-Export `Bake.json` und `FBX/manifest.json` prüfen. In Unreal die gespeicherte Sequenz aus einer neuen Editorsitzung auswerten. Prüfe besonders die Root-Sperre im Spielmodus, Hand-Sockets, Kompression, die letzten zwei Frames der Schleife und die In-Place-Geschwindigkeit. Berichte die größte Abweichung, die konkrete Prüfstufe und sichtbare Restfehler getrennt.
