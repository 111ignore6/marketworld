# MarketWorld Windows portable preview

解压到普通目录后双击 Start.cmd。自检通过后，程序会运行两名本地参赛者，
核验回执和恢复结果，最后打开离线报告。每次启动都会新建实验目录，保存在
`%LOCALAPPDATA%\MarketWorld\Trials`。目录内含 doctor.json、trial 和 report.html。
若启动失败，请先检查 doctor.json 和 trial 中的 failure.json。不要公开实验目录。

Extract the whole ZIP. Double-click Start.cmd for a fresh verified trial
and an offline report in the default browser. Use `Start.cmd --no-open`
for unattended operation. For manual operation, follow the steps below.

From PowerShell in the extracted directory run the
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

## Back up and restore one trial

Stop all writers and services. Keep the trial directory private and unchanged
until backup finishes. Choose a fresh backup directory outside the trial.
For disaster recovery choose a separate physical device.

```powershell
$archive = Join-Path $data "backup-01"
$receipt = .\marketworld.cmd backup --source "$data\demo-01" --output $archive
if ($LASTEXITCODE) { throw "Backup failed" }
$digest = ($receipt | ConvertFrom-Json).index_sha256
$digest
```

Keep the printed digest separately from the backup. Supply that original
value as $digest when restoring into a new directory.

```powershell
.\marketworld.cmd restore --source $archive --output "$data\restored-01" --index-sha256 $digest
if ($LASTEXITCODE) { throw "Restore failed" }
.\marketworld.cmd verify --database "$data\restored-01\market.sqlite3"
```

Both operations check file contents and independently recover the staged
database before publishing. Existing targets, linked entries and SQLite
sidecars are rejected. Never remove a WAL manually. Use a clean shutdown.
The backup covers one workspace including reports and agent logs. It does
not include the control registry, host permissions or external credentials.
Protect backups as sensitive data. The checksum provides no encryption.

## View the verified report

For a completed trial with equity samples, generate an offline HTML file.
It contains operator-only information about every participant. Each chart
has its own scale. All five metrics use the full observation series.

```powershell
.\marketworld.cmd report --database "$data\restored-01\market.sqlite3" --output "$data\verified.html"
```

Open verified.html in your browser. The report requires no local service.
It reads the database directly and ignores scores in previously exported JSON.

## Optional longer workload

For 30 four-hour sessions with one decision every 15 minutes and a final
sampling interval, use a new directory. Leave the window open during the
run and the full receipt and restart audit.

```powershell
.\runtime\python.exe -IB -X utf8 -m marketworld.benchmarks.thirty_sessions --scenario .\thirty-sessions-15m-v1.json --workdir "$data\month-01"
```

Read measurement.json for elapsed seconds, process peak RSS and sampled
workspace bytes. A verified run checks all 480 rounds, 3,840 actions,
960 trades and two private records per trade. The verified flag covers
workload and recovery checks. Inspect resource and timing limits separately.
