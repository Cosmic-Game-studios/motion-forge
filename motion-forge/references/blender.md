# Blender und eigene Spielfiguren

Für ein bereits eingerichtetes Unreal-Skelett ist das zugehörige, unveränderte Skeletal-Mesh-FBX die beste Vorlage. Der Modellimport liefert Gelenknamen, Hierarchie, Ruhepose, Knochenachsen und Abmessungen. Die Bewegungen stammen aus einer von Motion Forge erzeugten GLB-Datei. Der folgende Ablauf verwendet Blender 5.2 im Hintergrund und erzeugt eine eigene Arbeitskopie.

## Einmal vollständig durchspielen

Die PowerShell-Beispiele starten im Skill-Ordner. Passe den Blender-Pfad und den Modellnamen an. Für präzise Kontakte erzeugt das Beispiel 120 Abtastungen je Sekunde.

```powershell
$blender = 'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe'
$options = @('--background', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1')
python -B scripts/forge.py --out Ergebnis/Bewegung.glb --fps 120 --clips walk run turn jump
& $blender @options --python scripts/to_blender.py -- Ergebnis/Bewegung.glb Ergebnis/Figur.blend --target Modell.fbx --active AN_Walk --report Ergebnis/Pruefung.json --check-mesh --subframes 4
& $blender @options --python scripts/to_fbx.py -- Ergebnis/Figur.blend Ergebnis/FBX --verify-target Modell.fbx
```

Prüfe nach jedem Aufruf den Exitcode. Bei Erfolg enthält die Blender-Datei die Zielfigur und alle gebackenen Actions. Der FBX-Schritt überprüft die Bewegungen nochmals auf dem angegebenen Originalmodell. `--verify-target` gehört zum FBX-Schritt und setzt ein FBX als ursprüngliche Zielvorlage voraus. Bei einer Vorlage im Format `.blend` oder `.glb` entfällt dieser Schalter. Mit `--with-model` exportiert der FBX-Schritt zusätzlich das an das Skelett gebundene Zielmodell.

Ohne `--target` übernimmt Blender die Quellfigur. Für eine separate GLB-Ausgabe der eigenen Figur ergänzt man `--export-glb`. Dieser Weg prüft das exportierte Skelett durch erneuten Import. Er braucht ein sichtbares Mesh mit Armature-Bindung. Eine reine Armature genügt für die Blender-Ausgabe.

```powershell
& $blender @options --python scripts/to_blender.py -- Ergebnis/Bewegung.glb Ergebnis/Quelle.blend
& $blender @options --python scripts/to_blender.py -- Ergebnis/Bewegung.glb Ergebnis/AndereFigur.blend --target Modell.glb --export-glb Ergebnis/AndereFigur.glb --report Ergebnis/AndereFigur-Pruefung.json
```

Wähle neue Ausgabepfade oder gib vorhandene Ergebnisse mit `--replace` zum Ersetzen frei. Eingabedateien dürfen nie als Ausgabe dienen. Die Blender-Datei wird vor dem optionalen GLB-Export gespeichert. Sie bleibt erhalten, falls der GLB-Export scheitert.

## Arbeiten in Blender

Die Szene öffnet den ersten Clip oder die über `--active` gewählte Action. Im Action-Editor unterhalb der 3D-Ansicht lässt sich die Action wechseln. Passe dabei den Wiedergabebereich an. Er beginnt bei 0 und endet beim letzten Schlüsselbild. Bei wiederholten Zyklen bleibt das doppelte Schlussbild für den Export erhalten und wird bei der Vorschau übersprungen.

Jede Action ist in der NLA auf einer stummgeschalteten Spur verknüpft. Zum Mischen zuerst die aktive Action lösen und anschließend gezielt NLA-Spuren aktivieren. Vorhandene Spuren des Zielrigs bleiben stumm. Die Kamera folgt der Horizontalbewegung, wenn keine Szenenkamera vorhanden ist. Mit `--no-camera` entfällt sie. Die Knochen lassen sich über die Overlays der 3D-Ansicht einblenden.

## Das passende Skelett

Eine neue Figur lässt sich vor der ersten Bewegung prüfen. Dafür braucht man nur das Modell und die oben definierten PowerShell-Variablen. Das Werkzeug speichert bei diesem Schritt ausschließlich das Inventar.

```powershell
& $blender @options --python scripts/to_blender.py -- Modell.fbx Ergebnis/Inventar.json --inspect
$rig = Get-Content -Raw -Encoding utf8 Ergebnis/Inventar.json | ConvertFrom-Json
$rig.issues
$rig.mapping
```

Bei `--inspect` bedeutet Exitcode 0, dass das Inventar erstellt wurde. Für die automatisierte Weiterverarbeitung prüfe zusätzlich `fk_checks_passed`. Bei `false` nennt `issues` fehlende oder doppelt zugeordnete Gelenke sowie Probleme mit der Hierarchie. Die FK-Prüfung beginnt nach vollständiger Zuordnung der Pflichtgelenke. Unter `bones` stehen die importierten Namen, Eltern, aktive Constraints und Ruhepositionen im Blender-Weltraum in Metern mit Z nach oben.

Für eine eigene Zuordnung kopiere das Inventar nach `Ergebnis/Angepasst.json` und ändere im Abschnitt `mapping` die passenden Namen. Damit lässt sich das Modell erneut prüfen. Beim anschließenden Übertragen der Bewegung kann dieselbe Datei als `--mapping` dienen.

```powershell
& $blender @options --python scripts/to_blender.py -- Modell.fbx Ergebnis/Pruefung-Rig.json --inspect --mapping Ergebnis/Angepasst.json
& $blender @options --python scripts/to_blender.py -- Ergebnis/Bewegung.glb Ergebnis/EigeneFigur.blend --target Modell.fbx --mapping Ergebnis/Angepasst.json --report Ergebnis/EigeneFigur.json
```

- Verwende ein lokales, vorwärtskinematisches Skelett mit einheitlicher positiver Objektgröße. T- und A-Posen, anders gerollte Knochen und statische Zwischenknochen sind möglich. Aktive Constraints, Kontrollrigs und Armature-Treiber müssen für diesen Weg vorab auf ein separates FK-Skelett reduziert werden.
- Pflicht sind Becken, mindestens ein Rumpfknochen, Kopf und beidseitig Oberarm, Unterarm, Hand, Oberschenkel, Unterschenkel und Fuß. Schultern, Hals, Zehen, Finger und separater Root sind optional. Fehlt der Root, übernimmt das Becken auch dessen Bewegung. In einem Spiel mit Root-Motion-Auswertung empfiehlt sich ein echter Boden-Root.
- Die Erkennung deckt unter anderem das übliche UE-Schema mit `root`, `pelvis`, `spine_01` bis `spine_05`, `clavicle_l`, `thigh_l`, `calf_l`, `foot_l`, `ball_l` sowie Namen wie `mixamorig:LeftUpLeg` ab. Mehrere Armatures erfordern `--armature Objektname`.
- Unreal kann den Wurzelknochen im FBX als Knotentyp `Root` ausgeben. Die gemeinsame FBX-Laderoutine behandelt ihn für den Blender-Import im Speicher als Knochen. Prüfe im Bericht, ob `mapping.Root` mit dem Root des ursprünglichen Skeletts übereinstimmt.
- Für eine fünfteilige Wirbelsäule verteilen sich die drei Hauptrotationen auf 01, 03 und 05. 02 und 04 sowie ein passender zweiter Halsknochen erhalten Zwischenrotationen. Freie Hilfsknochen wie `ik_foot_l`, `ik_hand_r` und `ik_hand_gun` in separaten Root-Zweigen folgen den Gelenken. `--no-helpers` lässt diese Zusatzkanäle weg. Unbelegte Twist- und Korrekturknochen erben die Bewegung ihrer Eltern.
- Alle 30 Fingersegmente sind optional. Beispiele sind `index_01_l`, `pinky_03_r` und `mixamorig:LeftHandIndex1`. Aus mindestens zwei erkannten Grundgelenken der vier langen Finger leitet das Werkzeug die Ebene der Handfläche ab. Die Längsachsen der einzelnen Fingerglieder bestimmen die Übertragung von Beugung und Spreizung. Die letzte Phalanx verwendet die Richtung des vorherigen Segments, da viele Importe künstliche Endpunkte setzen. Bei einer unvollständigen Hand dient der Unterarm als Orientierung.

Einzelne Namen lassen sich mit `--mapping Namen.json` überschreiben. Rechts steht der exakte Name im importierten Zielrig. Für optionale Knochen unterdrückt `null` die automatische Zuordnung. Die Tabelle `mapping` im Prüfbericht zeigt alle tatsächlich verwendeten Namen.

```json
{
  "Hips": "Becken",
  "Spine": "Ruecken",
  "LeftUpperArm": "Oberarm.L",
  "LeftIndex1": "Zeigefinger_Grundgelenk.L",
  "RightToes": null
}
```

## Bodenkontakt und Größenanpassung

Das Verhältnis der gemittelten Beinlängen skaliert Root-Weg, Becken und Kontaktziele. `world_scale` im Bericht beschreibt dieses Verhältnis in Metern. `translation_scale_local` berücksichtigt zusätzlich die Armature-Einheiten. Bei verbundenem Root oder Becken löst das Werkzeug in der Kopie die Edit-Bone-Verbindung für die Positionskanäle. Die Elternbeziehung bleibt erhalten.

Die gleichnamige JSON-Datei der Quelle liefert inklusive Zeitintervalle für Ferse, Ballen und Zehenspitze. `--metadata Pfad.json` wählt eine andere passende Datei. Ohne Intervalle dient die rekonstruierte Höhe der Quellmarker als Näherung. Die Zielsohle wird aus Knochen und fußgewichteten Ruhepunkten geschätzt. Eine Zweigelenk-IK platziert die Knöchel und erhält die Segmentlängen. Ohne Zehengelenk rollt der starre Fuß über die Spitze ab.

Mit Zielrig verteilt der Solver den Ausgleich zwischen den stützenden Beinen, dem Becken, der Wirbelsäule und den Schlüsselbeinen. Die zusätzliche Verschiebung des Beckens bleibt auf `0,15 m × world_scale` begrenzt, die zusätzliche Rumpfdrehung auf 26° und das Mitführen jedes Schlüsselbeins auf 12°. Das sind Grenzen des Verfahrens. Die Bewegung des Root bleibt erhalten. Bei einem Konflikt haben Beine und aufliegende Knie Vorrang vor den Handzielen.

Für Stufen verwendet der Solver die Plattformen in `terrain` der Begleitdatei. Höhen, Breiten, Tiefen und Mittelpunkte folgen demselben Maßstab wie die Figur. Die freie Fußbahn prüft auch den Übergang über die Vorderkante einer Stufe und verteilt die erforderliche Anhebung auf benachbarte Bilder. Bei In-Place wird dafür die gespeicherte Bahn vorübergehend ergänzt. Die Zielszene muss dieselben Auflageflächen enthalten. Ein neues Level oder beliebige Kollisionsgeometrie werden in Blender dabei nicht importiert.

Bei dicken Sohlen, stark aufgebogenen Spitzen oder abweichender Schuhform hilft `--feet Schuhe.json`. Alle Maße sind positive Meter in der aufrechten Ruhepose. `height` ist der Abstand Knöchel–Boden, `heel` der Abstand vom Knöchel nach hinten zum Fersenauftritt. `ball` und `tip` messen vom Knöchel nach vorne bis zu den beiden Abrollpunkten. Einzelne Werte oder eine Seite dürfen fehlen. `--no-foot-lock` schaltet die Sohlenkorrektur und den gemeinsamen Ausgleich über Becken und Rumpf zu Vergleichszwecken ab.

```json
{
  "left":  {"height": 0.086, "heel": 0.072, "ball": 0.147, "tip": 0.195},
  "right": {"height": 0.086, "heel": 0.072, "ball": 0.147, "tip": 0.195}
}
```

## Feste Griffe und Handziele

Die optionale Clip-Eigenschaft `wrist_targets` der Begleit-JSON enthält `left` und/oder `right`. Jede verwendete Seite braucht je Schlüsselbild einschließlich Schlussbild eine Zeile `[x, y, z, Gewicht]`. Die Achsen zeigen aus Sicht der Figur nach links, oben und vorne. Die Position bezeichnet das Handgelenk in Metern. Für einen Griff muss der Abstand vom Handgelenk zur Griffoberfläche bereits in der Zielposition berücksichtigt sein.

Standardmäßig bedeutet `wrist_space` mit Wert `root` eine lokale Vorgabe vor der Root-Drehung. Bei `world` gelten die kanonischen Szenenkoordinaten der Quelle. Bei In-Place-Clips wird für Weltziele die ausgelagerte Bahn abgezogen, sofern sie in der JSON steht. Ohne eigenen Root wird der Ursprung aus der neutralen Beckenmitte und der skalierten Hüfthöhe abgeleitet.

Gewicht 0 ignoriert das Ziel, 1 fordert vollen Kontakt an. Zwischenwerte mischen die übertragene FK-Position und den vorgegebenen Punkt. Wechselt eine bereits anliegende Hand unmittelbar zwischen 0 und 1, gleicht die IK die Armlängen auf der freien Seite des Übergangs über bis zu 0,37 s an. Maßgeblich ist dann die animierte Handbahn der Quelle. Die Ellenbogenebene folgt der Quellbewegung. Der Solver prüft bei flach aufliegenden Händen die tatsächliche Abstützhöhe unter Berücksichtigung der Gewichte am Handgelenk. Beim Knien dient die Quellgeometrie am Knie als Höhenvorlage.

Bei einer Requisite gelten `prop.contacts` für jedes Griffintervall. Ältere Clips verwenden `prop.grips` und gegebenenfalls `prop.attached`. Beide Hände teilen sich eine starre Objektbahn und einen Maßstab. Der Solver passt den lokalen Abstand zum Handgelenk und die Fingerbeugung an die konvexen Teile des Griffs an. Beim Aufnehmen und Loslassen kann die freie Handbahn zusätzlich ausweichen. Für markierte Daumenberührungen dreht er die beiden letzten Fingerglieder gemeinsam zur Kontaktfläche. Voraussetzung sind passende Fingerketten und ein gebundenes Hand-Mesh.

Bei `shape: "press"` richtet sich die Korrektur nach der Haut des Zeigefingers und der Tastennormalen. Die Messung bezieht sich auf das angegebene Tastenzentrum. Die drückende Hand trägt das Gerät dabei nicht. Die Abstände gelten für die in der Begleitdatei beschriebene Form. Bei einem anders modellierten Objekt müssen Griffpunkte und Kontaktflächen erneut geprüft werden.

- `--no-grip-fit` behält die ursprünglichen Griffabstände und Fingerposen bei, während die Arme weiterhin ihre Ziele ansteuern. `--no-hand-ik` belässt die Arm- und Fingeranimation in FK. Der Mesh-Test bleibt bei beiden Vergleichen verfügbar. Ohne Zielrig übernimmt Blender die in der GLB enthaltene Bewegung unverändert.
- Für den UE-Export der Requisiten dieselbe Prüfdatei an `props_fbx.py --retarget-report Ergebnis/Pruefung.json` übergeben. `rest_m` enthält die Ruhepositionen relativ zum Ursprung im kanonischen Achsensystem, `hand_alignment_xyzw` die Korrektur der Handachsen. `grip_fit[].local_wrist_shift_m` verschiebt das Handgelenk im lokalen XYZ-System der Requisite, vor Multiplikation mit `world_scale`. Beim Griffwechsel gilt die Verschiebung pro Hand und Intervall. Für Freiflug und Übergaben braucht die Requisite eine eigene Bahn oder passende Wechsel der Bindung. Ein einzelner dauerhaft aktiver Socket deckt nur eine konstante Bindung ab.

## Messwerte lesen

Mit `--report Ergebnis/Pruefung.json` prüft Blender jedes Schlüsselbild und bei zusätzlicher GLB-Ausgabe auch jedes reimportierte Bild. Ohne Bericht prüft es Anfang, Mitte und Ende. Handziele werden in der Arbeitskopie immer über die ganze Bewegungsfolge ausgewertet.

Mit `--subframes 4` prüft Blender die Fußkontakte zusätzlich nach einem Viertel, der Hälfte und drei Vierteln jedes Schlüsselintervalls. Gültig sind 1, 2, 4 und 8. Mit `--check-mesh` misst das Werkzeug außerdem den tiefsten verformten Vertex jedes Fußes. Einbezogen werden sichtbare Meshes mit Fuß- oder Zehengewichten über 0,2. Der Test braucht eine konstante Vertex-Reihenfolge. Deaktiviere dafür Modifier, die die Topologie ändern, oder lass den Mesh-Test für dieses Rig weg. Bei einer Übertragung prüft er zusätzlich Hand- und Knieauflagen und die Requisitenkontakte an den Schlüsselbildern sowie Daumenberührungen an den markierten Kontaktbildern.

Lies zuerst `contact_review` für die Namen auffälliger Clips und dann `clips.<Name>.contact_issues` für die Gründe. Der Standardgrenzwert beträgt 1 mm und lässt sich mit `--contact-limit-mm` ändern. Mit `--strict-contacts` liefert Blender nach Speicherung der Arbeitskopie und der Prüfdatei einen Fehler, sobald ein Clip eine Prüfung verlangt. Dafür muss Blender mit `--python-exit-code 1` laufen. Verwende für eine Abnahme `--report` zusammen mit `--check-mesh`. Ohne Mesh-Test stammen die Oberflächenprognosen aus den Ruhepunkten und den linearen Hautgewichten.

```powershell
$bericht = Get-Content -Raw -Encoding utf8 Ergebnis/Pruefung.json | ConvertFrom-Json
foreach ($name in $bericht.contact_review) {
    $name
    $bericht.clips.$name.contact_issues
}
```

| Feld | Bedeutung |
|---|---|
| `joint_error_mm`, `rotation_error_deg` | Größter Unterschied zwischen Sollpose und Blender-Auswertung. Bei Fremdrigs beziehen sich Positionsfehler auf die übertragenen Positionsziele. |
| `ankle_error_mm` | Größter Restabstand zum angeforderten Knöchelziel. |
| `slip_mm` | Größte horizontale Abweichung eines stationären Sohlenmarkers vom Beginn seines Kontaktintervalls. Bei In-Place wird die gespeicherte Bahn addiert. Ohne Bahn oder brauchbares Intervall steht hier `null`. |
| `penetration_mm` | Tiefster virtueller Sohlenpunkt relativ zur neutralen Auflageebene desselben Schuhs. |
| `key_slip_mm`, `key_penetration_mm` | Dieselben Werte ausschließlich an den Schlüsselbildern. |
| `mesh_penetration_mm`, `mesh_contact_gap_mm` | Mit `--check-mesh` größte Eindringtiefe und größte Kontaktlücke der ausgewerteten Geometrie relativ zu deren tiefstem Punkt in der Ruhepose. |
| `wrists` | Pro Seite Abweichung vom gewichteten Ziel und bei Gewicht 1 vom festen Kontaktpunkt. `both` misst zusätzlich Fehler der Griffweite und des dreidimensionalen Verbindungsvektors bei beidseitigem Vollkontakt. |
| `wrists.<Seite>.max_locked_error_mm` | Restabstand zum angepassten Kontaktziel. `max_requested_error_mm` misst gegen die ursprüngliche Vorgabe, `max_adaptation_mm` die Korrektur des Zielpunkts. `max_wrist_bend_deg` vergleicht die kalibrierten Längsachsen von Hand und Unterarm. |
| `balance`, `angular_motion` | Maximaler Ausgleich von Becken, Wirbelsäule und gegebenenfalls Fußhebung. Pro Körperbereich außerdem die größte lokale Winkeländerung je Bild und die Änderung dieses Schritts in Grad. Die Bildrate im Bericht beachten. |
| `surfaces.palms`, `surfaces.knees` | Eindringtiefe und Restfehler der ausgewerteten Auflagefläche. `locked_samples` zählt die tatsächlichen Stützproben. |
| `opposition` | Die vorhergesagte und mit `--check-mesh` die gemessene Entfernung der beiden Spitzenmarken in Millimetern. `mesh_crossing_pairs` meldet mögliche Überschneidungen getrennter Handdreiecke. |
| `surfaces.prop`, `grip_fit[].mesh` | Tiefste Überschneidung von Handdreiecken mit einem konvexen Requisitenteil und größter Oberflächenabstand je belastetem Finger oder Handballen. `unreached_samples` zählt Proben mit mehr als 2 mm Armfehler, die für die Griffweite ausgelassen werden. |
| `reimport` | Größte Positions- und Winkelabweichung beim erneuten Einlesen der optionalen GLB. |

Die Werte gelten für die geprüften Kontaktbereiche und Zeitpunkte. Bei gleichbleibenden Griffen verwendet die Prüfung Schranken mit bis zu 0,005 mm zusätzlicher Toleranz. `max_depth_bound_mm` nennt die obere Schranke der Eindringtiefe. Bei schnellen Bewegungen mit 24 oder 30 Bildern pro Sekunde können zwischen korrekten Schlüsselbildern sichtbare Abweichungen auftreten. `--subframes` misst diese Abweichungen. Für feinere Bewegungsdaten die Quelle mit 120 Hz neu erzeugen und die Übertragung wiederholen.

Die Prüfung erfasst weder eine vollständige Körperkollision noch Muskelkräfte oder individuelle Gelenkgrenzen. Bei ungewöhnlichen Proportionen, fehlenden Fingern oder mehrlagigen Handschuhen sind eine Sichtprüfung und gegebenenfalls eine angepasste Griffposition nötig. Prüfe auch die Wiedergabe nach der Engine-Kompression. Ein bestandener Blender-Reimport allein belegt keine erfolgreiche Wiedergabe im Zielspiel.
