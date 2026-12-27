# Native Windows 60-arm orthogonal qualification (2026-12-28 Beijing)

[Pinned research source 66a5d3e](https://github.com/111ignore6/marketworld/commit/66a5d3e6a0a897324e7e239c6f8d53fee346d50d), tree `42ba3d4afa1d98956d45a91928d28f64b62d4daf`, [Windows Actions run 52148730108](https://github.com/111ignore6/marketworld/actions/runs/52148730108). Focused gate, all fifteen factorial cells and aggregate completed successfully. Each cell had four actual separately executed 20-company/100-background-trader worlds with 120 continuous traded history days + 180 formal participant windows. All four arms independently recovered durability and reconciled actual fill/fee evidence; 15/15 paired exogenous observation and public projection hashes match. Zero failed, invalid or missing arms. 3,549,344 durable actions and 224,395 prehistory trades in total. Not a formal holdout or model leaderboard.

| Per-world mean | Legacy | Anchor only | Roles only | Both |
|---|---:|---:|---:|---:|
| Never-traded historical stocks | 8 | 12 | 0 | 0 |
| Initial eligible probe stocks | 8 | 0 | 0 | 0 |
| Actual completed positive probe round trips | 8 | 0 | 0 | 0 |
| Completed probe net cash, minor units | 780 | -8.7333 | 0 | 0 |
| Actual historical trades | 3062.3 | 2730.3 | 4587.3 | 4579.7 |
| Formal background fills-on-actions | 7290.4 | 4886.9 | 7065.9 | 7065.6 |
| Two-sided quote windows | 100% | 100% | 100% | 100% |
| Durable actions | 58,920.5 | 56,170.7 | 60,771.0 | 60,760.7 |
| Wall seconds | 45.15 | 42.50 | 46.70 | 46.61 |
| Database bytes | 3,518,464 | 3,331,413 | 3,727,906 | 3,725,995 |
| Peak sampled workspace bytes | 42,271,118 | 39,975,522 | 43,651,063 | 43,645,218 |
| Peak sampled RSS bytes | 93,722,761 | 91,709,440 | 93,680,435 | 93,824,068 |

Worst single arm: wall 60.778s, P95/P99 window delay 431.111/599.506ms, DB 3,756,032B (3.588 MiB), sampled RSS 95,744,000B (91.31 MiB), sampled workspace 44,042,807B (42.00 MiB). These are observed provider-runner figures, not guarantees for the user's machine or extreme-scale tests. Full cadence real-hour and 100/1000 are outside this experiment; no claim of new extreme-scale qualification. Peak storage and RSS were sampled, not theoretical maxima.

There were 120 positive legacy probe round trips in actual trading, but they are repeated within only three seed clusters; not 120 independent observations. The anchor-only arm had twelve later (transition shock) complete round trips across three seed cells, all losses, and poor historical coverage (12 of 20 never traded); roles-only and both eliminated the specific initial opportunities and repaired that coverage. Neither zero realized probe P&L nor two-sided quotes imply universal arbitrage immunity or adequate executable depth. No pooled effect computed before full coverage; the original aggregate includes all cell-level orthogonal effects. Joint repair remains research-only and separate from stable engineering branches and official scoring.

## Evidence verification

Downloaded all 16 native ZIPs via GitHub Actions, verified 16 published SHA256 digests, byte sizes and ZIP CRC; `artifact-manifest.json` retains IDs/names/digests. The exact commit was cloned locally and a *separate* checkout created with Git `core.autocrlf=true`, since the Windows workflow calculated raw SHA256 over its native CRLF file bytes. Verified each of the five native tool/manifest raw hashes equals CRLF checkout bytes of the exact Git blobs, then ran the **unmodified** exact-source `tools/maker_role_factorial_ci.py aggregate` on all 15 independently downloaded cell directories. Local LF source verification correctly rejected mismatched hashes; no gate was bypassed. In the clean CRLF checkout the raw result was complete_verified: 60 completed, 0 failed, 0 invalid, 0 missing, 15 paired; parsed local output exactly equaled the native aggregate JSON. Native aggregate inner SHA256 `24e902e694868406d1066ee0dec4ff2273703823a47065c7050042343e7912b9`.

`native-factorial-evidence.zip` preserves original outer GitHub ZIP bytes, independent aggregate JSON, native aggregate JSON and manifest. `SHA256SUMS.txt` pins archive and each contained input. These are sanitized artifacts; native workflow performed independent DB replay, this archive did not retain or independently rerun private raw databases. Source PR25 pinned and unchanged. Evidence-only branch does not promote research options or change official behavior.
