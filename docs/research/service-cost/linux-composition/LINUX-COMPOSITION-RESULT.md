# Local service-cost × market-policy interaction

Source-only research composition of independent PR27 and PR30 (including
PR25's anchor/role policies). Tested local tree 50c77ba3cccc1e0d31af6f30568e19accbc51293,
commit 2e444d56ff543efa8434174ff8bdfc4644725a81; exact patch archived, no executable
composition branch published. Subsequent local formatting-only guard error wrap
has tree e6f78540080909cd9d5ed4d630d24db3d63ca4eb; no policy changes.

Actual balanced 2×2 experiment: no-cost vs severe service-cost shock crossed
with canonical vs explicit three-policy market composition, normal V2 scenario,
20 firms/100 backgrounds, 120 continuous predecessor days +180 formal trading
decisions, same external buy-hold policy seed 7712 throughout. Seed 771236
reproduction and prospectively derived new seed 1509874774. All 8 complete,
independent generator+public-window hashes and independent durable database
replay match without changing database bytes. For each seed the macro ledgers
and public projection are exactly equal across market policies within each
cost arm; within each market policy the prehistory boundary is exactly equal
across cost arms. Cash is conserved; actual entrant fills in all arms. All
severe or composed arms reject official score; canonical normal is the
ordinary accepted comparator. No directional payoff requirements.

| Seed | Canonical no cost | Canonical severe | Improved no cost | Improved severe | Interaction |
|---|---:|---:|---:|---:|---:|
| 771236 | +2.6617% | -2.8483% | +1.6224% | -5.0231% | -1.1355 pp |
| 1509874774 | +2.9166% | -2.9861% | +1.6914% | -5.3593% | -1.1480 pp |

The return interaction is difference-in-differences:
(improved severe − improved no cost) − (canonical severe − canonical no cost).
In these two actual markets, the three market policies strengthen severe cost
transmission by ~1.14 percentage points compared with legacy and reduce the
upward no-cost buy-hold drift. Drawdown interactions are +1.3819 and +1.5484 pp;
background fill-on-action interactions +70 and +62, entrant fill interaction
0 in each seed. This is economic-engine evidence, not an independently
calibrated market effect, and does not establish which of three bundled
market policies causes the interaction; further factorial work is required.
No stochastic shock schedules were generalized or combined.

The separate exact PR27 corrected standalone Windows 12-arm qualification is
archived in the sibling native-windows evidence directory. Do not pool those
isolated results or these two Linux composition seed clusters into rankings.
