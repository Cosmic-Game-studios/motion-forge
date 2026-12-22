# Motion Forge

**Prozedurale Spielanimationen für Unreal Engine 5.9**

Wie verändert sich ein Schritt, wenn der Fuß beim Abrollen am Boden bleibt? Wie greifen Daumen und Finger einen Gegenstand? Die Filme zeigen diese Bewegungen aus verschiedenen Blickwinkeln und in Zeitlupe.

[**Videogalerie öffnen**](https://cosmic-game-studios.github.io/motion-forge/) · [Direkt zum Vergleich](https://cosmic-game-studios.github.io/motion-forge/?film=vergleich)

[![Aero im gestreckten Rückwärtssalto. Zum Film.](media/akrobatik.webp)](https://cosmic-game-studios.github.io/motion-forge/?film=akrobatik)

## Filme

Alle Filme laufen in Full HD mit 60 Bildern pro Sekunde. Die Links in der ersten Spalte öffnen die Galerie mit dem passenden Film. Über die letzte Spalte kannst du die MP4-Datei direkt aufrufen.

| Film | Worauf du achten kannst | Video |
| --- | --- | --- |
| [Salto, Seitstütz und Drehsprung](https://cosmic-game-studios.github.io/motion-forge/?film=akrobatik) | Gestreckter Rückwärtssalto, Lastwechsel auf eine Hand und 360°-Sprung mit versetzter Landung | [0:34](https://cosmic-game-studios.github.io/motion-forge/media/akrobatik.mp4) |
| [In Unreal Engine 5.9](https://cosmic-game-studios.github.io/motion-forge/?film=unreal) | Direkte Aufnahme aus dem Spielmodus mit Scanner, Mimik und Zweihandgriff in drei unabhängigen Schleifen | [0:12](https://cosmic-game-studios.github.io/motion-forge/media/unreal.mp4) |
| [Antritt und Gerätegriff](https://cosmic-game-studios.github.io/motion-forge/?film=aktionen) | Abbremsen, Landung auf einem Bein, Knien, Scanner aufnehmen und beidhändig greifen | [0:31](https://cosmic-game-studios.github.io/motion-forge/media/aktionen.mp4) |
| [Gehen, Laufen, Sprint](https://cosmic-game-studios.github.io/motion-forge/?film=lauf) | Fersenaufsatz, Abrollen über den Vorfuß und gegenläufiger Armschwung | [0:31](https://cosmic-game-studios.github.io/motion-forge/media/lauf.mp4) |
| [Spiel der Finger](https://cosmic-game-studios.github.io/motion-forge/?film=finger) | Sieben Daumenkontakte, versetztes Einrollen und Wechsel der Handzeichen | [0:38](https://cosmic-game-studios.github.io/motion-forge/media/finger.mp4) |
| [Blick und Mimik](https://cosmic-game-studios.github.io/motion-forge/?film=mimik) | Blickwechsel, Lidschlag, asymmetrisches Lächeln und stumme Mundformen | [0:25](https://cosmic-game-studios.github.io/motion-forge/media/mimik.mp4) |
| [Fuß und Griff im Vergleich](https://cosmic-game-studios.github.io/motion-forge/?film=vergleich) | Unterschiede bei der Fußstellung, den Handgelenken und dem Abstand zum Griff | [1:01](https://cosmic-game-studios.github.io/motion-forge/media/vergleich.mp4) |

## Einen Kontakt genau ansehen

1. Wähle einen Film und springe unter dem Player direkt zum gewünschten Kapitel.
2. Stelle das Tempo auf **0,25×**. In den bereits verlangsamten Aufnahmen wirkt diese Einstellung zusätzlich.
3. Pausiere kurz vor dem Kontakt. Mit den beiden Einzelbildtasten oder mit **Komma** und **Punkt** kannst du jeweils ein Bild zurück oder vorwärts gehen. Mit den Pfeiltasten springst du fünf Sekunden.

## Wie die Bewegungen entstehen

Die Körperbewegungen entstehen ohne Motion-Capture-Aufnahmen. Vorgegebene Posen, Gelenkwinkel und Kontaktziele steuern die Figur. Das Körpermodell Aero besitzt 53 Knochen, davon 30 für die Finger. Eine separate Gesichtsstudie steuert die Mimik über 52 Kanäle. Die Hand- und Gesichtsstudien sind stumm.

Im direkten Vergleich zeigen beide Seiten dieselbe Choreografie. Links interpoliert die Figur fünf ausgewählte Posen pro Sekunde sowie zusätzliche Ereignisposen. Rechts werden die Bewegungen mit 120 Abtastungen pro Sekunde berechnet und die Kontakte korrigiert. Der Vergleich zeigt den gemeinsamen Effekt beider Änderungen. Ein aufgezeichneter Mensch dient dabei nicht als Referenz.

Die gezeigten Kontakte und Abstände beziehen sich auf die Testfigur. Andere Körperproportionen, Schuhe und Griffweiten erfordern eine eigene Abstimmung.

---

[Cosmic Game Studios](https://github.com/Cosmic-Game-studios) · [Motion Forge ansehen](https://cosmic-game-studios.github.io/motion-forge/)
