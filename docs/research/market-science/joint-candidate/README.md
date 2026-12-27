# Joint depth, corrected scoring and bounded-willingness candidate

**Review only; not published or promoted.** The exact independent heads PR30 (2e1c5f0), PR26 (b4ec6eac) and PR28 (a24bb3e, including both scoring commits) are all ancestors of local octopus merge 7a42470b. Common ancestor PR25 is 66a5d3e. The merged simulator tree d1dcf20237e930bffdaffbd4055e5507270ca2fe exactly matches the independently cherry-picked tree. Existing market, depth query and scoring defaults remain unchanged. The old direct and combined research verifier now explicitly rejects bounded willingness in either main or predecessor report. Missing willingness remains historical unbounded only. The separate joint research verifier is opt-in and cannot rank.

## Independent actual source qualification

Both predeclared 20/100, 120 historical sessions + 180 formal decisions profiles ran combined anchor/role policies with unbounded and bounded willingness, independently regenerating each full world in a new directory (eight completed actual worlds). The original and fresh ordered durable action/trade tape SHA-256, exact state, legacy score, complete corrected score/settlement evidence, and exact released public window and historical bars matched within every arm. The two arms in each profile share the same exogenous public projection. Read-only audit verified committed hash chain and nonmutation. There is no external signature, unique binary attestation or official ranking. The legacy pipeline separately regenerated normal seed42 and matched the previous PR28 archived fingerprint and both metric dictionaries exactly; all seven actual legacy durable tests passed.

| Context | Combined unbounded | Combined bounded |
|---|---:|---:|
| Normal seed42, total durable trades | 11,378 | 11,378 |
| Normal, actual entrant fills | 6 | 6 |
| Normal, marked return | 0.020653% | 0.020653% |
| Normal, full liquidation return | 0.017495% | 0.017495% |
| Normal, marked-inventory executable fraction | 100% | 100% |
| Supply crisis seed7, total durable trades | 14,556 | 14,490 |
| Supply crisis, actual entrant fills | 1,112 | 979 |
| Supply crisis, designated high-price sell fills | 186 | 0 |
| Supply crisis, designated sell net proceeds (minor units, **not profit**) | 5,965,769 | 0 |
| Supply crisis, marked return | 7.312104% | 0.035106% |
| Supply crisis, full liquidation return | unknown (null) | unknown (null) |
| Supply crisis, marked-inventory executable fraction | 18.2320% | 5.5509% |

Legacy metric period count is 181 (terminal settlement duplicate) and corrected diagnostic count is 180; total marked return is unchanged within the same exact state. Neither null full-liquidation outcome is converted into zero or an estimated profit.

## Adversarial exposure and bid-depth decomposition

The apparent large fall in mark-weighted executable fraction is not equivalent to a similarly large fall in executable share quantity. It involves both changed inventory exposure and extreme previous marks. The read-only third-party depth scan excludes own bids and halted instruments, uses terminal actual resting quantities, and verifies liquidity evaluation quantity against each held position. Cross-symbol share counts are descriptive and not a monetary aggregation.

| Metric (minor units unless shares/count) | Unbounded | Bounded |
|---|---:|---:|
| Actual gross buys | 5,267,386 | 5,551,632 |
| Actual buy fees | 2,183 | 2,299 |
| Actual gross sells (designated) | 5,968,680 | 0 |
| Actual sell fees | 2,911 | 0 |
| Actual settled cash | 100,696,200 | 94,446,069 |
| Held marked inventory | 6,615,904 | 5,589,037 |
| Marked equity (not executable) | 107,312,104 | 100,035,106 |
| Held symbols | 17 | 19 |
| Held shares (cross-symbol sum) | 1,812 | 2,093 |
| Executable shares at terminal third-party bids | 102 | 118 |
| Executable share fraction (unweighted) | 5.6291% | 5.6378% |
| Executable inventory valued at last mark (not proceeds) | 1,206,213 | 310,242 |
| Current bid gross proceeds (counterfactual) | 666,185 | 309,890 |
| Counterfactual fees | 320 | 136 |
| Current bid net proceeds (counterfactual) | 665,865 | 309,754 |
| Hypothetical partial-sale cash | 101,362,065 | 94,755,823 |
| Residual marked value (not cash) | 5,409,691 | 5,278,795 |
| Partial cash + residual mark sensitivity (not bound) | 106,771,756 | 100,034,618 |
| All-symbol third-party bid quantity | 144 | 124 |
| All-symbol third-party best-price quantity | 81 | 87 |

On the 17 commonly held symbols, the minimum common exposure amounts to 1,812 shares. Observed fillable quantity for that fixed exposure is **102 → 97**, whereas each arm's actual different inventory yields 102 → 118. Across all 20 symbols, five saw less total third-party bid depth, 15 equal, none greater. Best-price aggregate quantity nevertheless increased, demonstrating that top-price depth, full-book depth, actual holdings and mark-weighted coverage are distinct. The weighted coverage numerator dropped as extreme last-print marks normalized; its denominator also changed. No causal population claim follows from one paired seed; the negative depth result must remain visible, not trigger post hoc threshold tuning.

Exact source commitments/digests and actual fill evidence appear in `source-summary.json`; terminal exposures, settled cash decomposition and depth observations are in `adversarial-depth-decomposition.json`. No databases, private account credential, or raw tapes included.

## Proposed native qualification

`tools/joint_durable_research_manifest.json` fixes both known scenes/seeds, arms and settings; `.github/workflows/windows-market-joint-qualification.yml` is prepared for review on a separate, as-yet unpublished branch. Eight actual native Windows regenerated originals/fresh worlds plus legacy regression; any missing, failed, inconsistent or unknown arm blocks qualification. The source-observed 186 → 0 designated sell reproduction is an explicit test gate; no additional return or depth-improvement threshold, nor changes to PR25/26/28/30 or newer experiments. A native pass establishes engineering reproducibility, not model rank or justification to promote defaults.

### Corrected workflow ancestry (review only)

The later PR30 commit `5ebc0ad0c312e3901eee0f5511978a031f010a44` changes only native job sharding and preserves the failed run note. It leaves the willingness source, witness harness, manifest and all earlier policy behavior unchanged. The exact corrected PR30, PR26 and PR28 heads are merged into local candidate tree `4ed4bc46eddc639ea7f484f4374afeb38f735f3d`. The source experiment archived above predates this workflow/docs-only correction and is intentionally not relabeled as native or new execution.

The review workflow shards its required focused suites into independent jobs to avoid the observed PR30 monolithic timeout; zero assertions are removed. A separate required native historical run compares the whole corrected score, legacy score, state, historical durable counts and exact released public hashes with the existing PR28 artifact, then executes all seven real durable tests. Native actual joint producers record and verify the executing interpreter's Windows x64/CPython 3.12 identity, exact clean Git SHA/tree, manifest/harness digests and bytes of loaded engine, matching, storage and scoring modules against the checked-out files. The parent and child attestations must agree. Legacy and all four paired outcomes are required in aggregate; incomplete outcomes are not made successful. The prior source proof is archived on a docs-only branch.
