# Optional delayed-paced product receipt contract (research only)

Three different things must not be conflated:

| evidence path | market windows | decision rounds | wall clock | application |
|---|---:|---:|---|---|
| PR48 exact 0f733372a13e5a8f9928a3791f6064f0738170a7 scripted product | 180 | 180 | synchronous fast-forward | immediate after each reply |
| PR35 exact f516b1805401a6e2ae4f43676f887b4afdbdd415 native | 720 | 180 | actual Windows 3600s | bounded synchronous 2s reply and apply in first market window |
| PR36 exact 12856c511896553a4860147eabcfa414067963e8 delayed pilot | 12 | 3 | actual Windows 60s | frozen origin, 12s reply, fixed +18s apply |
| proposed optional delayed-paced scripted exam | 720 | 180 | actual Windows 3600s | frozen origin, 12s reply, fixed +18s apply |

The last row is **not yet integrated or qualified**. Preserve legacy independent
native/source pacing and fast-forward/manual free simulator.

## Versioned contract

- 30 days, 24 market windows/day, 6 decision rounds/day. Market window
  m=1..720: zero-based day (m-1)//24, subwindow (m-1)%24, tick 120+m,
  start at (m-1)*5s, complete by m*5s. Origin for r=1..180 is m=4r-3;
  fixed application m=4r, at elapsed (r-1)*20+18s. Independent risk traces
  cover 721 market samples and 181 decision-close samples, not 180 ticks.
- Existing six-window scripted plan coordinates MUST NOT silently become
  24-window physical coordinates. Compile and freeze a new manifest:
  a release at decision r maps to origin market window 4r-3. For old
  zero-based calendar D5 completed, original tick156 becomes logical tick264
  (144 formal market windows and 36 decisions completed). D6/slot0 release
  r37 -> market window145, logical tick265. Any separately declared market
  subwindow stimulus is released on actual market tape; pending entrant
  receives only the next origin snapshot, never mid-window new information.
  Preserve causal physical action, publication lag and news/correction
  ordering and independent ledger verification. Do not duplicate previous
  six-window economic flows four times.
- Freeze trusted post-background origin snapshot and publish once. Scoped ticket
  commits version, edition, world+entrant, decision, origin market/tick/revision,
  snapshot SHA and fixed apply slot. No caller-selected timestamp or revision.
  Actual host monotonic relative nanoseconds record publication, validated
  receipt, apply start and finish. Entire 12s from actual publication must fit
  before apply minus .2s ingress margin; apply has 2s fixed reserve. Reject if
  fit fails; do not shorten the declared budget. Strict validated receive < deadline.
- During a pending/accepted round, every entrant-accessible route, streaming
  feed, and other process/file path must disclose no new information. Read-only
  origin retry is allowed, identical transport retry returns original receipt.
  Status only fixed schedule/remaining time and same receipt; no newer revision,
  quote, public release, fill, balance or cancellation information. Operator
  observer separate credential/OS identity. Actual ingress logs independently
  reconstruct all delivered snapshots. Hash equality here is not network
  sandbox or leakage prevention by itself.
- Exact received request intent is persisted before acknowledgment; actual
  matching at fixed apply uses original prices/quantities, no repricing. Submit
  never before application. Origin-valid cancel includes immutable order
  identity/generation; if later already closed or canceled it produces explicit
  no-op receipt, never cancels a replacement. Every action gets a receipt even
  on stale/no-op/rejection; actual durable action count and tick must agree
  with independent matching replay. Explicit received empty action list is a
  hold; missing/late or forged origin fails unscored. An early response at 2s
  gains no time/information advantage over a valid 11.999s response.
- Completion requires 720 distinct market windows, 180 actual intent receipts,
  no missing actions or earlier application, and final market tick840.
  Terminal tick841 allowed only as independently replayed unchanged duplicate
  revision/equity, never another trade. Formal clock ends at 3600s with only
  existing 50ms upper wake tolerance. Trusted terminal receipt hash,
  independent sealed ledger replay and actual delivery plus ACK strictly
  within5s required. Setup, replay and ACK tracked outside formal hour.

## Evidence and tests

[PR35 native actual run 52173306751](https://github.com/111ignore6/marketworld/actions/runs/52173306751)
artifact 18005010321, original ZIP SHA256
a7f33ec4e2b35ec292260f2d5533bf16607c2146b07eda3670b0a23a86955def.
The exact original 720 public window and 180 clock records are gzip-compressed
losslessly here. Full public-market-tape original SHA also independently matches
artifact commitment (720 rows, 14,400 instrument quotes). Source prior independent
replay indicates 169,640 durable actions, 31,902 trades, max actual start lag
1.7695ms, max actual response239.2187ms; 3765.6386s total including setup/replay.
It is synchronous2s, not delayed intent. Fixture test rechecks original clock
records and coverage; no full DB in this archive, no new independent replay claim.

[PR36 native actual run 52258425855](https://github.com/111ignore6/marketworld/actions/runs/52258425855)
three exact original ZIPs here; hashes in manifest. All native jobs success
(including expected late/invalid rejected arms). Success QPC actual
60.0000868s; 2138 durable background actions, only entrant action ticks4,4,8,
unchanged limit payload, explicit hold, stale generation no-op; slow actual
10.751733s vs quick0.1011533s applied respectively 18.0005793s and 38.0004451s,
both fixed slots and background updated while pending. Late and forged-origin
arms each 655 actual background actions and zero entrant actions; no official
completion and read-only recovery. Partial pilot has no live HTTP, no full
120-day traded history, no terminal ACK, no full-hour claim.

The delayed_pacing_contract.py module verifies full-only trusted normalized
receipt records, with actual tape/action/ingress/terminal provenance required
from caller. The test file checks separate previous original evidence and
**synthetic** full normalized gate cases. The synthetic test does not run 720
markets or certify host clock. Tamper tests expose 180-only trace, late reply,
forged ticket, early apply, repricing, extra information, missing receipt,
early/differing durable actions and invalid terminal/ACK/market lag.

Recommended engineering gates in order: (1) integrate PR35 fixed real720/180
clock with exact predeclared 24-window physical stimulus and independent
valuation; qualify native2s parity of installed entrypoint; (2) integrate
separate delayed snapshot/intent protocol, actual 2s/near12s, late/forged,
leak-negative and stale-cancel short cases on same plan and installed host;
(3) qualify actual complete native Windows hour with operator-attested
monotonic, protected entrant runner, independent full tape/ledger/causal
plan replay and terminal ACK; (4) paired complete worlds under identical
prospective edition/use and mounted isolated entrant identity. No new
leaderboard admission from current partial/legacy proof.
