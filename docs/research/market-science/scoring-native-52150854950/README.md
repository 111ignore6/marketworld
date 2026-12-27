# Native Windows research scoring proof: 52150854950

This docs-only evidence child is based on corrected PR28 head `a24bb3e95d148997979fb1c16f7f5125d4c09634`. PR28 remains an unmerged draft at that exact head. No scoring modules, workflow, defaults or official ranking changed.

[Corrected successful run](https://github.com/111ignore6/marketworld/actions/runs/52150854950) (two green jobs). Literal downloaded ZIPs and exact extracted `research.json` bytes, including Windows CRLF, are retained alongside verification metadata. Use `git show <ref>:<path>` to inspect the exact stored blob if a checkout normalizes line endings. Both ZIP SHA-256 values matched GitHub artifact metadata; each contains exactly one `research.json` and passed ZIP CRC validation. Manifest records the inner byte count, SHA-256, CRC32, Git blob and input commitments.

| Arm | Actions | Trades | Formal periods | Book return | Executable return | Actual cash (minor) | Executable settlement (minor) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Legacy normal42 | 56,355 | 7,898 | 180 | 0.041964% | 0.038825% | 98,521,764 | 100,038,825 |
| Combined supply43 | 60,827 | 11,693 | 180 | 0.010005% | 0.007154% | 98,720,921 | 100,007,154 |

Each arm is a full 20-firm/100-background world with 120 continuous history days and 180 actual decision windows. Both reports verify identical terminal equity and revision at duplicate settlement tick 301. Three held positions per arm were fully executable, with zero residual marked value. Combined has an independently generated second full world with identical ordered action/fill digest, state, historical/public provenance and settlement. It is behavioral reproducibility, not unique binary origin or an externally signed result. No leaderboard eligibility.

Legacy actual-evidence tests: **15 passed** (18.14 s). Combined focused tests: 10 passed, 5 skipped because legacy-only input tests do not apply to this arm; the complete actual combined world and fresh reproduction passed.

[Original run 52150322724](https://github.com/111ignore6/marketworld/actions/runs/52150322724) remains visible: both actual score reports were produced, combined job passed, legacy job failed in teardown (WinError 32 attempting to delete deliberately corrupted temporary SQLite fixture; write connection not explicitly closed). The corrected commit closes that test connection with `contextlib.closing`; all corruption rejection assertions, scoring code and thresholds unchanged. No silent retry or gate reduction.

These archives contain workflow-emitted research reports, not the proprietary/private raw sealed DBs. The recorded input-file digests were verified within the actual native run; this archival step verified outer and inner artifact bytes and consistency of report provenance, but did not independently reopen those unretained DBs. Do not present this as a formal scientific ranking or proof of economic calibration.
