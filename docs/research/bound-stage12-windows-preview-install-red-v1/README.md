# Exact native preview install-only RED (no market)

[Run52373298404](https://github.com/111ignore6/marketworld/actions/runs/52373298404), workflow14d842ee1d5c1d19cfadaa848579f1d24d25b3e8. Raw signed CPython3.12.10 x64 zip, StageA and exact precomputed manifest all verified. Native build generated ZIP50,456,088 bytes SHA24c4dca3e5b1235c04a4677e93ce8803c1903e9cf9ce5cdff2a41ede41ae025d, package uncompressed87,293,525 bytes, exactly1050 entries including external manifest SHA4cda41e34085a834937992acb0648093bddaafae8a9f35f65d6726a6ab08fc0f. Full ZIP CRC and per-member bytes verified in fresh extraction path with spaces. Build and fresh extraction complete.

Actual Doctor.cmd from extracted embedded Python returned1 **before** no-market preparation due nested Windows PowerShell Get-Acl CommandNotFoundException at preview_session.py own_session. No B0/source gate/native import/participant probe completed; no start/market/DB/listener/credential. Package artifact upload skipped. Actual embed executable started successfully under reduced PATH. The first two icacls commands didn't raise, but verification did not complete. Do not claim protected ACL or portable delivery green.

Microsoft's [official PSModulePath documentation](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_psmodulepath) describes exactly this class: PowerShell 7 launching Windows PowerShell 5 through intermediate cmd/Python inherits PS7 module path, and commands may fail to autoload. This is a **supported hypothesis requiring targeted native diagnosis**, not yet proof of the exact environment variable. Proposed isolated native ACL diagnostic checks old/repaired child path and strict actual DACL/owner after icacls, with direct .NET Directory.GetAccessControl and explicit system PS path. No weakening/no broad exception, no package or market rerun without root.

Safe artifact18082408210 SHA2e83bf3f781fe0331c7f35ad58d8382940a3f25b46ec3a52af37f525f366255c independently downloaded CRC valid. Exactly three safe files: build, extract, Doctor actual exit. Original artifact ZIP base64 preserved. No actual package retained due failure.

```text
18579Z env:
2026-12-28T19:55:07.3718948Z   pythonLocation: C:\hostedtoolcache\windows\Python\3.12.10\x64
2026-12-28T19:55:07.3719466Z   PKG_CONFIG_PATH: C:\hostedtoolcache\windows\Python\3.12.10\x64/lib/pkgconfig
2026-12-28T19:55:07.3719944Z   Python_ROOT_DIR: C:\hostedtoolcache\windows\Python\3.12.10\x64
2026-12-28T19:55:07.3720419Z   Python2_ROOT_DIR: C:\hostedtoolcache\windows\Python\3.12.10\x64
2026-12-28T19:55:07.3720900Z   Python3_ROOT_DIR: C:\hostedtoolcache\windows\Python\3.12.10\x64
2026-12-28T19:55:07.3721271Z ##[endgroup]
2026-12-28T19:55:10.2327509Z Get-Acl : The 'Get-Acl' command was found in the module 'Microsoft.PowerShell.Security', but the module could not be 
2026-12-28T19:55:10.2328526Z loaded. For more information, run 'Import-Module Microsoft.PowerShell.Security'.
2026-12-28T19:55:10.2329216Z At line:1 char:4
2026-12-28T19:55:10.2329845Z + $a=Get-Acl -LiteralPath $env:MW_ACL_CHECK_PATH; $r=@($a.GetAccessRule ...
2026-12-28T19:55:10.2330225Z +    ~~~~~~~
2026-12-28T19:55:10.2330602Z     + CategoryInfo          : ObjectNotFound: (Get-Acl:String) [], CommandNotFoundException
2026-12-28T19:55:10.2332129Z     + FullyQualifiedErrorId : CouldNotAutoloadMatchingModule
2026-12-28T19:55:10.2332531Z  
2026-12-28T19:55:10.2533595Z You cannot call a method on a null-valued expression.
2026-12-28T19:55:10.2534677Z At line:1 char:54
2026-12-28T19:55:10.2535347Z + ... _PATH; $r=@($a.GetAccessRules($true,$true,[System.Security.Principal. ...
2026-12-28T19:55:10.2536130Z +                 ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
2026-12-28T19:55:10.2536617Z     + CategoryInfo          : InvalidOperation: (:) [], RuntimeException
2026-12-28T19:55:10.2537099Z     + FullyQualifiedErrorId : InvokeMethodOnNull
2026-12-28T19:55:10.2537573Z  
2026-12-28T19:55:10.2764463Z You cannot call a method on a null-valued expression.
2026-12-28T19:55:10.2765168Z At line:1 char:252
2026-12-28T19:55:10.2765675Z + ... erited} }); @{protected=$a.AreAccessRulesProtected;owner=$a.GetOwner( ...
2026-12-28T19:55:10.2766315Z +                 ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
2026-12-28T19:55:10.2767031Z     + CategoryInfo          : InvalidOperation: (:) [], RuntimeException
2026-12-28T19:55:10.2767914Z     + FullyQualifiedErrorId : InvokeMethodOnNull
2026-12-28T19:55:10.2768589Z  
2026-12-28T19:55:10.3349725Z Traceback (most recent call last):
2026-12-28T19:55:10.3357587Z   File "D:\a\_temp\mw-bound-preview-install-v1\fresh path with spaces\MarketWorld Bound Preview\assets\preview_session.py", line 167, in <module>
2026-12-28T19:55:10.3358349Z     if __name__=="__main__":raise SystemExit(main())
2026-12-28T19:55:10.3358725Z                                              ^^^^^^
2026-12-28T19:55:10.3359363Z   File "D:\a\_temp\mw-bound-preview-install-v1\fresh path with spaces\MarketWorld Bound Preview\assets\preview_session.py", line 152, in main
2026-12-28T19:55:10.3360051Z     root=own_session()
2026-12-28T19:55:10.3360334Z          ^^^^^^^^^^^^^
2026-12-28T19:55:10.3360916Z   File "D:\a\_temp\mw-bound-preview-install-v1\fresh path with spaces\MarketWorld Bound Preview\assets\preview_session.py", line 57, in own_session
2026-12-28T19:55:10.3362140Z     check=json.loads(subprocess.check_output(["powershell.exe","-NoProfile","-NonInteractive","-Command",ps],env=env,text=True))
2026-12-28T19:55:10.3362810Z                      ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
2026-12-28T19:55:10.3363315Z   File "subprocess.py", line 466, in check_output
2026-12-28T19:55:10.3363693Z   File "subprocess.py", line 571, in run
2026-12-28T19:55:10.3365441Z subprocess.CalledProcessError: Command '['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', "$a=Get-Acl -LiteralPath $env:MW_ACL_CHECK_PATH; $r=@($a.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])|ForEach-Object{ @{sid=$_.IdentityReference.Value;allow=($_.AccessControlType -eq 'Allow');inherited=$_.IsInherited} }); @{protected=$a.AreAccessRulesProtected;owner=$a.GetOwner([System.Security.Principal.SecurityIdentifier]).Value;rules=$r}|ConvertTo-Json -Compress -Depth 4"]' returned non-zero exit status 1.
2026-12-28T19:55:10.44
```
