param([Parameter(Mandatory)][string]$Archive)
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:TEMP ("MarketWorld smoke " + [guid]::NewGuid())
$app = Join-Path $root 'app'
$data = Join-Path $root 'data'
Expand-Archive -LiteralPath $Archive -DestinationPath $app
$oldPath = $env:PATH
$oldHome = $env:PYTHONHOME
Push-Location $root
try {
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    $env:PYTHONHOME = Join-Path $root 'missing'
    & "$app\doctor.cmd" --data-root $data
    if ($LASTEXITCODE) { throw 'Portable preflight failed' }
    & "$app\marketworld.cmd" demo --output "$data\trial" > "$root\demo.log"
    if ($LASTEXITCODE) { throw "Demo failed. See $root" }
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
    Pop-Location
}
