# Frozen Windows ctime correction probe: targeted RED

Actual no-market native [run 52360879196](https://github.com/111ignore6/marketworld/actions/runs/52360879196), job 161952238662, exact workflow ed13ae158744480b7ba6191897dcafe36777da5f; target corrected host f6158007caf538964c08d5460d023205e730ce3a. No retry. Old source raw ZIP reconstructed from exact Git tree, checked SHA256 9682244f4a170dfd1076894aa6064edb8c71aad7359278651e25afa0c5b029f5 before running; same old ZIP bytes as diagnosed previously. Old/new source raw SHA and probe SHA checked before launch, CPython3.12.10 isolated mode, no dependencies/market/DB.

The immutable probe reached line110, after the corrected source's direct exact retained ZIP hash check (line99 region) and fresh file read check had passed; this follows from code ordering, not a completed emitted result. The additional temporary-file earlier-mtime fixture did not reproduce the cross-API ctime mismatch. Thus *the fixture assertion failed*, not the corrected retained ZIP check. No later symlink/junction/mutation guards ran in this probe. No final safe JSON or artifact emitted. Do not claim fully green correction. Original native old source RED and actual stat diagnosis remain preserved separately. Need a physically valid reproducible chronology fixture, not relaxation of guard. No full build or market.

Exact safe console excerpt:

```text
2026-12-28T18:43:41.9306585Z Successfully set up CPython (3.12.10)
2026-12-28T18:43:46.6062564Z Traceback (most recent call last):
2026-12-28T18:43:46.6083425Z   File "D:\a\_temp\new-source\docs/research/runtime-source-lock-ctime-native-v1/check_runtime_source_ctime.py", line 165, in <module>
2026-12-28T18:43:46.6166491Z   File "D:\a\_temp\new-source\docs/research/runtime-source-lock-ctime-native-v1/check_runtime_source_ctime.py", line 158, in main
2026-12-28T18:43:46.6207035Z   File "D:\a\_temp\new-source\docs/research/runtime-source-lock-ctime-native-v1/check_runtime_source_ctime.py", line 110, in run
2026-12-28T18:43:46.6208709Z     need(diff,"native timestamp fixture did not reproduce exact cross-domain mismatch")
2026-12-28T18:43:46.6209586Z   File "D:\a\_temp\new-source\docs/research/runtime-source-lock-ctime-native-v1/check_runtime_source_ctime.py", line 26, in need
2026-12-28T18:43:46.6210585Z     raise RuntimeError(label)
2026-12-28T18:43:46.6211032Z RuntimeError: native timestamp fixture did not reproduce exact cross-domain mismatch
2026-12-28T18:43:46.6995545Z ##[error]Process completed with exit code 1.
2026-12-28T18:43:46.8921604Z ##[warning]No files were found with the provided path: D:\a\_temp/safe-ctime.json. No artifacts will be uploaded.
```
