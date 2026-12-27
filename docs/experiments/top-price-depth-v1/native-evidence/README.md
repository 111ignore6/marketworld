# Native verification: research-only best-price depth v1

Evidence-only child of exact tested PR #26 commit `b4ec6eacabaeadf1e1fd2dc16f920e007889fd9e` (source tree `d26846e741cf62f44a120660976039e3ea91833e`). PR #26 remains on its tested commit; no workflow or feature changes are made by this evidence record.

- [PR #26](https://github.com/111ignore6/marketworld/pull/26)
- [Windows native workflow 52150172577](https://github.com/111ignore6/marketworld/actions/runs/52150172577), job 161259019780, terminal success.
- Native artifact 17992168230, retrieved via connector and downloaded; independent SHA-256 matched the GitHub artifact digest exactly. The raw archive `windows-artifact.zip` contains native JUnit XML and raw measurements.
- Native JUnit: **56 tests; 0 failures; 0 errors; 0 skipped**, 2.157 s. Windows Server 2025 (10.0.26100), Python 3.12.10.
- Linux: 56 targeted tests passed. See combined evidence archive `final-evidence.zip` for exact candidate patch, provenance, Linux JUnit, and verified native evidence.
- No default snapshot, wire, matching, durable fingerprint, or official score changes. Opt-in internal research query reports gross resting depth including own orders; it does not guarantee available liquidity or fillability during halts.

## Median aggregate query timings (microbench, 10,000 live orders)

| Engine | Linux singleton best | Windows singleton best | Linux all same price | Windows all same price |
|---|---:|---:|---:|---:|
| Original | 0.906 µs | 1.584 µs | 2.782 ms | 4.281 ms |
| Compact | 1.032 µs | 1.684 µs | 2.424 ms | 3.822 ms |

Local process-only query latency, not network performance or an SLA. No default snapshot overhead. Dense-level query requires measured consumer rate and possible caching before public API promotion.

See `SHA256SUMS.txt` for archive digests.
