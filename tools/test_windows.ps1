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
    if ($report.fills -le 0 -or $report.recovery_verified -ne $true) {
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
} finally {
    $env:PATH = $oldPath
    $env:PYTHONHOME = $oldHome
    $env:LOCALAPPDATA = $oldLocal
    Pop-Location
    if ($null -ne $rule) { $policy.Rules.Remove($rule) }
}
