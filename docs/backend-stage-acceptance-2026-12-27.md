# Windows backend stage acceptance, 2026-12-27

The exact source of this backend-stage handoff is [fea78e1](https://github.com/111ignore6/marketworld/commit/fea78e1a5527e91d765b7df0ccc58b2a9d057894) (PR #23). All seven native Windows workflows succeeded. The eight recorded quality partitions have the same 1,924-item collection identity, cover each item exactly once, and report **1,873 passed, 51 skipped, zero failed**.

| Evidence | Measured result |
|---|---|
| [Quality](https://github.com/111ignore6/marketworld/actions/runs/52127918540) | 8/8 shards and ordinary package green |
| [Product scope](https://github.com/111ignore6/marketworld/actions/runs/52127918579) | All seven packaged acceptance scopes, including economic V1/V2, continuous prehistory, HTTP operator and matrix, quickstart |
| [Native matrix](https://github.com/111ignore6/marketworld/actions/runs/52127918564) | Native typed matrix group acceptance |
| [Original extreme](https://github.com/111ignore6/marketworld/actions/runs/52127918572) | 100 firms/1000 background, 360 windows, 637253 durable submit/cancel actions, 375.110s, DB 38256640 B, peak workspace 453910782 B |
| [Integrated ordinary million](https://github.com/111ignore6/marketworld/actions/runs/52127918596) | 600 windows, 1086713 real actions, 190787 fills, 688.802s, DB 64536576 B, workspace peak 777092855 B, all ten gates |
| [Integrated immutable-source million](https://github.com/111ignore6/marketworld/actions/runs/52127918543) | 600 windows, same 1086713 actions and 190787 fills, 596.305s, total observed workspace peak 463602593 B (442.1259 MiB), all twelve gates and 512 MiB target |
| [Optional Rust portable](https://github.com/111ignore6/marketworld/actions/runs/52127918555) | V1/V2 58441/58616 actions, 180 entrant fills each; 175 native encode calls, 889/891 decode calls; independent fresh Python recovery |

The immutable-source arm retained the original 398594048 B database and compact separate 64540672 B candidate, both included in the measured workspace. Outer monitor RSS 320909312 B, stage sampled RSS 345464832 B, outer peak SQLite sidecars 4169280 B. Both million arms retained FULL synchronous, DELETE journal mode, 599 automatic checkpoints plus terminal, matched state fingerprint, independent recovery/count/score and no gate relaxation. Timings are individual native runs on different hosted machines, not a controlled performance comparison.

Previously [real 3600s/720 market windows/180 entrant decisions](https://github.com/111ignore6/marketworld/actions/runs/52110849787) and [175/175 original-scale baseline matrix](https://github.com/111ignore6/marketworld/actions/runs/52108878148) were achieved on earlier exact commits, not rerun as part of this scope. The 175-arm matrix is engineering evidence, not a formal model or holdout benchmark ranking.

Both delivered portable ZIP inner SHA256 and CRCs verified, and every one of 227 Python sources matched this exact Git tree after line-ending normalization:

- Ordinary `MarketWorld.zip`: 20924487 B, SHA256 `7b55c8971ae0721640d73dd586875c72dd460fa4b76676378afcfa5c2760eedc`.
- Optional native `MarketWorld-native-x64.zip`: 21240345 B, SHA256 `377b5b5f27f8c31a5576af8e0646d2679464b165ac730aca091127fe7fe3797e`; wheel `8b999b3ac86e6985eb00ea7879591716e28675e4f15eebc0dad33e85d6ad0dbf` cp312-abi3-win_amd64, extension `74880a06c73cd460e0c3ec15ca503543f0c655f893a3f6cb6067cd37c30980f8`.

The next stage is the actual operator terminal and independent two-agent user experience acceptance. The prior engineering performance/size gates are not a substitute for interface quality or model discrimination. Native hosted Windows acceptance is not a test on the owner's physical Windows PC. No main merge or formal release is asserted.
