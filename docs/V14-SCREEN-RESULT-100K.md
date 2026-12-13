# 100k layout screen result (run 48095947879)

What the re-screen measured, before the million-action certification runs.

## What this screen is

Twenty case groups - 5 workloads (`matched`, `resting`, `cancel`, `multi`,
`mixed`) x 2 identifier profiles (`short`, `long`) x 2 range codecs (`zstd-5`,
`zstd-19`) - each run twice (40 samples, 80 raw certifications, 40 paired
comparisons) at 100,000 actions per sample.

The screen measures **one** number per group: the reduction in retained file
family bytes against the V8 reference. It does not measure memory, wall time or
correctness; those belong to the million-action certification, which has its own
gates.

`default_80pct_platform_groups = 13` and `lab_80pct_platform_groups = 20`.

## The table

| Case | default % | clears 80% | lab % | clears 80% |
|---|---:|---|---:|---|
| long-cancel-zstd-19 | 78.59 | no | 81.47 | yes |
| long-cancel-zstd-5 | 77.96 | no | 80.85 | yes |
| long-matched-zstd-19 | 81.14 | yes | 86.43 | yes |
| long-matched-zstd-5 | 81.11 | yes | 86.40 | yes |
| long-mixed-zstd-19 | 77.80 | no | 83.71 | yes |
| long-mixed-zstd-5 | 77.77 | no | 83.68 | yes |
| long-multi-zstd-19 | 81.14 | yes | 86.43 | yes |
| long-multi-zstd-5 | 80.88 | yes | 86.18 | yes |
| long-resting-zstd-19 | 64.97 | no | 80.95 | yes |
| long-resting-zstd-5 | 64.95 | no | 80.93 | yes |
| short-cancel-zstd-19 | 86.31 | yes | 86.41 | yes |
| short-cancel-zstd-5 | 85.53 | yes | 85.63 | yes |
| short-matched-zstd-19 | 86.49 | yes | 86.71 | yes |
| short-matched-zstd-5 | 85.28 | yes | 85.51 | yes |
| short-mixed-zstd-19 | 84.43 | yes | 84.85 | yes |
| short-mixed-zstd-5 | 83.62 | yes | 84.04 | yes |
| short-multi-zstd-19 | 86.49 | yes | 86.70 | yes |
| short-multi-zstd-5 | 85.22 | yes | 85.43 | yes |
| short-resting-zstd-19 | 81.22 | yes | 82.86 | yes |
| short-resting-zstd-5 | 79.81 | no | 81.45 | yes |

## What it says

- The lab layout clears 80% in every group; its weakest group is 80.85%, so the
  margin is thin but uniform.
- The default layout misses in seven groups, always the long identifier profile
  for `cancel`, `mixed` and `resting`, plus `short-resting-zstd-5` at 79.81%.
- The gap is widest for `long-resting`: 64.95% against 80.93%. Roughly fifteen
  points of retained bytes live in the reservation history that the lab layout
  encodes differently and the default layout keeps verbatim.
- Within one identifier profile the codec moves the default number between
  0.02 and 1.41 points (widest at `short-resting`, narrowest at `long-resting`).
- Identifier length moves it between 4.17 and 16.24 points (widest at
  `resting-zstd-19`). The identifier profile is the dominant variable, by an
  order of magnitude over the codec.

## What it does not say

This is one workload family at 100k actions on one platform. It says nothing
about the million-action gates (peak RSS, sampled workspace, independent
recovery), which is what the certification matrix exists to establish. Treat the
table as a screen on the storage mechanism, not as a verdict.

Provenance: run 48095947879, artifact 16201777969,
`marketworld-v14-layout-summary.json`, summary SHA-256
`4f5ac21733bacd4436ba82a578d4a90fc42c704a46697d6893e62b56497179db`, measured
code `70de757`.
