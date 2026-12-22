# Gesichtsanimation als GLB

Die GLB enthält eine stilisierte 3D-Büste, zwei Knochen, 52 Morph Targets und alle gewählten Gesichtsclips. Ein Export braucht Python und Node.js. Die benötigte Three.js-Bibliothek liegt im Skill. Es sind weder npm-Pakete noch ein Webserver nötig.

## Eigene Szene exportieren

Setze in PowerShell `$skill` auf den Ordner des entpackten oder installierten Skills. Der erste Schritt erzeugt aus dem Schauspielbeispiel eine abgetastete JSON-Datei und die interaktive HTML-Vorschau. Der zweite Schritt liest diese neue JSON-Datei und schreibt die animierte Büste.

```powershell
$skill = ".\motion-forge"
python -B "$skill\scripts\face.py" "$skill\assets\examples\acting.json" ".\Gesicht.json" --fps 60 --html
if ($LASTEXITCODE -ne 0) { throw "Gesichtskurven konnten nicht erzeugt werden." }
node "$skill\scripts\face_glb.cjs" ".\Gesicht.json" ".\Gesicht.glb"
```

Für eigene Clips passe eine Kopie von `acting.json` an. Eine im HTML-Editor gespeicherte Pose enthält `curves` und `head`. Ergänze die Zeit `t` in Sekunden und füge das Objekt in die zeitlich sortierte Liste `poses` des gewünschten Clips ein. Führe beide Befehle mit der geänderten Quelldatei erneut aus. Mit `--replace` am jeweiligen Befehl kannst du vorhandene Ergebnisse ersetzen.

## Ergebnis prüfen

Importiere die GLB in Blender und wähle eine Action im Aktionseditor. Das Beispiel enthält `AN_Listen`, `AN_Alert` und `AN_Speak`. Für die Kombination aus Lächeln und Wangenbewegung eignet sich `AN_Listen` bei etwa 2,44 Sekunden. In `AN_Speak` folgen die Lippenformen zeitlich gesetzten Lauten. Eine Tonspur ist nicht enthalten.

Das Modell verwendet Meter, +Y nach oben und +Z nach vorn. Die Drehung des Knochens `Head` und die 52 Gewichte werden pro Zeitschritt gespeichert. Die Wurzel `Root` bleibt fest. Das doppelseitige Material `Face_Vertex` nutzt die Vertexfarben als Basisfarbe. Falls ein Importprogramm die kompakten Morph-Daten nicht liest, ergänze im zweiten Befehl `--dense`. Diese Variante schreibt sämtliche Positionsdifferenzen und speichert Normalen nur für das Ausgangsmodell.

## Unterschiede zur HTML-Vorschau

Im HTML-Editor folgen die Lider den Augäpfeln, die Lippen begrenzen den sichtbaren Zahnrand und Hals und Schultern folgen dem Kopf zeitversetzt. In der GLB addieren sich die einzelnen Formänderungen linear. Bei starken Kombinationen können deshalb Mundwinkel, Zahnabdeckung oder Lider abweichen. Die Iris ist im Modell farbige Geometrie, Lichtreflexe und Haarstruktur erscheinen je nach Renderer anders.

## Lidschluss und Lippenkontakt messen

Prüfe die animierte GLB nach dem Export. Gib mit `--recipe` die tatsächlich verwendete Quelle an. So erkennt das Werkzeug auch einen geplanten Verschluss, dessen Kurve nie den vollen Wert erreicht hat.

```powershell
python -B "$skill\scripts\face_check.py" ".\Gesicht.glb" --recipe "$skill\assets\examples\acting.json" --json ".\Kontakt.json"
```

Mit `--clip AN_Speak` wählst du einen einzelnen Clip aus. Wiederhole die Option für mehrere Clips. Mit `--replace` kannst du eine vorhandene Prüfdatei ersetzen. Das Werkzeug braucht nur Python und liest sowohl die kompakte als auch die dichte GLB.

Die Prüfung rekonstruiert an jedem Schlüsselbild die Positionen von 35 gegenüberliegenden Randpaaren je Auge und 46 Paaren an den Lippen. `gap_mm` misst den größten räumlichen Abstand bei vollem Verschluss. `inversion_mm` erfasst im gesamten Clip, wie weit sich der obere Rand unter den unteren schiebt. Die Standardtoleranz beträgt 0,1 mm und lässt sich mit `--tolerance-mm` anpassen. Die Prüfung erwartet bei vollen Blinkereignissen, `MBP` ab Stärke 1 und expliziten vollen Verschlüssen den nächstliegenden Abtastwert. Einträge in `missed` nennen Kanal und Bildindex ab 0. Bei einem abgeschnittenen Ereignis kann der Index fehlen.

Ein Clip ohne vollen Verschluss und ohne sonstigen Befund hat im Bericht `passed: null`. Für ein positives Gesamtergebnis muss mindestens ein voller Verschluss geprüft worden sein und alle Prüfungen müssen ohne Fehler bleiben. Rückgabewert 0 bedeutet bestanden, 1 bedeutet Fehler oder fehlender Kontaktnachweis, 2 meldet einen Aufruf- oder Dateifehler.

Der Test ist auf die originale Büste beschränkt. Kontrolliere zusätzlich durchscheinende Augen, Zähne und Zunge in Frontal- und Schrägansicht. Ein korrekter Randabstand schließt einen lokalen Durchtritt durch die Fläche nicht aus. Nach Retargeting, Kurvenkompression oder Änderungen der Topologie die Kontaktbilder im Zielsystem neu prüfen.

## Neutrale Büste und FBX

Für den [FBX-Export der Büste](fbx.md#gesichtsbüste-mit-52-morph-targets) erzeuge eine neutrale Version mit vollständigen Positionsdaten. Diese Datei enthält das Rig ohne Clips.

```powershell
node "$skill\scripts\face_glb.cjs" --neutral ".\FaceRig.glb"
python -B "$skill\scripts\face_check.py" ".\FaceRig.glb" --curves ".\Gesicht.json" --recipe "$skill\assets\examples\acting.json"
```

`--curves` kombiniert die neutrale GLB für die Messung mit den abgetasteten Gewichten aus `face.py`. Damit prüfst du die Daten vor dem FBX-Export. Für die spätere Kontrolle der importierten FBX verwende dieselben Gewichte an den 52 Morph Targets des Zielmodells.
