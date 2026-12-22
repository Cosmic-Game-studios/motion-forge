---
name: motion-forge
description: Erstellt und prüft prozedurale 3D-Charakteranimationen für Spiele ohne Aufnahmen. Verwende diesen Skill bei natürlich wirkenden Bewegungen, Mocap-artigen Posen, Laufzyklen, Fußkontakt, Fingerspiel, Blick und Mimik, Griffen an Geräten oder fiktiven Spielrequisiten, beim Retargeting auf eigene humanoide Modelle sowie beim Export von GLB, Blender-Aktionen, FBX oder UE-5.9-Animationssequenzen. Use for procedural humanoid animation, foot locking, finger articulation, facial curves, grip IK and Unreal retargeting.
---

# Motion Forge

Übernimm den kompletten Durchlauf von der Bewegungsidee bis zur überprüfbaren Datei. Arbeite lokal im Projekt des Nutzers. Verwende ausschließlich die Skripte und Vorlagen aus dem Verzeichnis dieses Skills. Schreibe Entwürfe, temporäre Daten und Ergebnisse außerhalb der Skill-Installation in dafür vorgesehene Arbeits- und Ausgabeordner.

## Version 1.1

Für ein komplettes Repertoire mit 37 Körperclips verwende `--library`. Wähle für eine gezielte Änderung ein kleines Rezept. Lies je nach Aufgabe [Wege und Stufen](references/paths.md), [Übergänge](references/sequence.md) oder [Objekte und Kontaktwechsel](references/interaction.md). Ein vollständiges Beispiel steht in [Anleitung auf Englisch](GUIDE.md). Verwende `--layers` mit `summit.json` oder `interaction_stairs.json`, um dieselbe Schrittabfolge mit anderem Oberkörper zu inszenieren. Die Option `--only AN_Summit` gibt nur die gewünschte Fassung aus. Für eine Gangart wählt etwa `--clips run --speed-mps 3.5` eine passende Schrittweite und Frequenz.

Ergänze bei vorhandener NumPy-Installation `--verify` für die Kontaktprüfungen. Mit Gesicht braucht diese Prüfung zusätzlich Node.js. Bei Bewegung mit Requisiten die JSON-Datei mit den starren Objektspuren mitgeben. In UE die Rohwerte und die separat ausgewerteten komprimierten Kurven im Rücklesebericht vergleichen. Bei Gesichtsverschlüssen wurden nach der UE-Standardkompression Abweichungen bis 0,1453 auf der Skala 0 bis 1 beobachtet. Daher diese Clips bis zur Sicht- und Kurvenkontrolle im Zielspiel als Vorschau kennzeichnen.

## Direkt starten

Setze in PowerShell `$mf` auf das absolute Verzeichnis dieser SKILL.md. Verwende immer einen frischen Ausgabeordner. Die Kernskripte benötigen Python 3.10 oder neuer und die Standardbibliothek. Die HTML-Ansichten laufen offline.

```powershell
$mf = (Resolve-Path .\motion-forge).Path
$s = Join-Path $mf 'scripts'
$e = Join-Path $mf 'assets\examples'
python -B "$s\pipeline.py" --out .\work\Versuch01 --clips walk run burst skater --fps 120 --cycles 4
python -B "$s\pipeline.py" --out .\work\Versuch02 --demo --fps 120 --cycles 4 --face "$e\acting.json"
```

Der erste Befehl erzeugt `Motion.glb`, `Motion.json` und `Motion.html`. Der zweite baut die gesamte Bibliothek und legt separat `Face.json` und `Face.html` an. Die GLB enthält das Skelett, die Haut und die Körperanimationen. Die JSON-Datei gehört immer dazu. Sie trägt auch Kontaktmarken, Objektbahnen, Ereignisse und Prüfergebnisse.

## Auftrag übersetzen

1. Bestimme Richtung, Tempo, Gewichtsverlagerung, Blick, wichtige Kontaktpunkte, Start- und Endhaltung sowie die gewünschte Spielsteuerung. Nutze eine vorhandene Figur, wenn sie freigegeben ist. Fehlt das Modell oder wurde es übersprungen, wähle die mitgelieferte Figur Aero und kennzeichne diese Entscheidung.
2. Wähle eine passende Basis. `walk run sprint sneak` sind periodische Gangarten. `idle stopgo turn jump burst skater` liefern Stand, Angehen und Bremsen, eine 90°-Drehung, Sprung, Lauf aus dem Stand oder einbeinige Landung. `aerial trick floorwork` liefern gestreckten Rückwärtssalto, ganzen Drehsprung und Wechsel zwischen Liegestütz und Seitstütz. `fingers opposition` zeigen fein gegliederte Handbewegungen. `--preset natural|relaxed|athletic|heavy` und `--cycles 1..8` beeinflussen insbesondere die Gangarten.
3. Erstelle für neue Bewegungen ein kurzes eigenes JSON-Rezept und übergib es mit `--poses`. Mehrere Dateien sind erlaubt. Beginne mit [Posen und Griffen](references/poses.md). Nutze `holds.json`, `retrieve.json` und `signals.json` als editierbare Beispiele. Ergänze für wiederkehrende komplexe Mechanik bei Bedarf ein separates Python-Modul im Arbeitsprojekt. Nutze die Funktionen aus `kinematics.py`, `locomotion.py` und `hands.py` als Bausteine.
4. Bearbeite Gesicht und Kopf mit [Mimik und Blick](references/face.md). Die behelmte Figur zeigt keine Gesichtsmorphs. Für die eigene Büste mit 52 Kanälen nutze den [GLB-Exporter](references/face-glb.md). Verwende getimte Mundformen nur mit einem passenden Zeitplan.
5. Arbeite bei bestehenden Figuren vom Zielrig aus. Ermittle das tatsächliche Skelett und die Schuhgeometrie vor der Feinabstimmung. Prüfe mit `--inspect` und nutze eine Kopie des Inventars für abweichende Namen. Lies [Blender](references/blender.md), [FBX](references/fbx.md) und bei einem Unreal-Projekt [Unreal 5.9](references/unreal.md).
6. Erzeuge eine Vorschau und prüfe sie auch visuell. Spiele Echtzeit und Zeitlupe ab. Kontrolliere den Schritt seitlich und schräg von vorn, Hände von der Innen- und Außenseite. Für Filme nutze [Film](references/film.md), für echten Objektkontakt [Requisiten](references/props.md) und für Finger und Ellenbogen [Handprüfung](references/hands-check.md).
7. Gib die tatsächlichen Dateien, die relevanten Prüfwerte und die verbleibenden Grenzen an. Unterscheide Messungen am Referenzrig, an der verformten Geometrie, auf einem anderen Skelett und im Editor. Kleine Koordinatenfehler allein belegen keine schauspielerische Qualität.

## Eigene Figur

```powershell
python -B "$s\pipeline.py" --out .\work\Inventar --target .\Figur.fbx --inspect
python -B "$s\pipeline.py" --out .\work\Take01 --target .\Figur.fbx --clips walk run --poses "$e\retrieve.json" --fbx --subframes 4
```

Der zweite Lauf erzeugt eine Arbeitskopie mit Blender-Aktionen und einzelne FBX-Takes. `Motion.html` zeigt das Referenzrig. Öffne `Motion.blend` für die tatsächliche Zielfigur und untersuche `Bake.json`. Fehlen Finger-, Zehen- oder Gesichtskanäle, benenne den konkreten Verlust. Bei besonderen Proportionen müssen Fußprofil, Handgelenk und Griffweite zur Zielgeometrie passen. Die Datei `aero-feet.json` gilt ausschließlich für Aero.

## Spielintegration

Bei einem bestehenden Unreal-Mesh nutze `--project Spiel.uproject --ue-mesh /Game/.../SK_Name`. Ohne `--destination` bleibt der Durchlauf bei Extraktion, Retargeting und Dateiexport. Importiere nur auf Nutzerwunsch in einen neuen Paketpfad. `--root-motion` schaltet Root Motion für die neu importierten Bewegungsclips ein. `--in-place` schreibt die Verschiebung in die JSON-Datei. Nutze für stationäre Zyklen `--poses "$e\in_place.json" --in-place`. Übernimm die Geschwindigkeit aus `speed` in m/s und multipliziere für UE mit 100. Ein Bremsmanöver braucht die zeitabhängige Bahn aus `trajectory`.

`--fbx` beziehungsweise `--blend` aktiviert Blender, getestet mit 5.2.3. Den Pfad kann `--blender` vorgeben. Die Unreal-Brücke nutzt `UnrealEditor-Cmd.exe`, optional mit `--editor`. Aktiviere Python Script Plugin und Editor Scripting Utilities im entsprechenden Projekt. Starte keine konkurrierende schreibende Editorsitzung. [Socket-Offsets](references/props-fbx.md) gelten für die dort vermessene Bindepose.

## Prüfen und verfeinern

- Beginne möglichst bei 120 Hz. Prüfe Handkontakte, Ballen, Ferse, Zehenspitze, Kniestreckung, Armfreiheit, abrupte Richtungswechsel, den Übergang in die erste Pose und den echten Root-Weg. Lies [Prüfung und Fehlerbilder](references/checks.md).
- Bei unerreichbaren Griffen verschiebe den Körper oder das Ziel, ändere die Polrichtung und löse neu. Vermeide nachträgliche Rotation eines bereits fixierten Hand- oder Fußknochens.
- Vergleiche bei Bedarf mit `python -B "$s\compare.py" Motion.glb Einfach.glb --hz 5`. Der Kontrollclip interpoliert ausgewählte Schlüsselbilder derselben Bewegung. Beschreibe das Verfahren. Ein solcher Vergleich ist kein Vergleich mit einem echten Darsteller.
- Starte `python -B "$s\selftest.py"` für eine schnelle Endkontrolle. Mit `--matrix` prüft das Skript die Bibliothek in allen unterstützten Abtastraten. Starte nach Änderungen an Blender oder Unreal zusätzlich den jeweiligen realen Export- und Rücklesetest.
