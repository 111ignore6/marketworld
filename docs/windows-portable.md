# MarketWorld Windows portable preview

Extract the whole ZIP. From PowerShell in the extracted directory run the
following commands. Use a new data directory outside the program directory.
The demo starts two local HTTP clients, verifies receipts and exits.

```powershell
$data = Join-Path $env:LOCALAPPDATA "MarketWorld"
.\doctor.cmd --data-root $data
.\marketworld.cmd demo --output "$data\demo-01"
.\marketworld.cmd verify --database "$data\demo-01\market.sqlite3"
Get-Content "$data\demo-01\report.json"
```

Expect a zero exit code after each command, positive fills and recovery_verified
set to true. On failure inspect failure.json in the trial folder if present.
Use another new name for each attempt. Keep the entire data folder private.

After all writers and services stop, copy the complete trial directory to a
separate backup location. Restore to a new folder and repeat verify against
its database before use. Never replace an active workspace.
