# INERT source-only hosted Windows one fresh public cohort v2 participant session.
param(
 [Parameter(Mandatory=$true)][string]$FrozenZip,
 [Parameter(Mandatory=$true)][string]$ExpectedZipSha,
 [Parameter(Mandatory=$true)][string]$ExpectedBundleManifestSha,
 [Parameter(Mandatory=$true)][string]$ExpectedBlockSha,
 [Parameter(Mandatory=$true)][string]$Activation,
 [Parameter(Mandatory=$true)][string]$ExpectedActivationSha,
 [Parameter(Mandatory=$true)][ValidateSet("HOLD","A","B","RANDOM")][string]$Entrant,
 [Parameter(Mandatory=$true)][string]$OutputRoot
)
$ErrorActionPreference="Stop"
$RuntimeLockSha="e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
$HarnessCommit="9f0f06f8f1ea667e771d4b86d7d7fee50f622693"
$HarnessTree="44765cd2658df1c4e3eba78b94d58effdeeb212f"
$HarnessMapSha="38ee72735f01af7d0fd20fc508245a25f074185e1a6b19beedf87fd552c956e9"
function RunChecked([scriptblock]$Cmd) { & $Cmd; if ($LASTEXITCODE -ne 0) {throw "external command failed"} }
function CheckSha([string]$Path,[string]$Expected) {
 if ($Expected -notmatch '^[0-9a-f]{64}$' -or (Get-FileHash $Path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Expected) {throw "exact raw SHA differs"}
}
if ($env:GITHUB_ACTIONS -ne "true" -or $env:GITHUB_RUN_ATTEMPT -ne "1") {throw "hosted attempt1 only"}
CheckSha $Activation $ExpectedActivationSha
$a=Get-Content $Activation -Raw | ConvertFrom-Json -AsHashtable
if ($a.version -ne "marketworld-endogenous-local-block-activation-v1" -or $a.scope -ne "one-fixed-four-policy-block" -or $a.block_sha256 -ne $ExpectedBlockSha -or $a.bundle_zip_sha256 -ne $ExpectedZipSha -or $a.bundle_manifest_sha256 -ne $ExpectedBundleManifestSha -or $a.no_reroll -ne $true -or $a.separate_sessions -ne $true -or $a.ranking_eligible -ne $false -or $a.score_eligible -ne $false) {throw "exact separate local block activation differs"}
if (Test-Path $OutputRoot) {throw "fresh native session root required"}
New-Item -ItemType Directory $OutputRoot | Out-Null
$phase="exact-artifact-preflight"
try {
 $hpath="docs/research/bound-native-qualification-v1"
 if ((git rev-parse "$HarnessCommit^{tree}") -ne $HarnessTree) {throw "harness tree differs"}
 RunChecked {git -c core.autocrlf=false -c core.eol=lf archive --format=zip --output="$OutputRoot\harness.zip" $HarnessCommit $hpath}
 Expand-Archive "$OutputRoot\harness.zip" "$OutputRoot\harness"
 $h="$OutputRoot\harness\$hpath"
 CheckSha "$h\harness-input-map.json" $HarnessMapSha
 $map=Get-Content "$h\harness-input-map.json" -Raw | ConvertFrom-Json -AsHashtable
 foreach ($name in $map.Keys) {CheckSha "$h\$name" $map[$name]}
 RunChecked {python -I -B -c "import sys,platform;assert sys.version_info[:3]==(3,12,10) and platform.system()=='Windows' and platform.machine().lower() in ('amd64','x86_64')"}
 CheckSha $FrozenZip $ExpectedZipSha
 Expand-Archive $FrozenZip "$OutputRoot\bundle"
 $bundle="$OutputRoot\bundle"
 RunChecked {python -I -B "$h\artifact_manifest.py" verify $bundle $ExpectedBundleManifestSha}
 CheckSha "$bundle\runtime-win-cp312-hashes.txt" $RuntimeLockSha
 CheckSha "$bundle\frozen-local\block.json" $ExpectedBlockSha
 $b=Get-Content "$bundle\frozen-local\block.json" -Raw | ConvertFrom-Json -AsHashtable
 CheckSha "$bundle\frozen-local\design.json" $b.design_sha256
 $d=Get-Content "$bundle\frozen-local\design.json" -Raw | ConvertFrom-Json -AsHashtable
 if ($d.version -ne "marketworld-endogenous-local-public-fresh-block-design-v2" -or $d.source_commit -ne "2d1b98c4c33e10dd36eae12406fc0207dd77ea10" -or $d.source_tree -ne "45ca96ce07317fed2455ac56f73234b463af8368" -or $d.local_operational_policy_sha256 -ne "d6621fa5ae3275bafd8a5cba1c7899e451c90c8f8151e13a0f96ca9e8bb50ad3") {throw "fresh corrected cohort only"}
 CheckSha "$bundle\frozen-local\freeze-approval.json" $b.freeze_approval_sha256
 $owner=Get-Content "$bundle\frozen-local\freeze-approval.json" -Raw | ConvertFrom-Json -AsHashtable
 CheckSha $PSCommandPath $owner.runner_files_sha256["native_session.ps1"]
 foreach ($name in $owner.runner_files_sha256.Keys) {CheckSha "$bundle\external-runner\$name" $owner.runner_files_sha256[$name]}
 foreach ($name in $owner.verifier_files_sha256.Keys) {CheckSha "$bundle\external-verifier\$name" $owner.verifier_files_sha256[$name]}
 $hc=$b.source_artifacts.source_commit;$ht=$b.source_artifacts.source_tree
 if ((git rev-parse "$hc^{tree}") -ne $ht) {throw "exact host tree differs"}
 $hostWheel=Get-ChildItem "$bundle\host\*.whl"
 if ($hostWheel.Count -ne 1 -or (Get-ChildItem "$bundle\wheelhouse" -File).Count -ne 20) {throw "exact wheelset differs"}
 RunChecked {python -I -B "$h\artifact_manifest.py" preinstall $bundle}
 $phase="fresh-isolated-runtime-install"
 RunChecked {python -m venv --copies --without-pip "$OutputRoot\runtime"}
 $runtime="$OutputRoot\runtime\Scripts\python.exe"
 RunChecked {python -m pip --python $runtime install --require-hashes --no-deps --no-index --no-compile --find-links "$bundle\wheelhouse" -r "$bundle\runtime-win-cp312-hashes.txt"}
 RunChecked {python -m pip --python $runtime install --no-index --no-deps --no-compile $hostWheel.FullName}
 RunChecked {python -m pip --python $runtime check}
 RunChecked {python -I -B "$h\artifact_manifest.py" preimport $bundle "$OutputRoot\runtime\Lib\site-packages\marketworld" "$OutputRoot\safe-preimport.json"}
 $phase="actual-owner-host-participant-and-independent-verifier"
 RunChecked {& $runtime -I -B "$bundle\external-runner\local_launch.py" supervise --bundle $bundle --bundle-zip $FrozenZip --bundle-zip-sha256 $ExpectedZipSha --bundle-manifest-sha256 $ExpectedBundleManifestSha --block-sha256 $ExpectedBlockSha --activation $Activation --activation-sha256 $ExpectedActivationSha --entrant $Entrant --safe-root "$OutputRoot\safe"}
} catch {
 if (-not (Test-Path "$OutputRoot\safe")) {New-Item -ItemType Directory "$OutputRoot\safe" | Out-Null}
 @{version="marketworld-endogenous-local-native-session-red-v1";label=$Entrant;stage=$phase;failure_class=$_.Exception.GetType().Name;ranking_eligible=$false;score_eligible=$false;no_reroll=$true} | ConvertTo-Json -Compress | Set-Content -Encoding utf8 "$OutputRoot\safe\safe-native-session-failure.json"
 throw
}
