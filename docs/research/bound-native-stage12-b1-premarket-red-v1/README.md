# Exact B1 premarket RED; no market launched

Actual run [52365764889](https://github.com/111ignore6/marketworld/actions/runs/52365764889), workflow a9b26856acf6137a829c7679b59021542049bc00 exact reviewed inert content. Downloaded exact StageA bundle, clean offline native reinstall with full source gate, SDK/verifier and private deterministic regeneration all passed; required independent verifier preflight failed. Actual market and external replay steps SKIPPED (native job steps recorded). Thus no market/DB/SDK execution. No retry.

Exact native failure: independent verifier line155 checks `sha(b)==p[key] and b==canonical(parse(b))`, raises `operator-frozen-file-digest`. The exact authored committed source fixture `src/marketworld/scenarios/fixtures/exam_stimulus_known_demo.json` at host f6158007... has SHA2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5, 1264 bytes; verifier canonical compact sorted representation 1263 bytes; raw equals canonical plus one LF exactly, not verifier's no-LF form. This is at least a genuine per-file canonical contract incompatibility. No assertion other private files have identical format until independently checked. Do not strip bytes or change original fixture/source/market; original host commitment exact. Independent verifier owner to reconcile per-file wire formats with exact SHA checks.

Original safe artifact18079382152 SHA256 5367a20b83a7df5edf276c0e797ddea8cebe81e019fe33a2d48a04910fa83e83 independently downloaded and CRC checked. Exactly three safe-only members, byte-identical to B0:

- safe-private-commitments.json: c698f5a0c165ce319f0b0618aa93ed41554954d322a8d2809c780e7fa2f478be
- safe-source-admission.json: e7b5116cb65701fbd7b34511be7e70a15d3ad026b9b09e84e8303ca80468f22d
- safe-preimport.json: 5c22ce0e3cebae8a153eb40a8254592ef62fe16b8899fde8b6ce495968212558

No actual safe status, process exit, market report, trace or independent actual result. Original safe ZIP preserved as base64. Root review required before any first actual eligible workflow.

Exact safe failure excerpt:

```text
Traceback (most recent call last):
2026-12-28T19:11:50.7735829Z   File "D:\a\_temp\mw-bound-native-v1\precommit\docs/research/bound-native-stage12-b1-precommit-v1\verify_external_preflight.py", line 54, in <module>
2026-12-28T19:11:50.7736461Z     if __name__=="__main__":main()
2026-12-28T19:11:50.7736667Z                             ^^^^^^
2026-12-28T19:11:50.7737779Z   File "D:\a\_temp\mw-bound-native-v1\precommit\docs/research/bound-native-stage12-b1-precommit-v1\verify_external_preflight.py", line 48, in main
2026-12-28T19:11:50.7738720Z     actual,frozen=namespace["precommit"](args)
2026-12-28T19:11:50.7738945Z                   ^^^^^^^^^^^^^^^^^^^^^^^^^^^^
2026-12-28T19:11:50.7739424Z   File "D:\a\_temp\mw-bound-native-v1\verifier\tools\bound_external_verifier\verify_bound_external.py", line 155, in precommit
2026-12-28T19:11:50.7739929Z     check(sha(b)==p[key] and b==canonical(parse(b)), "operator-frozen-file-digest")
2026-12-28T19:11:50.7740429Z   File "D:\a\_temp\mw-bound-native-v1\verifier\tools\bound_external_verifier\verify_bound_external.py", line 44, in check
2026-12-28T19:11:50.7740819Z     raise Reject(stage)
2026-12-28T19:11:50.7741060Z _external_preflight_only.Reject: operator-frozen-file-digest
2026-12-28T19:11:50.8282435Z ##[error]Process completed with exit code 1.
```
