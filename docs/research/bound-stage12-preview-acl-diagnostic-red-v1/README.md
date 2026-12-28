# Native ACL diagnostic RED, no package/market

[Run52373860752](https://github.com/111ignore6/marketworld/actions/runs/52373860752), exact source probe8b1d89ef... workflow55ae4531... . Reduced PATH and nested Windows PowerShell. Actual icacls protected/owner setup and broader disposable negative setup completed. Direct .NET query and parse reached `actual=get(good);invalid=get(broad)` successfully; strict `protected(actual,sid)` failed at source line54. This is evidence direct .NET ACL access works, **not** evidence ACL matched intended owner+SYSTEM rights/flags. Original/clean Get-Acl calls return codes not emitted before assertion, so cannot claim their results. No output artifact; no market/package/use credentials. Do not relax owner/allowed-SID/ACL flags; need exact field-level safe diagnostic emitted before assertions and then apply narrow correction if actual extra explicit ACE or flags differ.

```text
Traceback (most recent call last):
2026-12-28T19:58:18.4537493Z   File "D:\a\_temp\acl-probe\docs/research/bound-stage12-preview-acl-diagnostic-v1/probe_acl.py", line 72, in <module>
2026-12-28T19:58:18.4538254Z     if __name__=="__main__":main()
2026-12-28T19:58:18.4667659Z                             ^^^^^^
2026-12-28T19:58:18.4669094Z   File "D:\a\_temp\acl-probe\docs/research/bound-stage12-preview-acl-diagnostic-v1/probe_acl.py", line 54, in main
2026-12-28T19:58:18.4670180Z     need(protected(actual,sid),"owner ACL denied by direct verification")
2026-12-28T19:58:18.4671211Z   File "D:\a\_temp\acl-probe\docs/research/bound-stage12-preview-acl-diagnostic-v1/probe_acl.py", line 8, in need
2026-12-28T19:58:18.4672161Z     if not ok:raise ValueError(label)
2026-12-28T19:58:18.4672492Z               ^^^^^^^^^^^^^^^^^^^^^^^
2026-12-28T19:58:18.4672845Z ValueError: owner ACL denied by direct verification
2026-12-28T19:58:18.5309026Z ##[error]Process completed with exit code 1.
2026-12-28T19:58:18.5532452Z ##[group]Run actions/upload-artifact@v4
2026-12-28T19:58:18.5532923Z with:
2026-12-28T19:58:18.5533252Z   name: native-preview-acl-diagnostic-safe
2026-12-28T19:58:18.5533634Z   path: D:\a\_temp/safe-acl-diagnostic.json
2026-12-28T19:58:18.5534126Z   if-no-files-found: warn
2026-12-28T19:58:18.5534446Z   compression-level: 6
2026-12-28T19:58:18.5534767Z   overwrite: false
2026-12-28T19:58:18.5535062Z   include
```
