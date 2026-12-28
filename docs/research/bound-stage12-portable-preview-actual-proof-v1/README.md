# Stage12 Windows portable preview actual qualification (known engineering only)

Native Windows run [52377522105](https://github.com/111ignore6/marketworld/actions/runs/52377522105), activation 72fc691f28807c26476cf2f0ed0fe3b557a856fe. Exactly one actual run through the already retained 50,457,290-byte MarketWorld-Bound-Preview.zip SHA256 6dac13115fa52c590053c74535f7e7a69414dc44048f5771c7d4fab73414026a, same host/SDK/known public seed and profile as earlier exact B1, no behavior/threshold changes. Fresh unpacked native embedded runtime, reduced PATH, actual Doctor, native CMD quoting, and exact external preflight passed. Separate actual StartPreview.cmd and RunReference.cmd, owner-only ACL-checked session path announced; orchestrator never opened credential; handoff removed. Host, SDK, reference CMD, orchestrator and external verifier all exit 0. External v3 replays actual SDK trace and sealed durable ledger, not a host self-assertion.

Actual 720 market windows/180 decisions, 288 entrant actions accepted, 288 positive paid active fills (0 passive/rejected), actual fully-flat settled cash 102762856 minor units versus 100000000 initial, +2.762856%. Actual entrant fee 248106 / turnover496212104; full system paid fee1399971; remainder520/10000. Actual end ACK. Native host elapsed437.3496784s accelerated, sampled operator RSS214171648B, sampled root workspace91357876B, precompaction DB63684608B, independently verified sealed DB15818752B. No claim total machine/process-tree peaks or real-hour cadence.

Market-wide actual 14400 quote cells (720x20) all ordered two-sided; no halt/missing/lock/cross. 13978 traded cells, 25678 formal trades, 408900 shares, 1368504470 minor turnover. Median gross top posted bid7924.5/ask7769 shares vs FIFO heads5194/5169; median spread15.99bp. Gross resting depth includes own orders; not all executable. All 721 full hypothetical exits possible but not actual trades. Full quote mark MDD remains null: only83/721 supported quote points incl13 cash-only, held70/708. Thin best-level relative to position caused nonexclusive 519 held bid /437 held ask unsupported points, no stale/missing/cross/halt/own-top explanation; full exit hypothetical MDD0.228243% market grid and0.218102% decision grid, not realized. Physical target observed pre/post paid VWAP+45.25bp and reference+48.35bp; descriptive, no causal claim. No new formal rank, blind sample, system sandbox, live external model, real-hour or untested user PC claim. No raw credentials/DB/trace uploaded here.

Original safe artifact18083853295 SHA256 de844bcde3f4c0a19dc0e18865957091b76c5d4502c88afa75c26a65b8d1c2bf; independently downloaded exact published hash, ZIP CRC passed, all files individually checked. Original raw safe ZIP archived as base64 and exact member bytes read back from GitHub. Source lock, B0 raw map and SDK SHA match approved precommit; external verifier e6436e9c477b9e5aa83ee80107d122f3161f60c123e24b650a36f7fa3bc6722c, precommit51155f71dea3b5dd70cbc64a8bca33fce118d47dc60d17f9b1724895627d1f60. Current install-ready preview scope is local trusted same Windows owner, not malicious same-user isolation; do not expose listener beyond loopback. Package source evidence is separate from this actual result.

## Raw safe members

- safe-doctor-process.json: 54 bytes, SHA256 5bd8256dfc565769551583aba2656193222edb2ca4c7b31e83b98518eea3ba87
- safe-fresh-package-extract.json: 148 bytes, SHA256 b5be379a7b9720783cfb5aece6d1e093fa0d139f6df3a822b393625cc4873aa1
- safe-doctor-commitments.json: 2305 bytes, SHA256 c698f5a0c165ce319f0b0618aa93ed41554954d322a8d2809c780e7fa2f478be
- safe-doctor-owner-acl.json: 288 bytes, SHA256 d3ea5dea9a906087143747cc26f7f70442f33891186af8915f2a6fb0c7478dc9
- safe-external-preflight.json: 637 bytes, SHA256 195a2d244831ab928430868733011e8d83eb4dab2b46c41ff48f93e3228c1ca5
- cmd-preflight/safe-cmd-quote-preflight.json: 242 bytes, SHA256 3e446661a01d2fbd0519fd909827e7130d49ff7693ed88c91e8c581092205254
- actual-control/safe-actual-process.json: 749 bytes, SHA256 3e5bd2a8ccba95d094261ca568ef10bb4176db560c2f4c4be5b9aed51eb8afaa
- safe-orchestrator-exit.json: 132 bytes, SHA256 4e0cbb0eb6750f0d8a344cc851a50eb38bb00b3408d7e642cae3b6228e2c697f
- safe-actual-owner-acl.json: 288 bytes, SHA256 d3ea5dea9a906087143747cc26f7f70442f33891186af8915f2a6fb0c7478dc9
- safe-actual-preview-status.json: 183 bytes, SHA256 3f1f7fe2380ca67d0db3b179cbcb8277ece77fe7c947dd6a22a04436fa659b9d
- safe-verifier-process-exit.json: 137 bytes, SHA256 b357198f02d79913494cf9a7f0c8130c6b5a1eac381051759ca13df60554a031
- safe-independent-verifier-result.json: 39230 bytes, SHA256 ebb1fa7238a37c733c77feb8c0c37f6ed5255cae8a4a7e79df4f36a90cf628cd
