# Gait benchmark

The [six-speed study](https://cosmic-game-studios.github.io/motion-forge/#results) compares the previous Motion Forge build and version 1.1 at the same cadence, forward speed, frame rate and rig dimensions. [angles.json](angles.json) contains aggregate reference curves, predicted mean curves, file hashes and errors. The rows are hip, knee and ankle. The 101 columns cover 0 to 100 percent of one stride.

## Reference data

- Walking uses the [version 6 dataset](https://doi.org/10.6084/m9.figshare.5722711.v6) by Claudiane A. Fukuchi, Reginaldo K. Fukuchi and Marcos Duarte. See the [2018 PeerJ paper](https://pmc.ncbi.nlm.nih.gov/articles/PMC5922232/). We selected the closest treadmill speed for each person within 0.10 m/s and excluded trials marked as using the handrails.
- Running uses the [version 5 dataset](https://doi.org/10.6084/m9.figshare.4543435.v5) by Reginaldo K. Fukuchi, Claudiane A. Fukuchi and Marcos Duarte. See the [2017 PeerJ paper](https://pmc.ncbi.nlm.nih.gov/articles/PMC5426356/). We included complete curves for each standardized speed.

Participant numbers divisible by three formed the internal holdout. The same person could contribute at multiple speeds. Do not sum row counts. The holdout was scored after fixing the gait settings. Other participants informed development. No recorded motion is passed into the generator.

## Calculation

Each generated GLB contains four cycles sampled at 120 Hz. Both legs are aligned to their own foot-down events. Read the local sagittal angles from the Aero skeleton, normalize each stride to 101 phase samples and average eight strides. Average the two sides for each reference participant, then compute the pointwise median and 10th and 90th percentiles across people.

Calculate root mean square error against that median using phases 0 to 99. The last point repeats the first phase. Take the unweighted arithmetic mean of the 18 joint-by-speed errors. No extra time warping or fitted angle offset is applied. The displayed 1.35 m/s case uses exactly 1.3546875 m/s. These are treadmill angle comparisons, subject to different joint conventions, footwear and body proportions. This is an internal evaluation with small samples.

## Reproduce

From the repository root, install NumPy and SciPy in your Python environment. The animation generator itself uses the standard library. The six cases have explicit stride and tempo settings. The general automatic speed option can choose a different cadence.

```sh
python -B benchmarks/trials.py motion-forge work/gait
```

For a full recomputation, obtain the source files from the versioned datasets above. Put `WBDSinfo.csv`, the treadmill angle files matching `WBDS??walkT??ang.txt` from the walking ASCII archive and all `RBDS???processed.txt` tables together in `benchmarks/data/`. Keep the source files local.

```sh
python -B benchmarks/benchmark.py work/gait --group test
```

To audit the exact original run, unpack [the generated controls](https://github.com/Cosmic-Game-studios/motion-forge/releases/download/v1.1.0/Motion-Forge-Gait-Controls.zip) and run the second command on each of the `previous` and `current` folders. The data download is unnecessary to view the published aggregate curves or either animation.
