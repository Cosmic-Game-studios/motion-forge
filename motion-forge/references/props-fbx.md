# Requisiten an eine Hand in Unreal binden

Eine Requisite ist ein einzelnes **Static Mesh**. Ihr lokaler Ursprung liegt im Mittelpunkt des Hauptgriffs. Die Animation bleibt auf dem Skelett der Figur. Für Aero kann der Export den griffabhängigen Versatz zum Handknochen aus der Bewegung und der Unreal-Referenzpose berechnen.

## Export mit Blender 5.2

PowerShell im Arbeitsordner öffnen und den Pfad zum entpackten Skill einsetzen.

```powershell
$skill = ".\motion-forge"
$blender = "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
$optionen = @("--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1", "--python")
& $blender @optionen "$skill\scripts\props_fbx.py" -- .\FBX-Props
if ($LASTEXITCODE -ne 0) { throw "Export der Requisiten fehlgeschlagen." }
```

Das Skript erzeugt die GLBs mit `props.py` in einem temporären Ordner und prüft nach dem FBX-Export alle Vertexpositionen, UV-Dreiecke, Materialplätze und den Ursprung. Mit `--glb .\Device.glb .\Carbine.glb` kannst du die entsprechenden Dateien aus `props.py` direkt übergeben. `--replace` ersetzt gleichnamige Ergebnisse nach erfolgreicher Prüfung.

| Datei | Verwendung | Griffpositionen im importierten Mesh in cm |
|---|---|---|
| `SM_Device.fbx` | Scanner | Hauptgriff bei (0, 0, 0) |
| `SM_Carbine.fbx` | Zweihändiges Requisitenmodell | Hauptgriff bei (0, 0, 0), vorderer Griff 26,4 cm entlang +Y |
| `props.json` | Prüfwerte, Maße und optionale Socket-Daten | `grips_ue_cm` enthält die lokalen Griffpunkte |

## Koordinaten im UE-Projekt

Die beiden FBX-Dateien verwenden dieselbe Ausrichtung wie [Aero](fbx.md). Importiere sie einzeln als Static Mesh mit einheitlichem Importmaßstab 1, ohne zusätzliche Rotation oder automatisches Zentrieren des Ursprungs. Im geprüften UE-5.9-Import liegt die Vorderseite des Meshes auf **+Y**, links auf **+X** und oben auf **+Z**. Die beiden horizontalen Achsen im gespeicherten FBX unterscheiden sich von denen im UE-Asset.

| Raum | Position eines glTF-Punkts (x, y, z) in Metern |
|---|---|
| Rohdaten der FBX-Datei | 100 × (z, x, y) in cm |
| Unreal Static Mesh und Referenzpose von Aero | 100 × (x, z, y) in cm |
| Unreal-Animationspose mit auf Identität gesetzter Root-Drehung | 100 × (z, −x, y) in cm |

Die Referenzpose von Aero enthält eine Root-Drehung um +90° um die Z-Achse. Ein lokaler Socket folgt der Bewegung des Handknochens und übernimmt die Root-Drehung der Figur automatisch. Lass eine zusätzliche 90°-Korrektur am Socket weg. Kontrolliere die Größe und Achsen am importierten Mesh mit den Angaben in `props.json`.

## Socket für einen konkreten Clip bestimmen

Für diese Option brauchst du die Aero-Bewegung als GLB mit gleichnamiger JSON-Datei und das Ergebnis von `ue_motion.py` mit der Referenzpose genau dieses Aero-Skeletts. Setze die Dateinamen auf deine eigenen Exporte.

```powershell
& $blender @optionen "$skill\scripts\props_fbx.py" -- .\FBX-Props --motion .\Bewegung.glb --reference .\Aero.result.json --replace
if ($LASTEXITCODE -ne 0) { throw "Socket-Prüfung fehlgeschlagen." }
$daten = Get-Content -Raw .\FBX-Props\props.json | ConvertFrom-Json
$daten.sockets.clips.AN_Scanner.hands.RightHand
```

1. Öffne den gewünschten Clip unter `sockets.clips`. Für jedes zusammenhängende Kontaktfenster gibt es einen Eintrag unter `hands.RightHand` oder `hands.LeftHand`. `frame_range` beginnt bei Frame 0 und schließt beide Grenzen ein. Der Export berücksichtigt nur volle Handbindung und das gegebenenfalls eingeschränkte Zeitfenster `prop.attached`.
2. Verwende bei `rigid = true` die lokale Position `translation_cm` und das Quaternion `quat_xyzw` in der Reihenfolge X, Y, Z, W. In Unreal kannst du diese Werte als relativen Transform am Handknochen oder als Socket-Transform setzen. Beim zweiten Weg verbindet sich die Requisite mit dem Socket ohne weiteren Versatz. Für das Rotator-Feld im Editor das Quaternion in eine Unreal-Rotation umwandeln.
3. Halte die Requisite an einem einzigen Elternknochen. Bei einem zweiten Griff folgt die andere Hand per Animation oder Hand-IK. Der Eintrag für die linke Hand beschreibt ebenfalls den Transform des gesamten Objekts bis zu dessen Hauptursprung. Bei einem Griffwechsel die Bindung passend zum aktiven Kontaktfenster wechseln.
4. `max_mm` und `max_deg` messen, wie weit die relativen Posen vom festen Versatz abweichen. Über 0,1 mm oder 0,05° setzt das Skript `rigid = false` und lässt den festen Versatz weg. Prüfe dann die Kontaktphase oder animiere die Requisite separat.

Die Objektbahn liegt im lokalen Raum von `Root`. Für den Vergleich mit einem Handknochen im Weltraum muss dieselbe Root-Drehung und Verschiebung auch auf das Objekt wirken. Das Skript erledigt dies automatisch. Zur Regression `AN_Ready` und `AN_Patrol` gemeinsam prüfen. Alle vier Griffintervalle müssen bei Aero `rigid = true` erreichen, obwohl sich die Figur beim zweiten Clip fortbewegt.

Diese automatische Socket-Berechnung gilt für die geprüfte Referenzpose von Aero. Passe bei einer eigenen Figur den Socket an deren Handgröße, Knochenachsen und tatsächliche Griffpose an. Die statischen Meshes kannst du unabhängig von der Figur verwenden.
