# Motion Forge 1.1

Use Python 3.10 or newer. From this folder, pick a fresh output directory for each run. No recordings, external services or trained weights are required for synthesis. The bundled offline viewer, diagnostic messages and detailed reference guides use German.

## Reproduce the climb

```sh
python -B scripts/pipeline.py --out work/summit --paths assets/examples/paths_stairs.json --layers assets/examples/summit.json --only AN_Summit --fps 120
```

Open `Motion.html` in a browser. Keep `Motion.glb` and `Motion.json` together. The sidecar includes timing, contacts, object tracks, the stage and measurements. Add `--verify` with NumPy installed to inspect the deformed geometry. The offline preview shows Aero.

## Direct more takes

| Intent | Arguments to add after the new output folder |
|---|---|
| Full set of 37 body takes | `--library` |
| Metered running | `--clips run --speed-mps 3.5 --cycles 4` |
| Walk, run and slow down | `--clips walk run --sequence assets/examples/sequence.json --only AN_PaceChange` |
| Carry a cell upstairs | `--paths assets/examples/paths_stairs.json --layers assets/examples/interaction_stairs.json --only AN_StairsCell` |
| Clap and touch fingertips | `--poses assets/examples/cadence.json` |
| Hand a camera across | `--poses assets/examples/interaction.json` |
| Operate a device | `--poses assets/examples/interaction_panel.json` |
| Add separate face curves and animated bust | `--face assets/examples/acting.json --face-glb` with Node.js |
| Check a rig in Blender | `--target MyCharacter.fbx --inspect` |
| Export | `--blend --fbx` with Blender |
| Local MP4 | `--video` with NumPy, Pillow, ModernGL, glcontext, FFmpeg and OpenGL |

The solver builds source motion first. It then applies pose recipes, paths, sequences and layers, in that order. A layer names its source and a new take. Times in phase mode run from 0 to 1. For example, the stop signal reaches its event at phase 0.746. Adjust the gaze targets, wrist position, rotation, finger shape and elbow pole independently. Root translation and the lower body are protected. Keep wrist positions reachable and inspect contacts again after each edit.

Use a copy of the character and inspect the target skeleton first. Match missing names with `--mapping` and define the shoe profile with `--feet`. Add `--strict-contacts` when baking a target to reject unresolved contacts. Inspect the target in Blender and read `Bake.json`. Treat a different skeleton as a new validation problem.

## Unreal Engine

The Windows bridge was exercised with Unreal Engine 5.9 and Blender 5.2.3. Enable Python Editor Script Plugin and Editor Scripting Utilities. Close any other editing session on the target project. Use a disposable project and a fresh package path. Only pass `--destination` when an actual import is intended.

```sh
python -B scripts/pipeline.py --out work/ue01 --clips walk run --fbx --project MyGame.uproject --destination /Game/MotionTests/Take01 --root-motion
```

For an existing character, add `--ue-mesh /Game/Characters/SK_Hero` and inspect the skeleton first. Keep prop and terrain setup in sync with the JSON sidecar. Facial animation requires compatible curves or morph targets on a face rig. The helmeted Aero mesh has no facial morphs. Compare raw and compressed playback after import. A stock UE face compression test showed a maximum channel change of 0.1453 on a 0–1 scale. Check fast lip and eyelid closures visually.

Run `python -B scripts/selftest.py` for the short test or add `--matrix` for all eight sample rates. Use 120 Hz for critical contacts. Check lower rates independently. See [the skill](SKILL.md) for all detailed references.
