# Optional traded prehistory v1

`python -m marketworld.scenarios.economic_trial --output NEW_DIRECTORY --history-mode traded-v1`

Default remains reference-valuation history. The opt-in runs a separately
initialized V14 Lab predecessor exchange for the 120 negative days, one matching
session per day against that day's released reference marks. It uses the
same finite background account strategy implementation and fee rules as the
formal exchange, with a domain-isolated seed derived from the experiment seed.
No entrant, injected executions, account replenishment, or future windows.
Historical public snapshots are identical across all five scenarios for a fixed
seed and roster. No formal price, account, order, scoring, or clock state is
transferred. This is **not seamless listing continuity**: formal opening mark
remains the day-zero public valuation, and may differ from the last traded bar.

Retained operator evidence:
- `prehistory.sqlite3` (sealed V14, optional terminal compaction);
- `prehistory-manifest.json` (private seed, instruments, finite opening assets);
- `public-traded-history.json` (per day/symbol OHLC in price ticks, volume in
  shares, trade count; no trades means all four prices null and volume/count 0);
- `report.json` separates historical database bytes, action/fill counts, missing
  bars, wall seconds, recovered fingerprint and canonical public bar hash.

The first formal decision request adds `public_traded_history` and
`public_traded_history_basis` only when opted in. Reference history remains
separately labeled; no seed, order IDs, private counterparties or future data
are released. The actual traded OHLCV is reconstructed from durable
chronologically ordered matching records after independent recovery, not from
reference marks. The same observed resource budget includes both databases;
phase samples include `traded_prehistory`. Artifact and request size scale as
120 × company count, execution cost as 120 × background count plus matching and
durable replay overhead. No large-profile extrapolation is an acceptance result.

## Bounded Linux evidence

Seed 42, supply_crisis, 5 firms, 10 background accounts, legacy maker,
depth 1, group 16, zstd-19; 30 days / 180 formal windows. Cash baseline
paired with/without history. On isolated Linux, actual integrated regression:
- 3,196 historical submit/cancel actions, 187 fills; 187/600 bars traded,
  413 missing bars (explicit nulls, no forward fill). Low coverage is exposed,
  not hidden; this small roster is not a liquidity acceptance case.
- Historical sealed compacted DB 241,664 bytes, history build/recovery 3.882 s.
- Formal DB 331,776 bytes in both arms; identical formal fingerprint
  `8105ebb07ad20855534f9ff5e0ae8ee90cfc937bb8a6999339dc7adf36ca2540`,
  metrics and liquidation. 180 formal windows in both arms.
- Reference-only wall 6.541 s, with history 10.182 s. Sampled peak workspace
  3,578,506 / 3,931,433 bytes respectively. Sequential same-process measurements
  include allocator carryover and are not a hardware benchmark.
- Independent test aggregates every historical trade from retained ledger and
  matches every OHLCV field (including missing bars); checks fresh formal
  participant execution updates and no historical fills in scoring.

Windows, multi-session days, larger rosters, and continuous unbroken listing
history are still unverified/not implemented here.
