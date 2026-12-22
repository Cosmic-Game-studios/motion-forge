# Animationen in Unreal Engine 5.9

Nutze [pipeline.py](../scripts/pipeline.py) für den vollständigen Durchlauf. Die getestete Windows-Umgebung verwendet Blender 5.2, UnrealEditor-Cmd.exe und die Projektplugins **Python Script Plugin** und **Editor Scripting Utilities**. Vermeide parallele Schreibzugriffe auf dasselbe Projekt. Wähle pro Versuch einen leeren Ausgabeordner und für den Import einen neuen Paketpfad. `--blender` und `--editor` akzeptieren bei Bedarf den vollständigen Programmpfad.

## Das eigene Unreal-Modell animieren

Setze `$s` und `$e` wie in [SKILL.md](../SKILL.md). Übernimm den Projektpfad und den Paketpfad des **Skeletal Mesh** aus dem Zielprojekt. Entferne beim kopierten Objektverweis den Klassennamen, Anführungszeichen und das doppelte Namenssuffix hinter dem Punkt.

```powershell
$project = (Resolve-Path .\Spiel\Spiel.uproject).Path
$mesh = '/Game/Characters/Hero/SK_Hero'
$rig = @('--project', $project, '--ue-mesh', $mesh)
python -B "$s\pipeline.py" @rig --out .\work\Rig01 --inspect
```

Prüfe Referenzpose, Hierarchie und Morph-Namen in `01-extract.result.json` sowie die Knochenzuordnung in `Inventory.json`. Korrigiere bei Lücken eine Kopie des Inventars und übergib sie mit `--mapping`. Bei abweichenden Schuhen übergib das [kalibrierte Sohlenprofil](blender.md) mit `--feet`. Ohne `--destination` legt die Pipeline keine Animationsassets in Content an.

```powershell
python -B "$s\pipeline.py" @rig --out .\work\Probe01 --clips walk idle --fps 120 --fbx --subframes 4
```

Kontrolliere `Motion.blend`, `Bake.json` und den [FBX-Rücktest](fbx.md) der Probe. Importiere nur ins beauftragte Projekt. Der nächste Aufruf erzeugt die Clips erneut und bindet sie an das vorhandene Skeleton. Übernimm dieselben Kalibrierungsoptionen.

```powershell
python -B "$s\pipeline.py" @rig --out .\work\Take01 --clips walk idle --fps 120 --subframes 4 --destination /Game/MotionForge/Take01 --root-motion
```

Für eine externe Figur ersetze in `$rig` das Argumentpaar `--ue-mesh` und `$mesh` durch `'--target', '.\Figur.fbx', '--with-model'`. Damit importiert der Lauf ein neues Modell samt Skelett. Ohne beide Zieloptionen erzeugt er die Beispielfigur Aero.

## Laufzeit und Kontakte

- Mit **`--root-motion`** aktiviert der Import Root Motion für FBX-Clips mit `in_place = false`. Prüfe, ob Anim Blueprint und Spielsteuerung den Weg genau einmal anwenden. Bei einer um 90° gedrehten Aero-Figur vergleiche die ausgewertete Root-Drehung mit der Referenzpose. In der Einzelclip-Wiedergabe kann `Root Motion Root Lock = Ref Pose` die +Y-Ausrichtung der Bindepose herstellen, während die direkten FBX-Animationsdaten nach +X zeigen.
- Für **`--in-place`** entfällt `--root-motion`. Multipliziere `speed` aus `Motion.json` mit 100 für cm/s. Nutze beim Beschleunigen und Bremsen die zeitabhängige `trajectory`.
- **Requisiten** kommen mit `--poses "$e\holds.json"` als Static Mesh ins Projekt. Für Aero liefert `Props/props.json` nach dem Import die [Handversätze](props-fbx.md). Hänge das Objekt an genau einen Elternknochen und nur im angegebenen Kontaktfenster an. Bei eigenen Figuren vermesse den Versatz am Zielrig neu. Die Pipeline erstellt keine automatische Spiel- oder Greiflogik.
- **Mimik** entsteht mit `--face "$e\acting.json"`. Ergänze für ein getrenntes Kopfmesh `--face-mesh /Game/Characters/Hero/SK_Face`, bei Bedarf `--head-bone Head` und `--curve-map .\Namen.json`. Ohne separates Mesh gehen die Kurven an das Körperskelett. Prüfe die [Morph-Zuordnung](face.md) auch am sichtbaren Mesh.

## Einzelne Posen oder Korrekturen direkt in UE

Für kleine lokale Rotationsänderungen genügt [ue_motion.py](../scripts/ue_motion.py). Speichere den folgenden Auftrag als UTF-8 in `work\Pose01.json` und ersetze die Pfade sowie den Knochennamen durch geprüfte Werte.

```json
{
  "mesh": "/Game/Characters/Hero/SK_Hero",
  "destination": "/Game/MotionForge/Korrektur01",
  "native": [{
    "name": "AN_Blick",
    "base": "/Game/MotionForge/Take01/AN_Idle",
    "bones": {"Head": [[0, 0, 0, 0], [0.35, 2, 14, -3], [0.8, 0, 0, 0]]}
  }]
}
```

`base` dupliziert eine Sequenz desselben Skeletts. Ersetze den Eintrag durch `"duration": 1.0, "fps": 60`, um bei der Referenzpose zu starten. Jeder Schlüssel enthält `[Sekunden, Pitch, Yaw, Roll]` mit lokalen Winkeln in Grad. Halte die Zeiten innerhalb des Clips. Mit `"actor_axes": true` unter `native` gelten die Achsen relativ zum Referenz-Root.

Setze `$editor` auf den vollständigen Pfad zu `UnrealEditor-Cmd.exe`. Relative Dateipfade im Auftrag beziehen sich auf dessen Verzeichnis.

```powershell
$env:MF_JOB = (Resolve-Path .\work\Pose01.json).Path
& $editor $project -run=pythonscript "-script=$s\ue_motion.py" -unattended -nullrhi -NoSound -nosplash -nop4 -NoTurnkey -NoLiveCoding -NoAssetRegistryCache -stdout
if ($LASTEXITCODE -ne 0) { throw 'Editorprotokoll prüfen' }
```

Prüfe `Pose01.result.json` und öffne die erzeugte Kopie im Animation Editor.

## Abnahme

Lies `06-import.result.json` und `08-reload.result.json` nach dem erneuten Editorstart. Kontrolliere Assetpfade, Skeleton, Bildrate, Anzahl der Schlüssel, Dauer und Root-Weg. Für unverändertes Aero enthält `comparison` Positionsfehler in Millimetern. Bei getrennter Mimik steht `face_comparison` in `07-face-reload.result.json`. Eigene Rigs benötigen zusätzlich eine Sichtprüfung von Füßen, Griffen und Übergängen am Zielmodell. Teste in Play mit der vorgesehenen Spielsteuerung.

Bei Abbruch prüfe das jeweilige `*-editor.log` sowie bereits angelegte Assets. Ein fehlgeschlagener Lauf kann Teilergebnisse hinterlassen. Verwende für den nächsten Durchlauf freie Namen. Bei abweichenden Knochen oder Eltern korrigiere das Retargeting vor dem nächsten Import.
