# MarketWorld — original product acceptance targets

This file restores the initial design and its subsequent Phase 4 / Phase 4.1
acceptance targets as separate, measurable gates. A passing storage benchmark
or a small product demo is not a substitute. No previous certification limit
is reduced here.

## Original V1 product defaults and Phase 4 minimum

| Area | Initial V1 design | Phase 4 minimum or subsequent refinement |
|---|---|---|
| Economic entities | 20 listed companies, 5 industries, composite and five industry indices | At least 12 companies, 50 background traders, real accounting and ordinary matching |
| Participant | 1,000,000 yuan initial capital, T+0, one-share lot, 5 bps fee | Same condition in each paired experimental world; no forced model/Harness architecture |
| Time | 120 historical trading days; 30 formal trading days in ~60 minutes; five-second intraday updates | 6 decision windows/day, 180 windows; fast-forward, ~360 s accelerated paced, and ~3600 s standard paced; 10/30/60 s budgeted decisions |
| Markets | Fundamental/expectation-driven actual order-book prices | 5 scenario families: normal, speculation, supply crisis, information noise, transition |
| Information | Company fundamentals, industry relationships, public reports/news at their actual availability time, hidden truth inaccessible | V3 history/query/visibility, delayed and conflicting information, no lookahead |
| Evaluation | Independent accounts with shared exogenous paired worlds; multiple metrics | 5 dimensions: economic return, risk, liquidity, cross-scenario robustness, operational reliability; optional composite only, never mandatory |
| Baselines | Transparent reference strategies | Cash, buy-and-hold, equal weight, random, momentum, mean reversion, fundamental; 5 families × 7 strategies × 5 paired seeds = 175; expand formal validation toward 20+ seeds/family |
| Resource | Ordinary local active workspace at most 1 GB; Windows portable, reproducible evidence | Measure durable one-million-action scale, process peak RSS, sampled disk-family peak, live/seal/replay throughput, latency, time, failure and recovery; do not weaken historical gates |
| UX | Professional financial research terminal | Run setup, agent onboarding, market view, live experiment control, results, multi-dimensional comparison, backup and audit |

## Additional stress profiles

These are engineering failure-discovery targets, not certified limits and not
changes to the original standard experiment:

| Profile | Companies | Funded background participants | Formal days | Windows |
|---|---:|---:|---:|---:|
| Phase 4 minimum | 12 | 50 | 30 | 180 |
| Standard | 20 | 100 | 30 | 180 |
| Pressure | 50 | 500 | 60 | 360 |
| Extreme | 100 | 1,000 | 60 | 360 |

Stress must report total durable actions (including cancellation/rejection), fills,
successful and failed trials, peak RSS, final files and peak sampled workspace,
p50/p95/p99 window time, CPU and durability commit time. Use the same seed,
durability, market rules and entrant policy when comparing engine changes.
An extreme profile's configuration does not prove a million actions have
occurred; count actual committed actions. Do not arbitrarily extend deadlines
for failed runs or discard failed trials. Distinguish engine throughput from
pacing, model inference, query, sealing and recovery. Apply fixed safety
budgets and retain evidence rather than allowing an unattended trial to
consume unlimited resources.

### Storage is an independent acceptance dimension

Keep the original ordinary-workspace guard and distinguish retained artifacts
from peak active storage. Report actual committed submissions and cancellations,
retained database and whole-workspace bytes, sampled SQLite sidecar and workspace
peaks, sampled RSS, and SQLite allocated versus reusable pages. Report
bytes per action only within the same workload and rules; it includes indexes,
checkpoints and allocation overhead, rather than measuring an individual event.
Measure cleanup/compaction and recovery independently; a smaller final file cannot
erase a runtime resource overrun, nor justify removing audit evidence.

Additional investigative targets for a *measured* million-action economic trial
are at most 256 MiB retained database and 512 MiB sampled active workspace, with
the existing 1 GiB workspace safety guard retained. These are ambitious research
targets, not achieved values or replacements for historical acceptance gates.
Report misses explicitly and retain failed trials. Do not certify one million
actions from extrapolating a smaller sample.

The first 50-company/500-background/360-window pressure trial (Linux,
supply_crisis, seed 42, group 64, before calibrated maker depth/public sentiment)
completed 313,455 submit/cancel actions and 40,981 fills counted on those actions,
with independently verified recovery. It took 760.11 seconds, retained
112,320,512 database bytes (107.12 MiB), and sampled a 217,435,623-byte workspace
peak (207.36 MiB) and 172,363,776-byte RSS peak (164.38 MiB). Only 11,653 out of
18,000 instrument-windows had both quotes. This is a single development trial,
not a Windows or final benchmark certification. Read-only SQLite inspection
found 23,118 of 27,422 pages reusable (84.3%, 94,691,328 bytes); free pages still
count toward retained physical size. A verified compaction experiment is
therefore warranted, separately from live peak and liquidity improvements.

The first 100-company/1000-background extreme Linux run was interrupted by
an execution-environment reset; no final report or retained raw ledger was
available, so it is not counted as a successful or deadline-failed trial.
The repeat on the unchanged 900-second and 1 GiB observed limits ran on
Windows CI ([run 52101622515](https://github.com/111ignore6/marketworld/actions/runs/52101622515)).
It failed on wall time at 902.349 seconds, after 342 of 360 decision windows.
Read-only SQLite quick-check passed and independently counted 603,976 committed
hot submit/cancel rows, matching the observed action totals, with 122,702
fills counted on actions. The partial database was 221,560,832 bytes,
sampled peak workspace 222,296,836 bytes (212.0 MiB), sampled peak RSS
255,778,816 bytes (243.9 MiB). No terminal seal/independent recovery or score
exists; million actions were not achieved. Matching/decisions were 901.37 s
wall and 866.09 s thread CPU; SQLite commit sync 41.97 s and transaction body
111.79 s are nested measurements, not additive. Runtime CPU is the leading
next investigation, not a storage-cap failure. [Exact public CI evidence](economic-extreme-windows-2026-12-27.json)
is retained; no deadline was raised after the failure.

The unchanged Windows repeat after verified short-workload background lookup
and checkpoint-size optimizations
([run 52105586659](https://github.com/111ignore6/marketworld/actions/runs/52105586659))
also **failed** the 900-second guard: 326/360 windows, 574,899 committed hot
submit/cancel rows, 901.411 seconds to the observed guard, 211,671,630-byte
sampled workspace peak and 250,978,304-byte sampled RSS. SQLite quick-check
passed, but no terminal seal/independent recovery or score exists. The shorter
exact-output CPU experiment did not reproduce an end-to-end throughput gain
across these two hosted Windows runs; commit sync also varied (41.97 to
85.13 seconds). Do not extrapolate the short experiment. Keep both measured
failures and investigate sustained matching/checkpoint costs.
[Repeat evidence](economic-extreme-optimized-windows-2026-12-27.json).

A subsequent sequential 30-window actual Linux diagnostic (same 100 firms,
1,000 background, engineering seed, finite cash participant and deterministic
fixture-only credentials) matched 46,466 actions, 7,594 fills, terminal
state/action digest and retained 17,125,376-byte database exactly. The
unprofiled wall time was 34.90 to 27.80 seconds and CPU time 27.59 to 20.46
seconds. This is a longer diagnostic than the initial six windows, but not a
formal score or evidence of complete Windows extreme success. See
[sustained diagnostic](economic-cpu-sustained-30-window-2026-12-27.json).

The subsequent native Windows grouped-checkpoint experiment
([52109725415](https://github.com/111ignore6/marketworld/actions/runs/52109725415))
passed six exact compressed-byte codec parity tests on CPython 3.12.10 /
python-zstandard 0.26.0 / native zstd 1.6.0 cext. Its reference arm hit the
unchanged 300-second screen guard at 51/60 windows (306.624s, 81,186 actual
submit/cancel actions, 14,018 fills counted on actions, peak RSS 101,285,888 B,
workspace 28,704,768 B). The grouped candidate arm was not dispatched after
that reference failure; this is not a paired performance result. Native
background wall latency varied widely relative to thread CPU, indicating host
durability/I/O variation needs separate treatment from observed codec gains.
The detailed [bounded native evidence](economic-grouped-native-screen-2026-12-27.json)
is retained unchanged. No default promotion or relaxed wall guard.

On a separate copy of that exact pressure database, bounded incremental
compaction reclaimed 94,806,016 bytes in 12 FULL-synchronous chunks in
1.361 seconds, leaving 17,514,496 bytes (16.70 MiB), zero free pages, and the
source file untouched. All table rows, schema, and sealed-block byte digests
were identical; SQLite integrity and foreign keys passed. An independent
65.206-second replay matched the original full state fingerprint, durable
business action counts, score and terminal executable liquidation. Compaction
alone sampled 109.53 MiB peak workspace and 48.07 MiB RSS; this does **not**
reduce the earlier 207.36 MiB live/sealing peak. The economic-trial path now
performs this bounded maintenance after a verified completed seal and before
independent scoring replay, with an explicit diagnostic option to retain
free pages. Interrupted maintenance is not a successful score.

The same 308 sealed blocks (615 nonempty frames, 53,743,214 uncompressed
bytes) were independently recompressed. Zstandard level 9 increased
compressed-frame bytes from 13,989,965 to 15,133,037 (+8.17%) with exact
decoded equality. A matched 32-block/63-frame subset took 4.514 seconds at
level 19 versus 0.134 seconds at level 9. This is a codec-only experiment,
not an end-to-end speedup; level 19 remains default pending paired trial
evidence, while level 9 is an explicit candidate.

One sequential, end-to-end paired Phase 4 Linux trial (12 firms/50 background,
180 windows, supply_crisis seed 42, maker depth 4, group 64, external execution
probe, both compacted) matched the complete replay fingerprint, action counts,
coverage, public projection, score and terminal liquidation across codecs:
18,861 actions in each arm. Level 19 retained 1,134,592 bytes, with 13,142,706
sampled peak workspace; level 9 retained 1,212,416 bytes (+6.86%), with
13,159,098 sampled peak workspace. Total times were 38.06 versus 25.43 seconds,
and seal/independent replay 11.73 versus 7.63 seconds. This is one pair on
shared development hardware, not a statistical performance claim. Keep the
historical default until repeatable Windows and multi-seed evidence.

The first packaged Windows standard acceptance
([run 52098901313](https://github.com/111ignore6/marketworld/actions/runs/52098901313),
commit `4cf38b7`) used 20 firms, 100 background accounts, 180 windows,
information_noise seed 42, maker depth 4, and a real external execution-probe
process. It completed 36,663 submit/cancel actions and 6,267 fills counted on
actions in 38.50 seconds, retained 13,275,136 database bytes (12.66 MiB), and
sampled a 25,285,973-byte workspace peak (24.11 MiB) and 75,988,992-byte RSS peak
(72.47 MiB). Recovery passed and all 179 entrant orders filled; both quotes
were present in 2,955/3,600 instrument-windows (82.08%). This validates a Windows
fast-forward procedure, not a calibrated liquid market, real LLM performance,
or the timed competition protocol.

## Current reconstruction

The Windows V14 Lab product entry points, continuous control service, durable
matching, backup/restore, read-only score replay, and local package lifecycle
were verified separately. They are the foundation, not the benchmark itself.
The shipped initial reference worlds had two instruments and one quote provider.

The new causal economic-world module creates operator-side company fundamentals
and delayed public projections, and a deterministic background market registers
real finite accounts using the shared V14 Lab order book. Background agents'
orders are not price overrides. The first Phase 4 fast-forward trial exercised
12 firms, 50 background accounts and all 180 windows; it independently recovered
the market state. Its 120-day prehistory is a public **reference valuation**
series, not actual historical OHLC trades. Economic coupling still uses an
industry supply proxy, not a complete physical/intercompany ledger. The new
separate terminal liquidation diagnostic uses only executable existing bid
depth, preserves residual assets, and does not invent full liquidation returns.

Remaining acceptance gates include multi-session traded history and continuous
market acceptance at original scale, full V3 query and
document interface, richer financial/event mechanisms, calibrated liquidity and
five regime behavior, wall-clock pacing and external deadline fairness, paired
multi-seed comparison, complete five-dimensional scores, real model entrants,
extreme load and recovery, and a genuine operator UI. The opt-in
[traded predecessor exchange](traded-prehistory-v1.md) now generates actual
matched historical OHLCV, independently audited. A separate
[continuous-v1 mode](economic-continuous-history-v1.md) now carries the same
exchange and accounts through 120 historical daily sessions into formal scoring
with no reset; small-world independently recovered evidence is retained,
but original-scale Windows acceptance and intraday historical cadence remain open. The
[seven comparator strategies](economic-baselines-v1.md) and 175-trial planning
manifest exist; seven separate small-world external strategy trials recovered,
not the full multi-seed matrix. The first low-depth sample could acquire only
3.18% terminal equity in inventory for a nominal 90% allocation strategy, and
only 1.61% of that inventory could be immediately liquidated. Calibrate actual
investability, not just quote presence. An explicit finite-stock
[notional liquidity profile](notional-liquidity-v1.md) caps genesis shares at
declared listed supply and has reproduced the equal-weight pair on recovered
source: 41.93% to 89.99% terminal exposure, 2.23% to 100% immediate executable
coverage, exact read-only trade and share conservation. It remains opt-in;
the active stock supply changes and the evidence is single-seed/single-scenario.
The [bounded paired dispatcher](economic-matrix-dispatch.md) admits at most 14
explicit arms per execution, independently reopens scores, and retains missing
and failed trials in the denominator. It exposes independent return, risk,
liquidity, operational reliability and cross-scenario robustness (the latter
remains null until every required scenario/seed pair is defined). The
[public information catalog](public-information-catalog-v1.md) now supports
authenticated causal read-only queries over a trial-hosted loopback service,
and [explicit timing modes](economic-timing-v1.md) preserve fixed monotonic
boundaries and fail closed on late external decisions. The full [360-second
Windows accelerated schedule](economic-paced-windows-2026-12-27.json) passed
all 180 original-scale windows with maximum 15 ms start lag and independent
recovery. The [direct local HTTP entrant](economic-http-entrant-v1.md) and
continuous history have passed a real Phase 4 CLI test, and the
[typed operator control](economic-control-v1.md) can supervise and reverify
formal-only scores without an arbitrary command. Public detailed
[financial statements](public-financial-statements-v1.md) reconcile exact
modeled values at the original release dates, not fabricated accounting fields.
Actual [original-scale Windows scoped acceptance](https://github.com/111ignore6/marketworld/actions/runs/52107325365)
passed 20 firms, 100 background actors, 120 continuous historical daily
sessions, 180 formal windows, separately launched HTTP equal-weight entrant,
and real public statement queries: 58,892 durable actions, 448 entrant
fills, 3,530,752 retained DB bytes, 42,326,226 sampled peak workspace bytes,
78.03 seconds, independent recovery; terminal exposure 89.98%, executable
fraction 100%. Full Windows regression is still separately required.

The [35-arm Windows continuous engineering pilot](economic-matrix-pilot-windows-2026-12-27.json)
actually completed all five scenario families × all seven strategies with
one seed and 5 firms/10 background actors; all 35 independently scored,
no failed, missing or invalid evidence; five dimensions produced without
ranking. It is not the 175-arm multi-seed formal comparison. A standalone
[finite material network](economic-network-v1.md) verifies inventory/transit
and cash conservation under supplier outages, but is not yet the financial
world used in official trial generation. Do not double-book the existing
input-cost proxy as network settlement.

Full 3600-second paced acceptance, multi-seed original-scale comparison,
full intraday update cadence, integrated physical supply-chain and richer
economic dynamics, end-to-end real model competition and operator UI remain
open. An operational local backend is not a formal benchmark release.

### Five-second market cadence development experiment

On the isolated five-second cadence implementation (not yet promoted to the
product default), a 20-firm/100-background, continuous-120-day history world
executed all 720 formal market windows and 180 separate entrant decisions,
including 180 actual entrant fills. An independently reconstructed public
quote tape matched every durable exchange boundary. Overall 166,298 durable
submit/cancel actions include the 22,326 predecessor actions; 840 released
public windows, 45,422 queryable records and 2,960 T+2 statements were retained.
DB 9,768,960 B, sampled workspace 123,956,409 B, RSS 161,472,512 B and
4,644,969 B public tape passed the 1 GiB resource limit. Whole execution and
independent replay took 306.95s with an injected simulated clock on Linux,
**not elapsed one-hour pacing**. The real fixed 3600-second native Windows
experiment is [52110849787](https://github.com/111ignore6/marketworld/actions/runs/52110849787).
The 180-window matrix remains a distinct six-window policy. See the
[public diagnostic](economic-intraday-standard-diagnostic-2026-12-27.json).

### Typed Windows operator host acceptance

The pinned source 96560b133c40cc2055beff8c114f0bfc8095dd58
[Windows packaged trial](https://github.com/111ignore6/marketworld/actions/runs/52111151545)
actually launched ControlServer.cmd, used the typed HTTP economic registration
and private loopback entrant session, rejected pause, independently verified
the formal result, and exited normally. The phase4 continuous 12/50 market
completed 31,545 durable actions (303 actual entrant fills), 1,776 T+2
statements, 182 formal equity samples at offset 120, 1,953,792 B database,
22,497,581 B sampled workspace and 94,007,296 B sampled RSS; worker wall
38.882s. [Public control acceptance](windows-portable-economic-control-2026-12-27.json).
The same scoped Windows package also passed original 20/100 and continuous
history tests. Full serial Windows quality is separate and must pass before
declaring complete regression acceptance.

### Incremental equity history: native bounded screen, not promotion

The native paired screen [52110937939](https://github.com/111ignore6/marketworld/actions/runs/52110937939)
used the same original 100/1000 fixture, strict 300s matching-stage and separate
300s evidence-stage limits for each arm, with no retry. The reference completed
60/60 and independently verified hot/sealed/genesis-replay evidence; the
equity-history candidate was stopped after 58/60 by the wall guard. Candidate
counts were 93,637 actual submit/cancel actions and 16,784 fills, identical
per-window counts to the reference first 58; there is **no complete paired
semantic recovery** claim. Native first-58 matching thread CPU sum fell
36.453→21.109s and checkpoint wall 22.893→7.901s; wall fell nowhere
(273.018→291.481s). Native reference 60-window commit sync 247.683s,
candidate incomplete 274.404s; the actual hosted runner was persistence-I/O
dominated. The candidate's wall guard was unchanged. Treat fewer full
durability sync calls through bounded larger background groups as a separate
experiment, not weaker durability or a modified prior experiment. [Raw public
screen summary](economic-equity-history-native-screen-2026-12-27.json).

### Original standard one-hour real-time schedule accepted

The pinned [actual Windows run 52106821217](https://github.com/111ignore6/marketworld/actions/runs/52106821217)
completed the original 20/100 world, 180 formal decision windows every 20
seconds, and external 10-second decision deadlines. Actual schedule observed
3600.000s, 180/180 completed, maximum start lag 0.016s, actual scheduled wait
3582.275s. Actual durable actions 36,467; entrant accepted/fills 179;
independent recovery verified. Whole wall 3611.119s included terminal work
and independent replay (10.063s). Database 2,236,416 B, sampled peak workspace
25,322,931 B, RSS 73,797,632 B. [Retained public evidence](economic-paced-standard-windows-2026-12-27.json).
This uses source 78d4452 and the original 180-window reference-history external
information probe, not the later continuous five-second mode or final model
holdout certification. Real 720-window paced validation remains separate.

### Original Phase 4.1 engineering coverage complete

The [native Windows five-scenario matrix](https://github.com/111ignore6/marketworld/actions/runs/52108878148)
committed one portable package/source, five paired engineering seeds per
scenario, seven baseline strategies, each independent 20/100 continuous
120-day predecessor exchange and 180 decision windows. All 175/175 trials were
actually scored after local independent database replays: zero failed, missing,
unscored or invalid. The five scenario shards and combined public aggregate
were separately downloaded and matched their outer digest, per-shard aggregate
digest, shared source/plan/package and disjoint 175 unique labels. [Full
public matrix](economic-phase41-matrix-windows-2026-12-27.json). Five independent
dimensions are available without a forced composite. Some strategies exhibit
similar scenario medians; the opt-in actual network-accounting model may
improve scenario differentiation and must receive its own committed tests.
This is engineering baseline coverage, not live-model or formal holdout ranking.

### Native compact encoder build and startup failure

The separate [native Rust run 52113803989](https://github.com/111ignore6/marketworld/actions/runs/52113803989)
built the optional compact-encoder wheel and passed the codec/locator tests.
Both actual original-size benchmark arms failed before matching (Python
OSError, Rust genesis SQLite OperationalError), with zero native compact
calls. [Retained startup failure](economic-native-compact-startup-failure-2026-12-27.json).
No end-to-end performance measured; a separate harness correction uses
short private workspaces, FULL/DELETE preflight and deterministic in-process
orders, retaining exact output/independent recovery and unchanged budget.

### Native encoder and full-durability grouping measured separately

The corrected [native Windows compact pair](https://github.com/111ignore6/marketworld/actions/runs/52114812643)
completed 58,441 actual actions per arm, 180 fills, and independent semantic
recovery. The 24 actual blocks (26,920 rows) produced identical 4,873,466
bytes. Native encoding wall was 0.087676s versus Python 0.192592s (2.20x);
seal/replay wall 15.393s versus 19.647s. Whole-run wall increased
168.241s to 177.659s, so the codec is a targeted optional experiment, not
a whole-engine speedup. [Evidence](economic-native-compact-success-2026-12-27.json).

The [100/1000 full-durability grouping screen](https://github.com/111ignore6/marketworld/actions/runs/52113454971)
completed both 60-window arms, 97,193 actions and 17,551 fills, with identical
35,205,120 B databases and strict semantic parity/recovery. Commits fell
2,082 to 755; matching wall 244.307s to 224.610s. Larger groups did not relax
FULL/DELETE. Combined 360-window and million-action acceptance remain open.
[Evidence](economic-large-groups-native-2026-12-27.json).

### Network accounting v2 and intraday integration

The [separate native v2 acceptance](https://github.com/111ignore6/marketworld/actions/runs/52113966181)
completed the 20/100 continuous supply-crisis world, 58,725 durable actions,
180 entrant fills, 2,960 statements and 150 accounting days. Money conservation
was exact and independent recovery passed. The separate actual packaged
12/50 control run recorded 31,729 actions, 282 fills and 1,776 statements,
and rejected private-ledger tampering. [Standard evidence](economic-network-v2-standard-windows-2026-12-27.json)
and [typed evidence](economic-network-v2-typed-windows-2026-12-27.json).
The unified optional v2 + 5-second tape test completed 720 tape windows and
180 external HTTP decisions on a deterministic injected clock, with independent
replay and exact accounting checks. It is not native real-hour evidence.
Existing v1 defaults and original 175-arm matrix remain unchanged.

### Original 360-window extreme completed; million-action target not yet met

The [combined native Windows run](https://github.com/111ignore6/marketworld/actions/runs/52115545457)
completed the original 100-company, 1,000-background, 360-window supply crisis
with external entrant, fixed 900s and 1 GiB RSS/workspace maximum. There were
637,253 actual durable submit/cancel actions and independent recovery;
all 359 scheduled automatic checkpoints and the terminal checkpoint committed,
with FULL/DELETE durability, no skip. Wall 512.446s; retained DB 38,252,544 B,
sampled peak workspace 453,893,886 B and RSS 208,109,568 B.
[Public evidence](economic-combined-extreme-native-2026-12-27.json).
This passes the original extreme workload, not the separate million-action
target. No extrapolation to one million is accepted. Independent replay
is approximately 251s total, so it is now a substantial optimization target.

### Native batch absence query proof, strictly component scope

The [Windows locator screen](https://github.com/111ignore6/marketworld/actions/runs/52115667521)
used a real sealed standard continuous source (58,441 durable submit/cancel
actions, independently recovered, unchanged after query). Across five rotated
repetitions of 4,096 actual negative queries, median reference Python wall
0.276244s, Python bulk 0.267670s and native Rust 0.058492s (4.72x versus
reference). 128 mixed queries were effectively unchanged, as exact positive
recovery still costs decode/lookup. All answers exactly matched and the real
native implementation was invoked. [Public evidence](economic-native-locator-2026-12-27.json).
Native locator remains opt-in; no complete-engine performance claim.

### Native optional portable build and integrated package scope

The [verified optional Rust portable run](https://github.com/111ignore6/marketworld/actions/runs/52117547203)
produced and exercised an isolated x64 embedded Python/ABI3 package, with
no system Python, Rust or Cargo on PATH. Native codec counters recorded
175 encode calls (78,886 rows) and 889 decode calls in an actual 20/100
continuous run of 58,441 actions and 180 entrant fills. It completed
in 51.942s with independently recovered 3,502,080 B DB, no checkpoint skip,
and all eight gates. Exact package SHA256
d3c3d3c2c565746984c31977bbc788c4e5748214de7e2c940e5e18eff28cb12a;
the embedded extension and retained wheel match their admission digests.
The old launchers remain byte-identical; the standard package stays Python.
The first Windows admission check led to a raw ZIP-name validation fix
(backslash and NUL normalization) before successful build.
[Public acceptance evidence](economic-native-portable-windows-2026-12-27.json).
This is the separate v1 native branch, not the unified product package.

The [unified product native scope](https://github.com/111ignore6/marketworld/actions/runs/52116983914)
passed all six acceptance reports at exact source e3625e1: reference and
continuous v1, actual v1 typed packaged operator, two original-size matrix
arms, network-accounting v2 standard and v2 typed packaged operator (including
tamper rejection). Exact default package source parity verified across all
224 shipped Python source files. [Scope evidence index and artifact digests](economic-unified-portable-scope-2026-12-27.json).
Full regression and real-hour five-second tape acceptance are separate gates.

### Original 720-quote real-hour acceptance passed

The [actual native Windows intraday trial](https://github.com/111ignore6/marketworld/actions/runs/52110849787)
completed 720 market windows every five seconds and 180 real external
decisions every twenty seconds, within a two-second decision deadline.
Observed formal timing was 3600.000s, maximum start lag 16ms; 166,298 actual
durable submit/cancel operations and 180 entrant fills; 2,960 statements.
Independent recovery passed; retained DB 9,768,960 B, sampled peak RSS
139,902,976 B and workspace 123,983,925 B. Whole wall 3691.198s includes
setup, terminal finalization and independent sealing/replay. No injected clock.
[Public evidence](economic-intraday-real3600-windows-2026-12-27.json).
This exact earlier v1 intraday source proves the specified real-hour schedule,
not every v2 combination or every live operator UI polling workload.

The unified source separately integrates the opt-in experimental equity
checkpoint layout and bounded larger background groups for explicitly
admitted v1 fast-forward reference-history experiments only. All existing
default v1/v2/continuous/5-second modes and original engineering matrix
settings remain unchanged; ordinary matrix verification rejects lab layouts
even if report labels are stripped. The next native product-branch extreme
workflow reruns the exact 360-window gate with unchanged caps.

The integrated product [six-shard Windows full quality run](https://github.com/111ignore6/marketworld/actions/runs/52116983917)
passed five shards and the independent package gate, including isolated
typed worker and HTTP entrant deadlines; one failure remained in shard 1
(actual live-market worker did not publish the first three quote cohorts
within 110s or exited before doing so). Do not claim full quality passed.
The next seven-way exact inventory preserves every test and the same
110s deadline, isolates that real worker on a fresh runner, and records
bounded sanitized failure evidence. A fresh-run pass is not a guarantee
of insensitivity to host contention; native full coverage remains required.

### Unified source extreme accepted, extended million deadline failed

The [native integrated 360-window extreme](https://github.com/111ignore6/marketworld/actions/runs/52118858767)
completed 637,253 actual actions, all strict recovery and checkpoint gates,
in 364.723s. DB remained 38,252,544 B, peak workspace 453,902,590 B and
RSS 210,870,272 B. Sealing/independent replay was 187.383s.
[Verified evidence](economic-combined-extreme-integrated-2026-12-27.json).
The previous 512s result is a different hosted runner/time; not a controlled
speed comparison.

The separate [600-window million-action experiment](https://github.com/111ignore6/marketworld/actions/runs/52117773458)
failed its fixed budget; the 960s outer guard killed the unfinished recovery.
The last log reports 600 consecutive completed matching windows; SQLite
read-only quick_check passed, sealed prefix and committed head were both
1,088,918, hot submit/cancel rows zero, DB 64,544,768 B. This sequence count
includes non-action events and is not proof of one million actions. There
was no completed independently verified report or score.
[Failure evidence](economic-extended-million-timeout-2026-12-27.json).
Retain unchanged 900s inner/960s outer/1GiB bounds; subsequent efforts must
reduce genuine verified recovery cost rather than skip checks.

The next native scope at da4582 failed active economic artifact collection
during the actual typed ControlServer session (previous scoped build had
passed); the new stable-file diagnostic active manifest addresses races
with mutable SQLite/temporary files while terminal collection remains strict.
New package acceptance must exercise the actual EconomicStart.cmd
standalone quickstart in addition to the existing scoped gates.

### Seven-shard full native quality certification of da4582

The [native full quality run](https://github.com/111ignore6/marketworld/actions/runs/52118858740)
passed all seven exact-inventory shards and the installed/portable package
quality gate. 1,777 unique test outcomes (1,727 passed, 50 explicit skips,
zero failures or omissions); all seven original artifact ZIPs were separately
retrieved, SHA256/CRC checked and reconciled against the same inventory and
runtime identity using the independent verifier. The real live operator
polling test retained the 110s guard and passed. [Evidence index](economic-unified-quality-da4582-2026-12-27.json).
The separate economic-world packaged scope still failed at active manifest
collection; the subsequent package build must revalidate the fix. Full
regression is not equivalent to every operational acceptance gate.

### Native verified-count fusion paired on actual sealed market evidence

The [native ABBA paired restore/count run](https://github.com/111ignore6/marketworld/actions/runs/52119637265)
created one actual 100/1000, 120-window sealed running prefix with 204,755
durable submit/cancel operations, 204,629 accepted and 39,750 fills. Four
independent read-only arms reference/fused/fused/reference all passed exact
source, state, actor counts, head sequence, sample count and live comparison.
Median restore plus count wall 19.546s → 15.577s (-20.3%), CPU
19.453s → 15.523s, count component 3.884s → 0.000297s. Sampled peak RSS
approximately 109MB in both. All four arms reused the exact same raw source
SHA256 and full independent catalog/hash/locator/state recovery. No formal
score for the running prefix and no complete million-run claim.
[Public evidence](economic-native-verified-count-pair-2026-12-27.json).
Opt-in fusion is used in the separate fixed 600-window retry, with atomic
intermediate phase and actual-count diagnostics and unchanged final gates.

### Unified packaged scope and optional native codec both passed

The [unified native Windows packaged scope](https://github.com/111ignore6/marketworld/actions/runs/52120622332)
at 6c1008 passed all seven actual reports: original v1 reference, continuous
v1, actual typed host, bounded two-arm matrix, v2 standard, v2 typed host,
and actual new `EconomicStart.cmd` with only the embedded runtime and a
space/non-ASCII data path. Quickstart completed 58,441 durable actions and
180 entrant fills in 27.315s, with independent recovery. Both typed host
runs passed the active stable-artifact collection and terminal checks.
The exact package SHA256 and all 226 shipped Python source files were
independently checked, including the new launcher source.
[Scope evidence](economic-unified-scope-6c1008-2026-12-27.json).

The [same unified source native optional package](https://github.com/111ignore6/marketworld/actions/runs/52120622270)
built one locked x64 abi3 wheel and tested actual v1 and v2 continuous
20/100 worlds on separate Windows jobs; both performed 175 native
encodes and 889/891 native decodes, 58,441/58,616 actions and 180 fills.
Wall 24.014s/37.494s are individual runs, not paired throughput gains.
Both independently reopened their sealed native-created evidence using
the embedded default Python decoder and verified unchanged source,
including v2 accounting ledger checks. The ordinary package and old/new
ordinary launchers remain Python by default. Exact optional package
SHA256 2393e4f8a48c32c189f19adc8d6eec4eb169dd164371201a800c6481287e1389,
all 226 Python paths/bytes, embedded extension and wheel hashes verified.
[Native v1](economic-unified-native-v1-windows-2026-12-27.json) and
[native v2](economic-unified-native-v2-windows-2026-12-27.json) evidence.
The latest full inventory and million-action gates remain separate.

The [current 6c1008 native full extreme rerun](https://github.com/111ignore6/marketworld/actions/runs/52120622348)
again completed all eight gates, 637,253 durable operations, all 359
automatic checkpoints plus terminal, exact 38,252,544 B final DB.
Observed wall 274.533s (seal/independent replay 134.893s), sampled peak
workspace 453,897,982 B and RSS 221,224,960 B. This is a third
independently hosted fixed workload success, not a controlled 512→274s
speedup claim; host I/O and CPU conditions varied.
[Public evidence](economic-combined-extreme-6c1008-2026-12-27.json).

### One million actual durable operations verified in the fixed budget

The [native Windows 600-window fused-count experiment](https://github.com/111ignore6/marketworld/actions/runs/52120420704)
passed every one of its ten strict gates: 100 companies, 1,000 background
traders, 600/600 windows, 1,086,713 actual durable submit/cancel operations
(646,315 background submissions + 439,806 background cancellations +
592 actual external entrant actions), 190,787 fills counted on actions,
599/599 automatic checkpoints plus terminal, FULL/DELETE durability,
complete independent state and score recovery. Run wall 750.653s within
900s and outer751.454s, DB64,536,576 B (61.55 MiB), peak RSS306,757,632 B
(292.55 MiB), sampled peak workspace777,087,826 B (741.09 MiB), peak
SQLite sidecar378,039,416 B (360.53 MiB). Independent recovery matched all
counts and state; this is not extrapolation. The hard one-GiB safety and
256-MiB retained DB research targets passed, but **the separate 512-MiB
sampled active workspace research target remains unmet**. The prior 960s
failure is retained. Actual phase milestones recorded the preseal count,
sealing, verified compaction, and final read-only replay.
[Public acceptance](economic-extended-million-fused-success-2026-12-27.json)
and [phase evidence](economic-extended-million-fused-phases-2026-12-27.json).
Candidate remains a distinct opt-in branch pending product integration;
no blanket whole-engine speed or final frontend certification.

The 6c1008 scope, optional native and dedicated matrix jobs passed, but
the separate full seven-shard quality run had one real test failure:
shared shard 2's small supervised matrix group exceeded its unchanged
180-second outer guard (450 passed/14 skipped/1 failure in that shard).
The next exact eight-partition gate isolates that actual test on a fresh
runner, retaining both the 180-second and per-arm limits, adding sanitized
diagnostic evidence and cancellation before failure. Every collected test
must still be accounted for. This is not deletion or a guarantee of
host-independent performance; earlier successful full coverage remains
valid for the earlier exact source only.

### Recurring strict typed-worker deadline: measured durability I/O bottleneck

The [exact integrated eight-shard Windows run](https://github.com/111ignore6/marketworld/actions/runs/52123059027)
isolated the real phase4 continuous cash typed worker on shard 4. It still
failed the unchanged 180s guard after 139/180 formal windows, wall183.094s.
Structured measured stages: 2,329 SQLite FULL/DELETE commit sync operations
spent 170.025s wall but only 2.031s CPU; main matching/decisions thread CPU
8.469s. Thus a fresh runner alone does not remove the failure and targeted
CPU codecs are not the leading bottleneck for this small workload on this
host. Keep the failure and the original limits.
[Sanitized exact timing/resource evidence](economic-control-typed-durability-timeout-2026-12-27.json).
Investigate reducing commit counts via already allowed larger *bounded
background groups*, with exact business/receipt/state/checkpoint parity and
unchanged FULL durability, not weakening sync or the deadline. Preserve
explicit existing configurations, committed baseline plans and idempotency
of earlier registered requests. Do not infer that a larger group is safe
solely from an unrelated workload.

### Separate immutable-source copy-seal proof and current packaged scope

The [native Windows immutable-source copy-seal pair](https://github.com/111ignore6/marketworld/actions/runs/52123296672)
generated an actual completed 100/1000 market with 120 windows, terminal
tick121, 204,755 verified operations and 39,750 fills. Independent
in-place versus copy-seal output blocks, locator, metadata, journal and
state were identical, output DB both12,603,392 B; all14 gates passed.
The sampled arm workspace including its input and sidecars measured
142,816,096 B → 87,056,384 B (-39.0%); sidecar69,865,840 B →34,304 B;
wall52.815s →44.349s in this single same-input pair. Copy retained its
immutable original74,452,992 B input and new output: final total87,056,384 B,
not a 12,603,392 B total-retained claim. The separate master and whole
diagnostic workspace were also measured. [Public proof](economic-native-terminal-copy-seal-pair-2026-12-27.json).
This is promising storage-peak evidence, not a 512MiB claim at one million.
No destructive publication or replacement of the original.
The unrelated [registration projection native pair](https://github.com/111ignore6/marketworld/actions/runs/52121862295)
failed at fixture creation after117/120 windows, 420s limit; no paired arms
ran. [Proof](economic-native-journal-projection-fixture-failure-2026-12-27.json).
Any shorter fixture is a distinct experiment with unchanged guards.

At exact integrated 879d536 the [seven native scope tests](https://github.com/111ignore6/marketworld/actions/runs/52123059170)
and [both optional native model packages](https://github.com/111ignore6/marketworld/actions/runs/52123059026)
again passed. All 226 Python source paths/bytes in each package and the
native wheel and extension hashes were checked, and both native worlds
were independently reopened through the default Python reader.
[Verified package/report index](economic-unified-scope-879d536-2026-12-27.json).
Full quality remains a separate gate; the isolated typed cash deadline
failure must not be hidden by this packaged scope.

### Fourth original extreme acceptance and bounded journal projection proof

The [879d536 current native original 360-window extreme](https://github.com/111ignore6/marketworld/actions/runs/52123059029)
completed all eight gates, 637,253 actual durable operations, independently
recovered, 359 automatic plus terminal checkpoints, FULL/DELETE, 361.303s
wall, DB38,248,448 B, sampled peak workspace453,902,590 B/RSS219,422,720 B.
[Exact public evidence](economic-combined-extreme-879d536-2026-12-27.json).
This fourth success is not a controlled comparison of earlier hosted times.

The distinct [native 60-window journal projection ABBA](https://github.com/111ignore6/marketworld/actions/runs/52123620490)
generated a real same-source 100/1000 fixture with 97,193 actions,
17,551 fills and 18,552 journal entries. All four independent arms
matched complete state/count/journal and unchanged source; 20 strict
checks passed, complete hash verification retained. Median restore+count
13.521s → 11.215s (-17.1%); journal-source apply 5.203s → 2.866s (-44.9%),
hash verification 5.601s → 5.631s essentially unchanged. This is a real
shorter fixture under the same fixed 420/180/1GiB guards; the distinct
120-window fixture previously timed out and remains failed. Both arms
used identical verified-count fusion; only early registration projection
differed. [Public evidence](economic-native-journal-projection-short60-2026-12-27.json).
No formal score or million-scale speed claim.

### Integrated million repeat exceeded the unchanged deadline

The [879d536 integrated native 600-window repeat](https://github.com/111ignore6/marketworld/actions/runs/52123059042)
matched every one of 600 windows, all 1,086,713 actual execution receipts,
190,787 fills, 599 automatic checkpoints and terminal checkpoint. Sealing
and compaction completed; independent replay matched at941.385s. The
actual final budget check correctly refused publication/score because
941.386s exceeded 900s. This is a **failed** run, even though its intermediate
phase evidence showed matching recovery. Final direct DB quick-check
passed with sealed head1,088,918 and zero hot rows; no complete accepted
million report. [Public failure and phase evidence](economic-integrated-million-budget-failure-879d536-2026-12-27.json).
The earlier separate actual750.653s pass remains valid, with different
host conditions. This failure's nested sampled sync wall148.368s and
full seal/replay399.273s are actionable, not reasons to loosen the cap.

The now native-paired journal registration projection is integrated only
inside explicitly selected V1 reference/equity-lab verified-count recovery;
normal V1/V2, continuous, writers, matrix and control remain unchanged.
This removes redundant journal registration source scanning while retaining
complete later hash/locator/roster/semantic verification. See native short60
proof above. New typed registrations additionally use versioned bounded
group64 defaults with the same exact wire/receipt/state in native pair
and explicit old values/idempotent fingerprints preserved.

### One million actual operations and 512 MiB peak target passed together

The [native Windows immutable-source 600-window experiment](https://github.com/111ignore6/marketworld/actions/runs/52124601942)
passed all12 hard and integrity checks in one actual run: 100 companies,
1,000 background traders, 600/600 formal windows, 1,086,713 actual durable
submit/cancel operations, 190,787 fills counted on actions (592 entrant),
599/599 automatic checkpoints and terminal, FULL/DELETE, no score until
complete independent candidate recovery. Trial wall802.983s and
outer803.845s within the unchanged 900/960s caps. The separately sampled
outer RSS peak310,849,536 B (296.45 MiB), **total peak workspace463,606,410 B
(442.13 MiB) ≤512 MiB**, peak sidecars4,185,760 B (3.99 MiB); no resource
monitor violation. The original authoritative DB remains byte-unchanged
and retained at398,598,144 B (380.13 MiB); compact candidate64,540,672 B
(61.55 MiB) plus original and reports total463,606,410 B (442.13 MiB).
No destructive replacement or omitted source bytes. Exact locator identities
1,086,713 and sealed fills190,787, original metadata/blocks, independently
matched state and journal. The earlier fused in-place actual run peaked
741.09 MiB; this distinct native copy-seal experiment satisfies both the
hard deadline and the more aggressive storage target. Different hosted
runners are not a controlled timing comparison.
[Public acceptance evidence](economic-extended-million-copy-success-2026-12-27.json)
and [actual phase milestones](economic-extended-million-copy-phases-2026-12-27.json).
Optional product integration pending; original safe default remains intact,
and the larger retained source plus compact candidate must continue to be
accounted for until an explicitly designed, separately approved safe
retention mechanism exists.

### Unified source repeated the actual million-operation hard gate

At exact integrated 9265f13 the [native 600-window repeat](https://github.com/111ignore6/marketworld/actions/runs/52125400502)
passed all ten independent correctness/recovery/score/compaction and fixed
resource gates: 1,086,713 durable operations, 600 windows, 632.825s, final
DB64,532,480 B, sampled peak workspace777,093,393 B (741.10 MiB), RSS
310,145,024 B, 599 automatic checkpoints plus terminal. Ordinary in-place
sealing does not meet the separate 512-MiB research goal; see successful
copy-seal branch evidence for that. The earlier integrated 941s deadline
failure remains recorded. [Exact public evidence](economic-integrated-million-success-9265f13-2026-12-27.json).
The [same source original 360-window native extreme](https://github.com/111ignore6/marketworld/actions/runs/52125400380)
also passed all eight strict gates: 637,253 actions, 536.965s,
38,256,640 B final DB, peak453,894,382 B workspace, all359+terminal and
independent recovery. [Evidence](economic-combined-extreme-9265f13-2026-12-27.json).

At 9265f13 actual typed 64-group dedicated cash test, live/HTTP dedicated
and matrix real groups passed. Two full-inventory regression failures
were caused by new versioned default 64 not propagated to the checked JSON
OpenAPI snapshot (generated TypeScript already used64) and the actual
V2+intraday integration fixture creating a direct trial with the old
implicit group16 rather than its typed resolved settings. The worker
and independent audit correctly rejected that mismatched result. The
fix synchronizes the JSON snapshot with the live schema (explicitly
trigger full quality when that snapshot changes) and uses the typed
resolved group in the real fixture while preserving the report group
check and actual replay/tamper assertion. Actual local fixture and
exact schema tests passed. This is not a relaxation of any gate; fresh
complete Windows quality is still required for the fixed source.
