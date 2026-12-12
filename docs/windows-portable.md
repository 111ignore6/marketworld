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

## Optional longer workload

For 30 four-hour sessions with one decision every 15 minutes and a final
sampling interval, use a new directory. Leave the window open during the
run and the full receipt and restart audit.

```powershell
.\runtime\python.exe -IB -m marketworld.benchmarks.thirty_sessions --scenario .\thirty-sessions-15m-v1.json --workdir "$data\month-01"
```

Read measurement.json for elapsed seconds, process peak RSS and sampled
workspace bytes. A verified run checks all 480 rounds, 3,840 actions,
960 trades and two private records per trade. The verified flag covers
workload and recovery checks. Inspect resource and timing limits separately.
