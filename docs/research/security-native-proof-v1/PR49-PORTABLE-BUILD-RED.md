# PR49 Windows portable native build RED (independent review)

Exact packaging child `9bef293aec3b1210d0068d12ea47338b36f1bd51`, tree `941ced849d771fb7b79c345896b69840d5757166`, frozen host S `0f733372a13e5a8f9928a3791f6064f0738170a7`. Workflow [52287619801](https://github.com/111ignore6/marketworld/actions/runs/52287619801), build job161702958982 failed strict `Dirty source` before builder tests or package creation, fresh extraction job161703289569 skipped. No artifact exists. Log did not emit dirty path names; exact cause unproven. Do not disable the clean-source or Git literal source byte checks to proceed.

Static independent review: new launchers use explicit packaged Python in isolated mode and existing launcher generation unchanged. Docs accurately warn same-user is not OS sandbox, and known fixture is intentionally public; `operator-only` folder name is not ACL. Fresh test planned 180 explicit holds (`submitted==0`), not actual submitted order/fill, old launcher existence only (earlier native execution proof separate). Portable reference agent validates expected commitments after ready/first window, should validate both SHA flags and actual contract before readiness. No source edits or native re-run by reviewer.

```text
Run if ((git rev-parse HEAD).Trim() -ne $env:PACKAGE_HEAD) { throw 'Wrong package source' }
2026-12-28T11:42:34.7987572Z if ((git rev-parse HEAD).Trim() -ne $env:PACKAGE_HEAD) { throw 'Wrong package source' }
2026-12-28T11:42:34.7988083Z git config core.autocrlf false
2026-12-28T11:42:34.7988475Z git checkout-index --force --all
2026-12-28T11:42:34.7988964Z if (git status --porcelain --untracked-files=all) { throw 'Dirty source' }
2026-12-28T11:42:34.7990307Z python -m pytest -q tests/test_product_portable_builder.py tests/test_native_portable_builder.py
2026-12-28T11:42:34.7990943Z if ($LASTEXITCODE) { throw 'Builder regression failed' }
2026-12-28T11:42:34.7991951Z $zip = Join-Path $env:RUNNER_TEMP 'MarketWorld-product-win-x64.zip'
2026-12-28T11:42:34.7992521Z $board = 'docs/research/exam-cohort-demo-windows-board.json'
2026-12-28T11:42:34.7993580Z if ((Get-FileHash -LiteralPath $board -Algorithm SHA256).Hash.ToLowerInvariant() -ne 'bd1f0826bd5ef0c9551a372face31a8eed38e4d109394b441c5110fe552c468f') { throw 'Verified board bytes differ' }
2026-12-28T11:42:34.7994999Z python tools/build_windows.py --output $zip --include-product --product-host-source $env:QUALIFIED_HOST --product-board $board --product-board-sha256 '3997f41a3c77f43408485ffb12e592b985c3ecdbf11792ada912e14535a6f507'
2026-12-28T11:42:34.7996067Z if ($LASTEXITCODE) { throw 'Exact product package failed' }
2026-12-28T11:42:34.7996626Z $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
2026-12-28T11:42:34.7997334Z Set-Content -LiteralPath "$zip.sha256" -Value "$hash  $([IO.Path]::GetFileName($zip))" -Encoding ascii
2026-12-28T11:42:34.8085276Z shell: C:\Program Files\PowerShell\7\pwsh.EXE -command ". '{0}'"
2026-12-28T11:42:34.8085887Z env:
2026-12-28T11:42:34.8086467Z   pythonLocation: C:\hostedtoolcache\windows\Python\3.12.10\x64
2026-12-28T11:42:34.8087203Z   PKG_CONFIG_PATH: C:\hostedtoolcache\windows\Python\3.12.10\x64/lib/pkgconfig
2026-12-28T11:42:34.8087833Z   Python_ROOT_DIR: C:\hostedtoolcache\windows\Python\3.12.10\x64
2026-12-28T11:42:34.8088472Z   Python2_ROOT_DIR: C:\hostedtoolcache\windows\Python\3.12.10\x64
2026-12-28T11:42:34.8089055Z   Python3_ROOT_DIR: C:\hostedtoolcache\windows\Python\3.12.10\x64
2026-12-28T11:42:34.8090500Z   QUALIFIED_HOST: 0f733372a13e5a8f9928a3791f6064f0738170a7
2026-12-28T11:42:34.8091224Z   PACKAGE_HEAD: 9bef293aec3b1210d0068d12ea47338b36f1bd51
2026-12-28T11:42:34.8091781Z ##[endgroup]
2026-12-28T11:42:37.2130342Z Exception: D:\a\_temp\070d0839-7680-4e52-acd4-5bd0e92a972b.ps1:5
2026-12-28T11:42:37.2131546Z Line |
2026-12-28T11:42:37.2132464Z    5 |  … it status --porcelain --untracked-files=all) { throw 'Dirty source' }
2026-12-28T11:42:37.2133528Z      |                                                   ~~~~~~~~~~~~~~~~~~~~
2026-12-28T11:42:37.2134392Z      | Dirty source
2026-12-28T11:42:37.2750331Z ##[error]Process completed with exit code 1.
2026-12-28T11:42:37.3182610Z 
```
