# Paired engineering tournament review (inert archive)

Base engine: PR34 exact commit `b460a541d7ad20e7b02febac245ed5e15abd117a`, tree `63f38bd8e7cfda43785a622c3d124916530c9b20`. This branch is documentation only: neither the engine nor official scoring/admission nor workflows change. The two `.py.txt` files are exact source-review copies, not executable entry points in the branch.

- Harness SHA-256: `25e2111673e9c411e092c1cd192ff7beaff0f118a7cfba644c5c903a973baf33`
- Test SHA-256: `7490cf577a306aebedf35be96a4468df8a50e8634a63c8728fd3069a3b7796e8`
- Baseline SHA-256: `32d34f325a1f3bf65b07fc82960fb7df9bc11d3581e6d9fc21ffd84e591b7f74`
- Autonomous A SHA-256: `6889abb978d9558519eb0034793cd81126123089ef604d9ed6306e8b124e14ce`
- Autonomous B SHA-256: `e256b030cd9dd71e4bc205b66b913e3afd3e534fb067f7bca6476bc306bf6116`

The two policy artifacts are frozen separately at `4fca6018c9568edc607a62e81fe436953dfcb5a1`. No actual private RNG seeds, receipts, worlds, operator plans, or results are present here. All 16 unit tests used only throwaway mocked bytes: interpreter flags, explicit unscored curves, malformed resource/action evidence, CLI secret suppression, frozen entry artifact tampering, repeated execution lock, exact 48-arm geometry, commitment tampering, failed blocks, missing/duplicate receipts, matched exogenous provenance, and nullable terminal liquidation. Actual four entrant commands successfully start and accept EOF with isolated Python flags `-I -S -B`; no actual market request or tournament run occurred in this review.

## Revised preflight; original failure retained

The original reviewed archive is `8e4fa1e4aa1f32196a8115b0e467109dd5edeffa`. A separate operator rerun was blocked before generation because an environment-injected, empty, read-only `.git` directory under `/tmp` was mistaken for a repository by the old marker-only test. No marker was modified or removed, no genuine seed was generated, and no world was executed. This revision probes actual Git discovery from the nearest existing directory using a sanitized Git environment and cross-filesystem discovery; any success (actual worktree or bare repository), ambiguous error, marker file/symlink, or nonempty marker directory is rejected. Only a demonstrably non-repository empty directory marker is permitted. Tests include an isolated empty-marker fixture and actual initialized, linked-worktree and bare repositories, malformed markers, hostile Git environment, and insufficient disk before RNG access. The other 13 tests remain passing.

Storage planning requires 5,175,771,136 free bytes before prepare/execute: 45 retained arms ×40 MiB observed estimate + 3 active ×1 GiB sampled workspace budget +64 MiB overhead. The local /tmp volume at review had 5,210,279,936 free bytes (only ~33 MiB beyond the estimate); a larger approved local private nonrepository volume is preferable. This check does not reserve space or guarantee all runs fit; actual disk growth remains subject to existing trial budgets. No automatic retry or seed replacement.

## Operator workflow (after authorization only)

Use a separate checkout of exact PR34 and copy the two inert review files into its untracked `tools/policy_tournament_review.py` and `tools/test_policy_tournament_review.py`. Use the exact checked source package (`PYTHONPATH=src`; on Windows set the equivalent environment variable). Verify SHA-256 and run the standard-library tests:

    PYTHONPATH=src:tools python -m unittest discover -s tools -p test_policy_tournament_review.py -v

Only after operator authorization, use `prepare --root <new-owner-only-private-directory-outside-any-git-worktree> --policy-a <frozen-A> --sha-a <A-hash-above> --policy-b <frozen-B> --sha-b <B-hash-above>`. This action generates two independent cryptographic 256-bit values once, exclusively writes a canonical private plan and artifact bytes, and returns **only** the opaque manifest SHA-256. Do not publish the private manifest. After independently verifying the plan and separately committing its opaque SHA, the operator may run `execute --root <same> --approved-sha256 <exact-SHA>`. The execution lock prohibits reroll, retry or automatic resume; interrupted or failed arms are retained.

Each cluster shares the same seed across six V2 scenes: canonical normal; stochastic speculation, supply crisis, information noise, transition; severe service-cost normal. Four entrants independently execute each world (cash and buy-hold share the baseline bytes, two separate autonomous policies). The 48 worlds each use 20 firms, 100 background traders, 120 continuous history and 180 formal decisions; max concurrency 3, 600-second world budget, 30-second process budget, sampled 1 GiB RSS/workspace limits. The 180-period decision mark and separately feasible terminal liquidation are retained, with nulls for unavailable marks/full liquidation. The summaries expose finite actual sampled resource values, actual action/fill counts and matched exogenous hashes only, with per-world paired differences and equal-weight within-cluster descriptive means. Failed/missing evidence cannot become a ranked result. No p-values with two independent clusters; no official ranking or competitive fairness claim.

## Limitations

The subprocesses are trusted, independently authored standard-library JSONL scripts. `-I -S -B` isolates Python import/site configuration and disables byte-code writes, not OS filesystem/network access; this is not a sandbox, proof of blindness against adversarial contestants, or security qualification. No seed is placed in the entrant command/environment or public output; a same-user process could intentionally read private local files. Keep the whole operator root private (owner-only POSIX permissions; on Windows enforce suitable ACL externally). Only the commitment JSON and validated public-safe summary are intended for possible publication after separate review. Actual cloud execution is an engineering-only test, not native Windows acceptance or a real monotonic hour.
