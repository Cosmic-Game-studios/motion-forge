# Requisiten und Kontaktprüfung

Die beiden Spielobjekte entstehen lokal aus prozeduraler Geometrie. `device` ist ein Industriescanner mit schrägem Display, `carbine` ein fiktives Zweihandmodell. Alle Längen sind in Metern angegeben. Die lokale Y-Achse zeigt nach oben, Z nach vorn und X zur linken Seite der Figur.

## Starres Objekt exportieren

```powershell
$skill = ".\motion-forge"
$scripts = Join-Path $skill "scripts"
python -B "$scripts\props.py" --model device --out .\work\Scanner.glb
python -B "$scripts\props.py" --model carbine --out .\work\Carbine.glb
```

Der Export benötigt nur die Python-Standardbibliothek. Die GLB enthält ein starres Mesh mit PBR-Materialien und einem Knoten ohne Positionsversatz. Bei einem vorhandenen Ziel ist `--replace` zum Überschreiben erforderlich. Die Griffpunkte stehen im Knoten unter `extras.grips`.

| Modell | Hauptgriff | Zweiter Griff |
|---|---|---|
| `device` | `[0, 0, 0]` | entfällt |
| `carbine` | `[0, 0, 0]` | `[0, 0, 0.264]` |

Die Figur hält den Hauptgriff typischerweise rechts. Der Griff hat rund 16 mm Radius und verläuft entlang der lokalen Y-Achse. Für ein eigenes Skript liefert `props.build(model)` zwei Listen mit Materialien und indizierten Dreiecksnetzen. `props.glb_bytes(model)` erzeugt dieselbe Geometrie als binäre GLB.

Die animierte Figur und die starre Requisite sind getrennte Dateien. In der JSON-Datei der Figur enthält der jeweilige Clip unter `prop.transforms` für jedes Zeitsample den Vektor `[x,y,z,qx,qy,qz,qw]` relativ zu `Root`. Die Objektmatrix in Weltkoordinaten ergibt sich aus der Weltmatrix von `Root` multipliziert mit dieser lokalen Matrix. Die Beispielposen in `assets/examples/holds.json` zeigen die zugehörigen Griffziele.

## Durchdringungen prüfen

Der Prüfer benötigt NumPy und den passenden JSON-Bericht neben der animierten GLB. Er läuft ohne OpenGL. Die Python-Umgebung aus [film.md](film.md) enthält NumPy bereits. Andernfalls kann eine eigene virtuelle Umgebung verwendet werden.

```powershell
python -m venv .\work\prop-env
$py = ".\work\prop-env\Scripts\python.exe"
& $py -m pip install numpy
python -B "$scripts\forge.py" --out .\work\Haltung.glb --poses "$skill\assets\examples\holds.json" --fps 120
& $py -B "$scripts\prop_check.py" .\work\Haltung.glb --step 12
& $py -B "$scripts\prop_check.py" .\work\Haltung.glb --substeps 2 --tolerance-mm 1 --json .\work\Kontakt.json
```

1. Mit `--step 12` zunächst jeden zwölften Abtastwert und den Endwert prüfen. Für eine belastbare Abnahme ohne `--step` alle exportierten Zeitpunkte prüfen. `--substeps 2` nimmt zusätzlich die Intervallmitten auf.
2. Der Test umfasst alle Clips mit Objektspur. Mit `--clip AN_Scanner` lässt er sich auf einzelne Clips begrenzen. Die Option darf wiederholt werden. `--meta` setzt einen getrennten Pfad zum Animationsbericht.
3. Standardmäßig liegt die Grenze bei 1 mm. Der Exitcode 0 meldet die Einhaltung, 1 eine Überschreitung und 2 ungültige Eingaben. `--json` schreibt den Befund auch bei einer Grenzüberschreitung. Für erneutes Schreiben `--replace` angeben.
4. Bei einer Überschreitung zeigen `sections`, `time_s` und `bone` den betroffenen Bereich, die Zeit und das Gelenk mit dem größten Gewicht am Kontaktpunkt. `point_mm` ist relativ zum Hauptgriff. `main_grip` und `front_grip` betreffen die Griffe und deren Abschlüsse. `housing` umfasst das übrige Gehäuse.
5. Bei Fingerkontakten Handziel, Handrotation und Fingerkrümmung prüfen. Bei Kontakt mit dem Körper die gesamte Objektbahn und die Erreichbarkeit beider Handziele kontrollieren. Anschließend den Clip neu erzeugen und erneut prüfen. Eine [Nahaufnahme](film.md) hilft bei der Sichtkontrolle.

Der Prüfer verformt das Körpernetz mit den exportierten Hautgewichten. Für jedes konvexe Objektteil ermittelt er die größte Einwärtsdistanz eines Punkts einer Körperdreiecksfläche zur Begrenzung dieses Teils. Er berücksichtigt auch Punkte zwischen den Eckpunkten. Die gemeldete Tiefe ist das Maximum über alle Teile und untersuchten Zeiten. Überlappende Einzelteile werden getrennt ausgewertet. Zeitpunkte zwischen den geprüften Samples und Selbstkontakte der Figur sind nicht abgedeckt. Eine Tiefe von null kann auch bei einem sichtbaren Spalt auftreten. Für einen festen Griff zusätzlich die Abweichung vom Handziel und die sichtbare Auflage kontrollieren.
