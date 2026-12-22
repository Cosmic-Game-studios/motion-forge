# Motion Forge

**Coming Soon** · Procedural character animation for Unreal Engine 5.9

Motion Forge animates game characters without motion capture recordings. The animation tool is still in development. You can already watch seven preview videos, including footage recorded directly in Unreal Engine 5.9.

[**Watch the previews**](https://cosmic-game-studios.github.io/motion-forge/) · [See the Unreal Engine demo](https://cosmic-game-studios.github.io/motion-forge/?film=unreal) · [Compare foot and hand contact](https://cosmic-game-studios.github.io/motion-forge/?film=vergleich)

[![Aero performing a straight backflip. Watch the acrobatics preview.](media/akrobatik.webp)](https://cosmic-game-studios.github.io/motion-forge/?film=akrobatik)

## Preview videos

All seven videos are available in **1080p at 60 fps**. Select a title to open the interactive player or a duration to open the MP4 directly. The player controls and on-screen titles are in German.

| Preview | What to watch for | MP4 |
| --- | --- | ---: |
| [Backflip, side plank and 360° jump](https://cosmic-game-studios.github.io/motion-forge/?film=akrobatik) | Watch how Aero transfers weight onto one hand and lands the spin one foot at a time. | [0:34](https://cosmic-game-studios.github.io/motion-forge/media/akrobatik.mp4) |
| [Unreal Engine 5.9 gameplay preview](https://cosmic-game-studios.github.io/motion-forge/?film=unreal) | Three animation loops run side by side in Play mode. Follow the scanner, the facial expressions and the two-handed grip. | [0:12](https://cosmic-game-studios.github.io/motion-forge/media/unreal.mp4) |
| [Sprint, landing and pickup](https://cosmic-game-studios.github.io/motion-forge/?film=aktionen) | Aero brakes, lands on one leg, kneels to pick up a scanner and switches to a two-handed grip. | [0:31](https://cosmic-game-studios.github.io/motion-forge/media/aktionen.mp4) |
| [Walking, running and sprinting](https://cosmic-game-studios.github.io/motion-forge/?film=lauf) | Compare heel strike, the roll onto the forefoot and the swing of the opposite arm. | [0:31](https://cosmic-game-studios.github.io/motion-forge/media/lauf.mp4) |
| [Finger coordination](https://cosmic-game-studios.github.io/motion-forge/?film=finger) | The thumb makes seven fingertip contacts before the fingers curl in sequence and form hand signs. | [0:38](https://cosmic-game-studios.github.io/motion-forge/media/finger.mp4) |
| [Gaze and facial expressions](https://cosmic-game-studios.github.io/motion-forge/?film=mimik) | Follow the eyes, then the head. Look for blinks, an uneven smile and silent speech movements. | [0:25](https://cosmic-game-studios.github.io/motion-forge/media/mimik.mp4) |
| [Foot and grip comparison](https://cosmic-game-studios.github.io/motion-forge/?film=vergleich) | Check for sliding feet, shifting wrists and gaps between the palms and the handle. | [1:01](https://cosmic-game-studios.github.io/motion-forge/media/vergleich.mp4) |

## Inspect a movement frame by frame

1. Choose a chapter below the player. For a close look at the grip, open [Sprint, landing and pickup](https://cosmic-game-studios.github.io/motion-forge/?film=aktionen) and select the chapter at **0:20**.
2. Set playback speed to **0.25×**. This slows down even the sections already shown in slow motion.
3. Pause just before contact. Press **comma** to step back one frame or **period** to step forward. You can also use the frame buttons below the video. The left and right arrow keys skip five seconds.

## How Motion Forge works

Motion Forge combines authored poses, joint angles and contact targets to control where the feet meet the ground and how the hands hold an object. Aero’s body rig has 53 bones, including 30 finger bones. A separate facial rig uses 52 expression channels. The finger and facial studies are silent.

In the [side-by-side comparison](https://cosmic-game-studios.github.io/motion-forge/?film=vergleich), both figures perform the same choreography. The figure on the left interpolates between five poses per second and extra poses at key events. On the right, Motion Forge samples the movement 120 times per second and corrects foot and hand contact. The comparison shows the combined effect of those two changes. Neither side uses recorded motion capture.

The contact measurements apply to the demo rig. Characters with different proportions, footwear or grip sizes need their own adjustments.

---

[Cosmic Game Studios](https://github.com/Cosmic-Game-studios) · [Watch Motion Forge](https://cosmic-game-studios.github.io/motion-forge/)
