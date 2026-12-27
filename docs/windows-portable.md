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

## Run the independent entrant batch offline

双击 `Batch.cmd` 运行一个可信的外部参赛演示：两个独立编写的 Python 策略、
两种场景、每种场景两个新保留种子，共八场独立世界。使用便携包自身的解释器，
不调用真实模型或联网服务；不是投资模拟效果的评判，也不是不可信代码沙箱。
默认新建 `%LOCALAPPDATA%\MarketWorld\Batches\<随机目录>`。

For an explicit fresh output folder, run from the extracted Windows package:

```powershell
.\Batch.cmd --output "$data\external-batch-01"
```

The operator privately commits fresh seeds before executing the typed batch
through the actual supervisor. The bundled standard-library entrants communicate
via JSONL only. On success `verified-scores.json` contains eight independently
replayed scores plus separate descriptive comparisons; `commitment.txt` pins
the input commitment. Intermediate private plan, registry, and all market DBs
stay in the output folder. No secret seed or command paths are present in the
score view. The full batch workspace is operator-private; never publish it to
entrants. Use a new output directory for another run.

The score report contains `run_id`. To independently check it again without
rerunning entrants or changing database bytes:

```powershell
$batch = "$data\external-batch-01"
$run = (Get-Content -Raw "$batch\verified-scores.json" | ConvertFrom-Json).run_id
.\control.cmd --root "$batch\control" batch-evaluate $run
```

This does not prove real model inference, hard resource quotas, or isolated
untrusted-code operation. The Windows CI smoke also exercises this path under
an application-scoped network-denial rule and checks all eight DB file hashes
before and after a second evaluation.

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

## V14 Lab 产品化候选（2026-12-27）

新便携 Start.cmd 与 Batch.cmd 明确创建 schema 14 / Lab 检查点实验，不替换已有数据库。单次 HTTP Demo 在结束时检查点及封存，批量示例完成后独立评分复验。此候选通过 Windows CI 后才可视为该构建验收；详细边界见仓库 docs/V14-PRODUCT-INTEGRATION.md。

## Run the continuous backend control service

For a local UI or operator session, double-click `ControlServer.cmd` (or invoke
it with `--port 8766 --max-parallel 2`). It opens a single, loopback-only
trusted control host with its own persistent registry under
`%LOCALAPPDATA%\MarketWorld\Control`. The host dispatches queued experiments
continuously, without a second supervisor command. The console shows a fresh
operator bearer token when no environment token is configured; keep it private.
Ctrl+C stops the host and its owned workers. The API exposes authenticated
`GET /control/health`; `scheduler=running` means the dispatch loop is active,
whereas 503 means the loop has failed. Never publish this loopback port or token.
Use `control.cmd --root ... serve --supervise` to select a different root.
The root lock prevents a second CLI scheduling owner from dispatching the
same queue. Entrant commands must be operator-trusted.

## 一键启动真实经济世界（独立参赛者）

双击 `EconomicStart.cmd`：20 家企业、100 名背景交易者、120 天连续历史，
30 天正式交易，180 次决策。使用便携包内置可信外部参赛者，自动保存到
`%LOCALAPPDATA%\MarketWorld\Economic\<新的随机目录>`，无需编辑 JSON 命令或安装 Python。
默认是 v1 快速运行，不是真实一小时也不是真实 LLM 参赛排名。
必须看到“完成并通过独立恢复”才算成功；请勿将私有实验目录公开给参赛者。

PowerShell 可显式选择新目录、v2 企业结算或真实一小时：

```powershell
.\EconomicStart.cmd --network --output "$data\world-v2-01"
.\EconomicStart.cmd --real-hour --output "$data\world-hour-01"
```

真实一小时模式每5秒更新行情、每20秒参赛决策，回放还需要额外时间。
`--network --real-hour` 组合保留独立的验证边界。退出或失败的实验不计为有效评分；
保留 `report.json`、`failure.json`（若存在）以供检查。

## Economic world engineering profiles (development candidate)

The new `economic.cmd` entry point runs the economic-world v1 fast-forward
profiles through the V14 Lab exchange. It creates one new operator-private
workspace and prints measured evidence. For example:

```powershell
.\economic.cmd --profile standard --scenario supply_crisis --output "$data\world-standard"
```

`standard` uses 20 companies / 100 background accounts / 180 windows;
`phase4` uses 12/50/180, `pressure` 50/500/360, and `extreme` 100/1000/360.
These are experimental engineering profiles, not a claim of every profile
passing Windows performance certification. The default cash baseline makes no
orders. To exercise an external trusted decision process, construct a JSON
array command, for example:

```powershell
$python = Join-Path (Get-Location) "runtime\python.exe"
$script = Join-Path (Get-Location) "entrants\economic_execution_probe.py"
$command = ConvertTo-Json -Compress -InputObject @($python, "-I", "-S", $script)
.\economic.cmd --profile standard --scenario information_noise --entrant-command $command --output "$data\world-execution"
```

The probe is an execution exercise, not an investment strategy or real LLM
performance test. The workspace contains private seed, manifest and market
evidence; never share it with other entrants. Resource bounds are explicitly
sampled observations, not a hard operating-system sandbox. See
`docs/PRODUCT-TARGETS.md` for the full design requirements.
