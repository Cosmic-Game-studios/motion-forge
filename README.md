# Motion Forge

[![Motion Forge 1.1 • Character animation for Codex](media/cover.jpg)](https://cosmic-game-studios.github.io/motion-forge/)

**Describe a move, inspect the contacts and take an editable animation into your game.** Motion Forge combines a Codex skill with a local procedural animation tool. You can build a take from scratch without a capture suit, video input or a motion library.

[Download the complete tool and skill](https://github.com/Cosmic-Game-studios/motion-forge/releases/download/v1.1.0/Motion-Forge-Skill.zip) · [Try the interactive scene](https://cosmic-game-studios.github.io/motion-forge/#process) · [Watch the films](https://cosmic-game-studios.github.io/motion-forge/#films) · [Release files](https://github.com/Cosmic-Game-studios/motion-forge/releases/tag/v1.1.0)

## What we solved

A small change to a character's performance can mean hours of fixing the same foot plants and hand contacts. In Motion Forge, you can keep a verified climb, change the character's gaze, then put an object in both hands without rebuilding the legs. The solver protects lower-body motion when you layer an action. The checks run on the exported file, so a good pose in the authoring tool is only the first test.

**The creative decisions belong to you.** Codex turns your words into a timing plan and editable JSON. The tool calculates the joint transforms, solves contact constraints, writes the animation and measures the result. A prompt alone cannot tell you whether the shoe crossed a stair by 2 mm between keys. A repeatable test can. This is the practical advantage of combining the skill and the tool.

## Follow one prompt all the way through

> $motion-forge Have Aero climb three 16 cm steps, glance left on the second step, raise the right hand in a stop signal, then settle on the landing. Keep each planted foot fixed. Deliver a 120 Hz root-motion GLB, a preview and a contact report.

[![The same staircase played as a climb, stop signal and two-handed carry](media/ascent.webp)](https://cosmic-game-studios.github.io/motion-forge/?film=ascent#films)

```mermaid
flowchart LR
  A[Your direction] --> B[Codex reads the skill]
  B --> C[Editable JSON recipes]
  C --> D[Footsteps and body motion]
  D --> E[Gaze, arms and fingers]
  E --> F[GLB export and readback]
  F --> G{Contacts and visual review}
  G -->|Revise| C
  G -->|Accept| H[Blender, FBX or Unreal]
```

1. **Plan.** Codex chooses [three raised surfaces and six foot placements](motion-forge/assets/examples/paths_stairs.json). The CLI reads explicit recipes. Codex handles natural language.
2. **Solve.** The tool coordinates the pelvis, knees and foot roll. The [signal layer](motion-forge/assets/examples/summit.json) directs the gaze, guides the elbow and wrist, then opens the fingers. The signal peaks near frame 429.
3. **Check.** The tool reads the GLB back. The staircase example measured 0.0375 mm of maximum planted-marker drift. A separate mesh check sampled the shoes at 2,301 times per take and found a maximum depth of 0.142 mm into the surface.
4. **Revise.** Replace the signal with [two angled grips](motion-forge/assets/examples/interaction_stairs.json). Both hands now carry a power cell while the feet follow the original route. Review the action in real time, then scrub the contact frames.
5. **Deliver.** Keep the GLB and JSON together. The sidecar includes object motion, contact events and terrain. Bake to your own skeleton in Blender before evaluating the target character.

[Download all three takes and their reports](https://github.com/Cosmic-Game-studios/motion-forge/releases/download/v1.1.0/Motion-Forge-Summit.zip). Open `Summit/Motion.html` offline to orbit the rig, switch takes and inspect the foot paths.

## Quick start

**With Codex**, extract the [skill ZIP](https://github.com/Cosmic-Game-studios/motion-forge/releases/download/v1.1.0/Motion-Forge-Skill.zip) so the project contains `.agents/skills/motion-forge/SKILL.md`. Start a new session there and paste the prompt above.

**From the repository root**, use Python 3.10+ and a new output directory. The basic GLB and viewer use the Python standard library.

```sh
python -B motion-forge/scripts/pipeline.py --out work/summit --paths motion-forge/assets/examples/paths_stairs.json --layers motion-forge/assets/examples/summit.json --only AN_Summit --fps 120
```

Open `work/summit/Motion.html`. With NumPy installed, add `--verify` to check the deformed geometry. Use a fresh folder on every run. Get the full set of 37 body takes and three separate facial performances with the following command.

```sh
python -B motion-forge/scripts/pipeline.py --out work/library --library --face motion-forge/assets/examples/acting.json --fps 120
```

The [English guide](motion-forge/GUIDE.md) covers individual recipes, optional dependencies, Blender and Unreal. The [Codex skill](motion-forge/SKILL.md), reference manuals and offline interface include German. The helmeted Aero rig has 53 joints. Facial work uses a separate bust with 52 morph channels.

## Watch the tests

| Study | What to look for |
|---|---|
| [Six speeds, two builds](https://cosmic-game-studios.github.io/motion-forge/?film=gait#films) | Compare the character with the human reference curves. |
| [Foot plants at transitions](https://cosmic-game-studios.github.io/motion-forge/?film=joins#films) | Watch the planted toe during a change of pace. |
| [Clapping and fingertip contact](https://cosmic-game-studios.github.io/motion-forge/?film=cadence#films) | Check thumb opposition, individual fingers and both palms in close-up. |
| [Hand-off and two-handed carry](https://cosmic-game-studios.github.io/motion-forge/?film=handling#films) | Follow the prop as support passes between hands. |
| [Operating a device](https://cosmic-game-studios.github.io/motion-forge/?film=panel#films) | One hand supports the object while a finger touches three controls. |
| [Recognition](https://cosmic-game-studios.github.io/motion-forge/?film=recognition#films) | An original studio render of the facial rig, including a blink, a glance and a smile. |

## Did it get closer to measured human gait?

**16 of 18 comparisons improved.** Across three walking and three running speeds, the mean of the joint-specific angle errors fell from **12.10° to 4.63°**. Hip error increased at two walking speeds. Every cell below gives the previous and current root mean square error in degrees. Lower values are closer to the held-out median.

| Speed | People | Hip | Knee | Ankle |
|---|---:|---:|---:|---:|
| Walk 1.10 m/s | 11 | 3.88 → 2.85 | 10.96 → 5.87 | 5.82 → 3.41 |
| Walk 1.35 m/s | 10 | **1.87 → 4.41** | 6.52 → 5.23 | 5.37 → 3.29 |
| Walk 1.60 m/s | 9 | **2.14 → 3.68** | 5.24 → 4.53 | 5.78 → 3.89 |
| Run 2.50 m/s | 10 | 10.25 → 3.11 | 23.64 → 7.13 | 17.30 → 4.76 |
| Run 3.50 m/s | 13 | 5.58 → 3.32 | 13.96 → 6.07 | 17.18 → 3.67 |
| Run 4.50 m/s | 10 | 26.44 → 5.47 | 37.02 → 6.07 | 18.94 → 6.61 |

[Explore the curves](https://cosmic-game-studios.github.io/motion-forge/#results) · [Read the method](benchmarks/README.md) · [Download both sets of generated clips](https://github.com/Cosmic-Game-studios/motion-forge/releases/download/v1.1.0/Motion-Forge-Gait-Controls.zip)

We used the [walking](https://doi.org/10.6084/m9.figshare.5722711.v6) and [running](https://doi.org/10.6084/m9.figshare.4543435.v5) datasets by Fukuchi and colleagues to evaluate gait. The generator does not read the recorded trials. This is an internal comparison of two Motion Forge builds on one rig. It measures side-view leg angles and cannot establish universal motion-capture quality, acting quality or a ranking against other AI products.

## Export status and known limits

The 37-body-take export was exercised in Blender 5.2.3. A separate Unreal Engine 5.9 test imported 30 body takes, five props and three facial clips. On Aero, 943,877 joint positions were compared after reopening the project. Maximum differences were 0.635 mm in the raw pass and 0.641 mm in the compressed pass with retargeting enabled.

**Known issue with facial compression.** The default UE test changed one facial weight by up to 0.1453 on a 0–1 scale. Inspect lip and eyelid closure after import. A custom skeleton, mesh, different sample rate and cooked game each require their own checks. Start at 120 Hz for important contacts.

The bundled Three.js subset retains its [MIT notice](motion-forge/assets/studio-three.min.js).
