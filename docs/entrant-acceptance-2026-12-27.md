# Independent entrant acceptance — 2026-12-27

Product continuation from `6ae4de4` on `work/product-integration`. This is the
first backend product slice, not full Windows release acceptance and not a new
storage certification.

## Delivered

Optional exact SHA-256 declarations for non-secret entrant artifacts. Bounded
checks before admission, launch and scoring; changes fail closed and cannot
receive a score. Batch and holdout reports carry digests, not paths. Legacy plans
without declarations retain their identity. Three targeted regressions verify
resume rejection, mutation during trial, missing/non-regular/aliased files.

## Independently authored entrants

Two separate AI agents wrote the policies using only the public JSONL contract.
They are standalone standard-library Python programs in `examples/entrants`.
The operator applied formatting only; replaying the same withheld seed matrix
with the formatted files preserved all 12 state fingerprints, decisions and
metrics. These are AI-authored deterministic simulated strategies, not live LLM
inference or evidence of general investment skill.

| Entrant | SHA-256 | Scored trials | Submitted actions | Accepted actions |
|---|---|---:|---:|---:|
| A | `7a56a32ebcb6b6acfda68cc1e017b1ff48726d67f7bb39283d6d05ddc0a1340e` | 6/6 | 88 | 39 |
| B | `e3b0952a2755e9bb1e33933a2eae3e25f10128eea8839fedc2fbb846ac77fec1` | 6/6 | 117 | 33 |

Two cases (liquidity halt v1.1, information shock v2.1), three fresh withheld
seeds per case, two entrants per seed, independent worlds with identical initial
conditions per pair. Both use same per-window 10 s deadline and standard-library
subprocess mode (`python -I -S`). Ordinary gateway action rejection is not trial
failure. The final run scored 12/12, zero aborted, timed-out or unscored trials;
all independent recovery checks passed. Both case comparisons qualified for
independent-dimension rankings. No composite or statistical superiority claim.

The Linux Python 3.12 cloud run took 5.62 s for the 12 serial worlds, sampled
coordinator RSS 32,092,160 bytes and workspace 6,206,050 bytes; these are not
Windows or real-model performance, not hard peaks and exclude child RSS.
Resuming the completed batch re-read all 12 databases, preserved every result
and database SHA-256, and launched no additional entrants. A separate automated
integration test runs both example scripts through both protocol versions.

The [public aggregate](entrant-acceptance-2026-12-27.json) omits private seeds,
commands, paths, and operator evidence. Its commitment is
`f1982f27c895d4391757ee872aab2575cb45884c695b3a9a63692ab49d7af2a6`.
The private original inputs/results are retained separately; this commitment
is not externally independently reproducible until the operator releases the
matching private plan and evidence. Do not publish future holdout seeds.

## Code quality and regression checks

Ruff and mypy passed (200 source files). The final `tests/test_batch.py` run
passed 25/25, including independent entrants and declared artifacts. An earlier
full Linux suite (before adding that final integration test) finished with 1452
passed, 51 optional/platform skips, one failure and one deprecation warning.
The existing POSIX suspend CPU test reported 0.39→0.40 s accumulated CPU in
one pause observation; its isolated rerun passed. No pause test or tolerance was
changed. This is not a full green suite claim; the Windows quality workflow
must validate the submitted commit.

## Next product gate

Trusted local competition: unify batch creation and lifecycle with the control
service, provide a versioned public score/export surface and clear failure
handling; verify real external entrants from the Windows portable bundle. Then
implement operator UI against the accepted backend contracts. Security sandbox,
hard quotas and remote/untrusted hosting are not established. Keep V10 default,
V14 Lab optional, and Windows full-scale storage matrix separate.
