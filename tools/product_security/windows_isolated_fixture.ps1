# Disposable GitHub-hosted runner ONLY. Never run on a user computer.
param([Parameter(Mandatory=$true)][string]$Report)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'This fixture is only for ephemeral GitHub-hosted CI'
}
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not ([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Hosted runner lacks temporary-account provisioning privilege'
}
$ownerSid = $identity.User.Value
$name = 'mwtest' + ([guid]::NewGuid().ToString('N').Substring(0,9))
$root = Join-Path $env:PUBLIC ('mw-isolation-' + [guid]::NewGuid().ToString('N'))
$private = Join-Path $root 'operator'
$own = Join-Path $root 'entrant'
$created = $false
$pilot = $null
$child = $null
$summary = @{schema='windows-isolated-product-q-v1'; verified=$false; account_removed=$false; workspace_removed=$false}
try {
    $password = ConvertTo-SecureString ('Mw!a3' + [guid]::NewGuid().ToString('N')) -AsPlainText -Force
    New-LocalUser -Name $name -Password $password -Description 'Ephemeral MarketWorld CI fixture' | Out-Null
    $created = $true
    $sid = (Get-LocalUser -Name $name).SID.Value
    # Use the standard Users group, never Administrators.
    $users = Get-LocalGroup -SID 'S-1-5-32-545'
    $members = @(Get-LocalGroupMember -Group $users.Name | Where-Object {$_.SID.Value -eq $sid})
    if ($members.Count -eq 0) { Add-LocalGroupMember -Group $users.Name -Member $name }
    $admins = Get-LocalGroup -SID 'S-1-5-32-544'
    if (@(Get-LocalGroupMember -Group $admins.Name | Where-Object {$_.SID.Value -eq $sid}).Count) {
        throw 'Temporary child unexpectedly privileged'
    }
    New-Item -ItemType Directory $private,$own -Force | Out-Null
    function Set-OnlyACL([string]$path, [string]$childGrant) {
        $grants = @("*S-1-5-18:(OI)(CI)F", "*${ownerSid}:(OI)(CI)F")
        if ($childGrant) { $grants += "*${sid}:$childGrant" }
        & icacls $path /inheritance:r /grant:r @grants | Out-Null
        if ($LASTEXITCODE) { throw 'ACL fixture setup failed' }
    }
    Set-OnlyACL $root '(RX)'
    Set-OnlyACL $private ''
    Set-OnlyACL $own '(OI)(CI)M'
    # The live operator runs the actual unchanged pilot copied into the private tree.
    New-Item -ItemType Directory (Join-Path $private 'src') | Out-Null
    Copy-Item -Path src/marketworld -Destination (Join-Path $private 'src') -Recurse
    Set-Content -Path (Join-Path $private 'synthetic-operator.txt') -Value 'only-synthetic' -NoNewline
    $protectedCode = Join-Path $private 'src/marketworld/scenarios/run_product_research.py'
    if ((Get-FileHash -Algorithm SHA256 $protectedCode).Hash -ne (Get-FileHash -Algorithm SHA256 'src/marketworld/scenarios/run_product_research.py').Hash) { throw 'Copied product source differs' }
    $codeHash = (Get-FileHash -Algorithm SHA256 $protectedCode).Hash
    Copy-Item tools/product_security/windows_isolated_entrant.py $own
    $python = (Get-Command python).Source
    $out = Join-Path $private 'stdout.txt'
    $err = Join-Path $private 'stderr.txt'
    $world = Join-Path $private 'world'
    $env:PYTHONPATH = Join-Path $private 'src'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $pilot = Start-Process -FilePath $python -ArgumentList @('-B','-m','marketworld.scenarios.run_product_research',$world,'--mode','benchmark-rehearsal') -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
    $start = [DateTime]::UtcNow
    $login = $null
    while (([DateTime]::UtcNow-$start).TotalSeconds -lt 30) {
        if ($pilot.HasExited) { throw 'Operator pilot failed before ready' }
        if (Test-Path $out) {
            $line = Get-Content $out -TotalCount 1
            if ($line) {
                try { $login = $line | ConvertFrom-Json; break } catch { }
            }
        }
        Start-Sleep -Milliseconds 100
    }
    if (-not $login -or -not $login.entrant_token -or -not $login.url) {
        throw 'Operator login handoff absent'
    }
    # Explicitly share only entrant bearer and URL. No operator token.
    @{url=$login.url; entrant_token=$login.entrant_token} | ConvertTo-Json -Compress | Set-Content (Join-Path $own 'entrant.json') -Encoding utf8
    $credential = [pscredential]::new(".\$name", $password)
    $child = Start-Process -FilePath $python -Credential $credential -WorkingDirectory $own -ArgumentList @('-I','-S','-B',(Join-Path $own 'windows_isolated_entrant.py'),$own,$private) -PassThru
    if (-not $child.WaitForExit(650000)) { throw 'Child fixture timed out' }
    if ($child.ExitCode -ne 0) { throw 'Child isolation or HTTP order failed' }
    $childReport = Get-Content (Join-Path $own 'child-result.json') -Raw | ConvertFrom-Json
    if ($childReport.child_sid -ne $sid -or $sid -eq $ownerSid) { throw 'Child identity differs' }
    foreach ($file in @('synthetic-operator.txt','run_product_research.py')) {
        if (-not $childReport.$file.read_denied -or -not $childReport.$file.write_denied) {
            throw 'Protected fixture access not denied'
        }
    }
    if (-not $childReport.authorized_http_trade -or $childReport.actual_filled_quantity -ne 1 -or $childReport.rounds -ne 180 -or -not $childReport.terminal_ack -or -not $childReport.scope_checks -or -not $childReport.exact_retry) {
        throw 'No actual authorized participant fill'
    }
    if (-not $pilot.WaitForExit(120000) -or $pilot.ExitCode -ne 0) { throw 'Operator terminal failed' }
    if ((Get-FileHash -Algorithm SHA256 $protectedCode).Hash -ne $codeHash -or (Get-Content (Join-Path $private 'synthetic-operator.txt') -Raw) -ne 'only-synthetic') {
        throw 'Protected fixture changed'
    }
    $evidence = Get-Content (Join-Path $world 'product-research-report.json') -Raw | ConvertFrom-Json
    if (-not $evidence.http_terminal_acknowledged -or $evidence.status -ne 'research-completed' -or $evidence.ranking_eligible -or -not $evidence.product_proof.market.ledger_and_tape_replayed) { throw 'Product verification missing' }
    $audit = & $python -B tools/product_security/audit_product.py (Join-Path $world 'market.sqlite3')
    if ($LASTEXITCODE) { throw 'Independent durable replay failed' }
    $proof = $audit | ConvertFrom-Json
    if (-not $proof.read_only_verified -or $proof.entrant_actions -ne 1 -or $proof.filled_quantity -ne 1) { throw 'Durable entrant action proof differs' }
    $summary.decision_rounds = 180
    $summary.terminal_ack = $true
    $summary.scope_checks = $true
    $summary.exact_retry = $true
    $summary.market_durable_actions = $evidence.product_proof.market.durable_action_count
    $summary.market_tape_trades = $evidence.product_proof.market.complete_tape_trade_count
    $summary.db_sha256 = $proof.db_sha256
    $summary.child_distinct_sid = $true
    $summary.protected_operator_read_write_denied = $true
    $summary.protected_code_read_write_denied = $true
    $summary.protected_files_unchanged = $true
    $summary.actual_authorized_fill = 1
    $summary.actual_durable_actions = 1
    $summary.independent_recovery = $true
    $summary.verified = $true
} catch {
    # Keep diagnostics secret-safe: do not emit credentials or operator stdout.
    $summary.error_type = $_.Exception.GetType().Name
    $summary.error_line = $_.InvocationInfo.ScriptLineNumber
    throw 'Ephemeral Windows isolated participant fixture did not qualify'
} finally {
    foreach ($process in @($child,$pilot)) {
        if ($process -and -not $process.HasExited) {
            Stop-Process -Id $process.Id -Force
            $process.WaitForExit()
        }
    }
    if ($created) {
        Remove-LocalUser -Name $name
        $summary.account_removed = ($null -eq (Get-LocalUser -Name $name -ErrorAction SilentlyContinue))
    }
    if (Test-Path $root) { Remove-Item -LiteralPath $root -Recurse -Force }
    $summary.workspace_removed = -not (Test-Path $root)
    $summary | ConvertTo-Json -Depth 4 | Set-Content $Report -Encoding utf8
    if (-not $summary.account_removed -or -not $summary.workspace_removed) { throw 'Fixture cleanup failed' }
}
