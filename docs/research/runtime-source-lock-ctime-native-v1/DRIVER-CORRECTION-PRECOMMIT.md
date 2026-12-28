# Native ctime regression driver-only correction (not launched)

Preserve [actual original gate RED 52359038156](https://github.com/111ignore6/marketworld/actions/runs/52359038156), [actual Windows stat diagnosis 52359771650](https://github.com/111ignore6/marketworld/actions/runs/52359771650) and [targeted driver RED 52360879196](https://github.com/111ignore6/marketworld/actions/runs/52360879196); exact [focused RED archive](https://github.com/111ignore6/marketworld/commit/44ac2cf6218903fff9a919148b64ad24f49cfa10).

The latter reached corrected exact original retained ZIP SHA read and fresh ordinary file read, then stopped because deliberately assigning an earlier mtime to an unrelated new file did NOT recreate the observed Windows stat anomaly. That was an unjustified test-fixture expectation; no later guard checks ran. The prior driver did not emit `actual_diff` before the failure; it is unknown whether the transferred original ZIP copy itself retained the mismatch. Do not claim the old failure was re-created there. No MarketWorld runtime source change from the exact candidate Stage12 f6158007caf538964c08d5460d023205e730ce3a, no new market.

## Frozen inputs and exact driver-only correction

| Input | SHA256 |
|---|---|
| Old runtime module exact Stage11 b129c07f87c99feda8afdce7d12d71bd93e126a2 | 0f2b1acf24fd0e0d6585e37067179bfcd7a0507868719b751a6e826d060b46d8 |
| Corrected runtime module exact Stage12 f6158007caf538964c08d5460d023205e730ce3a | 72f305aacf16c6b63bcce0b49f6fe1d0c190e2203e24be8522fc63577b22503c |
| [Actual original stat diagnostic safe-stat.json, exact original CRLF bytes](https://github.com/111ignore6/marketworld/blob/7e2bff6d7addbdb24be85aaedc22c5f1eaf2bb02/docs/research/bound-runtime-windows-stat-native-proof/safe-stat.json) | 8c39767cd533639c70bc23ed668280661c1cccb6117fb2e85e78eea72d6dccbd |
| Actual retained original raw source.zip (4,655,790 bytes, actual original diagnostic source) | 9682244f4a170dfd1076894aa6064edb8c71aad7359278651e25afa0c5b029f5 |
| Only new standalone driver `check_runtime_source_ctime_v2.py` | b741d57c2c1be00938fa2a0907ce9fdcf840a3ba9541d55ce43359ea53e796c7 |

Exact raw Git blobs, don't use text pipeline that normalizes CRLF. Probe independently verifies original actual recorded old gate rejected, path/fd common fields and all same-source stamps stable, native original/reopened identity identical, only cross-domain ctime differs, and exact original archive byte digest. Next use actual byte-identical transported ZIP, re-read with old and corrected source and verify actual observed common metadata. If that transferred copy still differs in ctime, old must exactly reject and corrected must produce original SHA. If timestamps normalized during transfer, explicitly record old stable-copy success and no same-copy direct mismatch reproduction; cannot claim original physical metadata still present, even though prior recorded native counterexample + corrected same ZIP bytes are exact. Print safe measured prefix before independent meaningful guard checks. No unrelated new-file timestamp discrepancy is required. Ordinary fresh and stable file exact read, precise size and path/reparse guard, actual append/replace/mtime modification while open either denied or rejected by full same-source stamps, stable changed bytes distinguished by external hash; raw prior artifact never modified. Actual mutation attempt targets only disposable temporary fixture.

Exact external invocation (native CPython3.12.10 `-I -B`; preserve SHA checks; AST preflight exact script):

```text
python -I -B check_runtime_source_ctime_v2.py --original-source <old.py> --original-sha256 0f2b1acf24fd0e0d6585e37067179bfcd7a0507868719b751a6e826d060b46d8 --corrected-source <new.py> --corrected-sha256 72f305aacf16c6b63bcce0b49f6fe1d0c190e2203e24be8522fc63577b22503c --diagnostic-evidence <actual original safe-stat.json> --diagnostic-evidence-sha256 8c39767cd533639c70bc23ed668280661c1cccb6117fb2e85e78eea72d6dccbd --artifact <retained original source.zip> --artifact-sha256 9682244f4a170dfd1076894aa6064edb8c71aad7359278651e25afa0c5b029f5 --output <new safe evidence.json>
```

No source lock/package rebuild, no full market and no blind rerun. This precommit proposal must be reviewed before one targeted native driver launch. Local shell disconnected during AST attempt; no new runtime execution is claimed. Driver SHA computed over exact ASCII bytes using SHA256 checked against standard abc digest and previous independently Python-hashed old/new/probe source. Parent's native execution must AST-compile exact driver before launch. A verified original recorded anomaly and corrected transport-copy read with full guard tests would support the source-path correction; if copied metadata normalized, label scope accurately and do not claim direct native proof under identical mismatched metadata. Rebuilt native complete runtime source closure and actual integrated market remain separate gates.
