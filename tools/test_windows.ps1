param(
    [Parameter(Mandatory)][string]$Archive,
    [switch]$OfflineCI
)
$ErrorActionPreference = 'Stop'
# Firewall application paths must use the full executable path. TEMP can
# contain a short (8.3) user name on hosted Windows images.
$base = if ($OfflineCI) { $env:RUNNER_TEMP } else { $env:TEMP }
$root = Join-Path $base ("MarketWorld smoke " + [guid]::NewGuid())
$app = Join-Path $root 'app'
$data = Join-Path $root 'data'
Expand-Archive -LiteralPath $Archive -DestinationPath $app
$oldPath = $env:PATH
$oldHome = $env:PYTHONHOME
$oldLocal = $env:LOCALAPPDATA
$rule = $null
Push-Location $root
try {
    if ($OfflineCI) {
        if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
            throw 'OfflineCI requires a disposable GitHub-hosted runner'
        }
        $runtime = (Resolve-Path -LiteralPath "$app\runtime\python.exe").Path
        $name = "MarketWorld-smoke-$([guid]::NewGuid())"
        $policy = New-Object -ComObject HNetCfg.FwPolicy2
        $block = New-Object -ComObject HNetCfg.FWRule
        $block.Name = $name
        $block.ApplicationName = $runtime
        $block.Direction = 2  # NET_FW_RULE_DIR_OUT
        $block.Action = 0     # NET_FW_ACTION_BLOCK
        $block.Enabled = $true
        $policy.Rules.Add($block)
        $rule = $name
        # Documentation-only address. A timeout or routing error is not proof of denial.
        $probe = @"
import socket
import sys
with socket.socket() as s:
    s.settimeout(2)
    code = s.connect_ex(("192.0.2.1", 443))
    print("Outbound denial probe:", code)
    sys.exit(0 if code == 10013 else 1)
"@
        & $runtime -IB -c $probe
        if ($LASTEXITCODE) { throw 'Expected WSAEACCES from the packaged runtime' }
    }
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    $env:PYTHONHOME = Join-Path $root 'missing'
    $env:LOCALAPPDATA = Join-Path $root '本地 数据'
    & "$app\Start.cmd" --no-open
    if ($LASTEXITCODE) { throw "Demo failed. See $root" }
    $runs = @(Get-ChildItem -Directory -LiteralPath "$env:LOCALAPPDATA\MarketWorld\Trials")
    if ($runs.Count -ne 1) { throw 'Expected a single new experiment' }
    $data = $runs[0].FullName
    if (!(Test-Path -LiteralPath "$data\report.html")) { throw 'Missing launch report' }
    & "$app\doctor.cmd" --data-root $data
    if ($LASTEXITCODE) { throw 'Portable preflight failed' }
    $report = Get-Content -Raw -LiteralPath "$data\trial\report.json" | ConvertFrom-Json
    if ($report.storage_engine -ne "v14-lab" -or $report.fills -le 0 -or $report.recovery_verified -ne $true) {
        throw 'Missing fills or recovery proof'
    }
    $backup = & "$app\marketworld.cmd" backup --source "$data\trial" --output "$root\backup"
    if ($LASTEXITCODE) { throw 'Backup failed' }
    $digest = ($backup | ConvertFrom-Json).index_sha256
    & "$app\marketworld.cmd" restore --source "$root\backup" --output "$data\restored" --index-sha256 $digest
    if ($LASTEXITCODE) { throw 'Restore failed' }
    $result = & "$app\marketworld.cmd" verify --database "$data\restored\market.sqlite3"
    if ($LASTEXITCODE -or ($result | ConvertFrom-Json).recovery.verified -ne $true) {
        throw 'Restore verification failed'
    }
    $html = Join-Path $data 'verified.html'
    & "$app\marketworld.cmd" report --database "$data\restored\market.sqlite3" --output $html
    if ($LASTEXITCODE -or !(Test-Path -LiteralPath $html)) { throw 'Offline report failed' }
    $original = Get-FileHash -LiteralPath "$data\trial\market.sqlite3"
    $restored = Get-FileHash -LiteralPath "$data\restored\market.sqlite3"
    if ($original.Hash -ne $restored.Hash) { throw 'Database digest mismatch' }
    Write-Output "Verified $($report.receipt_count_verified) receipts, $($report.fills) fills and restored database $($restored.Hash)"
    # Full external entrant flow from bundled interpreter, same network-denial
    # rule and system-only PATH. Separate data root with non-ASCII and spaces.
    $batch = Join-Path $root '独立 参赛'
    & "$app\Batch.cmd" --output $batch
    if ($LASTEXITCODE) { throw 'Portable external entrant batch failed' }
    $scores = Get-Content -Raw -LiteralPath "$batch\verified-scores.json" | ConvertFrom-Json
    if ($scores.storage_engine -ne "v14-lab" -or $scores.planned_trials -ne 8 -or $scores.scored_trials -ne 8 -or
        $scores.independently_replayed_trials -ne 8 -or $scores.failed_trials -ne 0 -or
        $scores.timeout_trials -ne 0 -or $scores.unscored_trials -ne 0) {
        throw 'Expected all eight independently replayed external entrant trials'
    }
    if ($scores.commitment -ne (Get-Content -Raw "$batch\commitment.txt").Trim()) {
        throw 'Batch commitment differs'
    }
    $dbs = @(Get-ChildItem -Recurse -File -LiteralPath "$batch\control\runs" -Filter 'market.sqlite3')
    if ($dbs.Count -ne 8) { throw 'Independent entrant database evidence missing' }
    foreach ($db in $dbs) {
        $format = & "$app\marketworld.cmd" inspect --database $db.FullName
        if ($LASTEXITCODE -or ($format | ConvertFrom-Json).version -ne 14 -or
            ($format | ConvertFrom-Json).hot_events -ne 0) {
            throw "Expected sealed V14 Lab entrant database"
        }
    }
    $first = @($dbs | Sort-Object FullName | ForEach-Object { (Get-FileHash -LiteralPath $_.FullName).Hash })
    $again = & "$app\control.cmd" --root "$batch\control" batch-evaluate $scores.run_id
    if ($LASTEXITCODE -or ($again | ConvertFrom-Json).scored_trials -ne 8) {
        throw 'Offline independent batch evaluation failed'
    }
    $second = @($dbs | Sort-Object FullName | ForEach-Object { (Get-FileHash -LiteralPath $_.FullName).Hash })
    if (($first -join "|") -ne ($second -join "|")) { throw 'Batch replay altered DB hashes' }
    Write-Output "Verified V14 Lab external entrant batch: $($scores.scored_trials) sealed worlds, unchanged databases"

    # Actual bundled ControlServer.cmd (not just a source/TestClient imitation).
    # Uses only the packaged interpreter, with bounded waits and token redaction.
    $hostAcceptance = Join-Path $root '宿主 验收'
    & "$app\runtime\python.exe" -IB -X utf8 "$PSScriptRoot\test_control_host_portable.py" --app $app --output $hostAcceptance
    if ($LASTEXITCODE) { throw "Portable ControlServer acceptance failed: $hostAcceptance" }
    $hostEvidence = Get-Content -Raw -LiteralPath "$hostAcceptance\acceptance.json" | ConvertFrom-Json
    if ($hostEvidence.status -ne 'passed' -or $hostEvidence.mode -ne 'windows-portable-controlserver' -or
        $hostEvidence.scored_trials -ne 4 -or $hostEvidence.checks.Count -ne 6) {
        throw 'Missing real portable control host lifecycle evidence'
    }

} finally {
    $env:PATH = $oldPath
    $env:PYTHONHOME = $oldHome
    $env:LOCALAPPDATA = $oldLocal
    Pop-Location
    if ($null -ne $rule) { $policy.Rules.Remove($rule) }
}
