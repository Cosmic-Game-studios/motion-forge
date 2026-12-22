# Spielanimationen als FBX

Für eine schon in Unreal angelegte Figur ist die **ursprüngliche Skelett-FBX** die beste Vorlage. Der Export schreibt eine Animationsdatei pro Clip. Das vorhandene Modell und seine Materialien können im Projekt bleiben.

## Eigene Figur für Unreal Engine 5.9

Die Beispiele laufen in PowerShell mit Blender 5.2. Setze `$skill` auf den Ordner des installierten oder entpackten Skills und `$figur` auf die eigene geriggte Figur. Die Skripte bearbeiten nur Kopien im Hintergrund.

```powershell
$skill = ".\motion-forge"
$figur = ".\MeineFigur.fbx"
$blender = "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
$optionen = @("--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1", "--python")

python -B "$skill\scripts\forge.py" --out .\Bewegung.glb --fps 120 --clips walk run turn jump
if ($LASTEXITCODE -ne 0) { throw "Bewegung konnte nicht erzeugt werden." }
& $blender @optionen "$skill\scripts\to_blender.py" -- .\Bewegung.glb .\Figur.blend --target $figur --report .\Figur-Pruefung.json
if ($LASTEXITCODE -ne 0) { throw "Bitte Skelettzuordnung prüfen." }
& $blender @optionen "$skill\scripts\to_fbx.py" -- .\Figur.blend .\FBX-UE --profile unreal --verify-target $figur
if ($LASTEXITCODE -ne 0) { throw "Die FBX-Prüfung ist fehlgeschlagen." }
```

Bei abweichenden Gelenknamen oder besonderen Schuhmaßen helfen die Optionen in [Blender und Retargeting](blender.md). Eine bereits animierte `.blend` aus `to_blender.py` reicht für den letzten Schritt aus. Die eingebetteten Daten `MF_export` legen Zielrig, Actions, Bildrate und Kontaktzeiten fest. Bei mehreren entsprechenden Rigs wählt `--armature Name` das richtige Objekt.

**Import in Unreal**

1. Importiere zunächst `AN_Walk.fbx` in einen separaten Testordner und wähle das vorhandene Skeleton der Figur aus. Belasse die Referenzpose des bestehenden Skeletts. Dann folgen die weiteren Takes. [Epic beschreibt den Import von Animationsdateien ohne Mesh](https://dev.epicgames.com/documentation/unreal-engine/importing-animations-using-fbx-in-unreal-engine).
2. Prüfe Bildrate und Länge gegen `manifest.json`. Bei einem 120-Hz-Export soll die Einstellung für die Standardrate von 30 Bildern pro Sekunde ausgeschaltet bleiben. Falls nötig, trage die Rate des Manifests manuell ein. [FBX-Importoptionen von Epic](https://dev.epicgames.com/documentation/en-us/unreal-engine/fbx-import-options-reference-in-unreal-engine).
3. Vergleiche einen vollständigen Schrittzyklus in der Vorschau. Die Fußsohle soll in der Stützphase am selben Bodenpunkt stehen. Prüfe bei einer Drehung auch die Blickrichtung. Falls die Animation den Charakter verschieben soll, kontrolliere **Enable Root Motion** in der Animationssequenz und **Root Motion Mode** im Animation Blueprint. [Root Motion in Unreal](https://dev.epicgames.com/documentation/en-us/unreal-engine/root-motion-in-unreal-engine).

## Varianten

| Ausgangslage | Vorgehen |
|---|---|
| Eigene Figur liegt als GLB oder Blender-Datei vor | Im zweiten Schritt die passende Datei als `--target` angeben. Im letzten Schritt `--verify-target` weglassen. |
| Die Figur braucht noch ein neues Skeletal Mesh | Im letzten Schritt `--with-model` ergänzen. Zuerst `SK_Target.fbx` importieren, danach die Clips diesem Skeleton zuweisen. |
| Testfigur Aero ausprobieren | Direkt `& $blender @optionen "$skill\scripts\to_fbx.py" -- .\Bewegung.glb .\FBX-Aero` ausführen. Die Ausgabe enthält `SK_Aero.fbx` mit Skin und UV-Atlas. |
| Nur einzelne Takes exportieren | `--clips AN_Walk AN_Turn` im letzten Schritt ergänzen. Für jeden Satz einen eigenen Zielordner verwenden. `--replace` ersetzt gleichnamige Ergebnisse nach erfolgreicher Prüfung. Ältere Dateien mit anderen Namen bleiben bestehen. |
| Unity | `--profile unity` wählen. Für die gebackenen Gelenkbewegungen das Modell als **Generic** konfigurieren und bei den Clips **Copy From Other Avatar** mit dem Avatar des Modells wählen. [Unity beschreibt diesen Ablauf](https://docs.unity3d.com/6000.0/Documentation/Manual/GenericAnimations.html). |

## Gesichtsbüste mit 52 Morph Targets

Für die eigenständige Büste erzeugt Node.js zuerst die neutrale GLB. Verwende dieselben PowerShell-Variablen wie oben. Für diesen Schritt sind keine npm-Pakete nötig.

```powershell
node "$skill\scripts\face_glb.cjs" --neutral .\FaceRig.glb
if ($LASTEXITCODE -ne 0) { throw "Gesichtsbüste konnte nicht erzeugt werden." }
& $blender @optionen "$skill\scripts\face_fbx.py" -- .\FaceRig.glb .\FBX-Gesicht
if ($LASTEXITCODE -ne 0) { throw "Gesichtsprüfung fehlgeschlagen." }
```

Der Ordner enthält `SK_FaceRig.fbx` mit den Knochen `Root` und `Head`, linearen Vertexfarben und 52 Morph Targets. Der Export vergleicht alle Morph-Verschiebungen und Hautgewichte mit der GLB. `manifest.json` enthält die größten Abweichungen. Die Kurven für die Gesichtsanimationen werden separat in Unreal erstellt. Die kompakte animierte GLB dient der Vorschau. Für den FBX-Export wird die neutrale Fassung mit vollständigen Positionsdaten benötigt.

Beim manuellen Import **Import Morph Targets** aktivieren und für **Vertex Color Import Option** den Wert **Replace** wählen. Das doppelseitige Material `Face_Vertex` nutzt den RGB-Ausgang von **Vertex Color** als **Base Color**, eine Rauheit von 0,72 und einen Metallanteil von 0,03.

## Materialien der Demomodelle

Die optionale Einstellung `"demo_palette": true` im Auftrag für `ue_motion.py` erstellt die Materialien für frisch importierte Demomodelle im Unterordner `Materials`. Unterstützt werden `SK_Aero`, `SK_FaceRig`, `SM_Device` und `SM_Carbine`. Die Namen der Materialplätze bestimmen die Zuordnung. Vorhandene Materialdateien und umbenannte Plätze werden geschützt. Bei eigenen Figuren die Option weglassen.

## Achsen, Maßstab und Root Motion

Für Aero und neu ausgerichtete Figuren schreibt das Unreal-Profil Zentimeter mit +X vorwärts und +Z oben. Das Unity-Profil verwendet Meter mit +Z vorwärts und +Y oben. Bei einer FBX-Vorlage übernimmt der Export deren Achsdeklaration, Maßeinheit und den Namen des Armature-Objekts, sofern verfügbar. Die Weltposition aus der Modellierszene entfällt. `--force-profile` richtet die Figur am Profil aus und eignet sich für einen neuen Skeleton-Import.

Unreal kann die echte Skelettwurzel als FBX-Knotentyp `Root` speichern. Blender 5.2 behandelt sie beim normalen Import oft als Armature-Objekt. Wenn Modell und zugehöriges Skelettattribut beide diesen Typ tragen, liest Motion Forge den Knoten im Arbeitsspeicher als Knochen ein. Die Quelldatei bleibt unverändert. Kontrolliere bei einer aus Unreal exportierten Vorlage die Einträge `root`, `motion_bone` und `joints` im Manifest gegen den Skeleton Tree im Editor.

Die Datei `manifest.json` nennt die Hierarchie, den obersten Knochen `root` sowie den bewegten Knochen `motion_bone`. Ohne separates Root-Gelenk steckt die Fortbewegung häufig im Becken. Dann eignet sich `--in-place` beim Erzeugen der GLB für einen Controller, der den Weg vorgibt. Die Drehung bleibt im Clip erhalten. Die ausgelagerte Bahn `trajectory_glTF_m` enthält pro Sample ein Tripel in Metern im ursprünglichen Koordinatensystem mit +Y oben und +Z vorwärts. Verwende pro Zeitschritt die Differenz aufeinanderfolgender Positionen und berücksichtige beim Schleifenwechsel den Endpunkt.

## Aussagekraft der Prüfung

- Blender liest die FBX-Dateien in einer frischen Szene wieder ein. Der Export prüft Hierarchie, Bindepositionen, Bildrate, Länge und die Position und Drehung jedes Gelenks über alle Samples. Bei eigenen Figuren prüft er zusätzlich die Ruheachsen aller Knochen, einschließlich unbewegter Hilfsknochen. Der größte Winkelfehler steht unter `bind_rotation_deg`. Bei einer Modell-FBX vergleicht er außerdem die verformten Vertices an bis zu fünf Zeitpunkten je Clip. Die Grenzwerte betragen 0,1 mm für Gelenke, 0,05° für Drehungen und 0,2 mm für diese Skin-Tests.
- `--verify-target` lädt zusätzlich die angegebene Original-FBX und spielt die exportierten Takes auf diesem Rig ab. Die Werte `original_joint_mm` und `original_rotation_deg` messen die Abweichung zur übertragenen Blender-Animation. Die Qualität der Bewegung und den Bodenkontakt beurteilst du getrennt mit der Vorschau und dem Retarget-Bericht.
- Bei deckungsgleichen Endpunkten verbindet Blender beim FBX-Import manchmal Knochen und blockiert damit Positionsspuren. Die Prüfung gibt solche Gelenke in der Prüfszene wieder frei, sofern sie bereits in der Quelle frei waren und eine Positionsspur hatten. Das Manifest nennt sie unter `blender_auto_connections_released`.
- Für eigene Figuren bleibt die gesamte Knochenhierarchie erhalten, einschließlich IK-Helfern und Fingern. `--deform-only` beschränkt sie auf deformierende Knochen und deren Vorfahren. Verwende diese Option nur, wenn das Skeleton im Spiel dieselbe Auswahl hat. Ein gemeinsamer Wurzelknochen und eine positive, gleichmäßige Objektskalierung sind erforderlich.
- `--with-model` übernimmt sichtbare, an das Rig gebundene Meshes mit linearen Gewichten. Zusätzliche aktive Mesh-Modifikatoren vorher auf einer Arbeitskopie anwenden. Eigene UVs bleiben erhalten. Materialien und Texturen im Spielprojekt prüfen. Gesichtsanimationen, Physik-Assets, Kollisionen und LODs gehören nicht zu diesem Export.
