# INERT Stage B: one exact matrix slot, H0 then H, no retry.
param(
 [Parameter(Mandatory=$true)][string]$FrozenBundleZip,
 [Parameter(Mandatory=$true)][string]$ExpectedFrozenBundleZipSha,
 [Parameter(Mandatory=$true)][string]$ExpectedBundleManifestSha,
 [Parameter(Mandatory=$true)][string]$ExpectedExternalPrecommitSha,
 [Parameter(Mandatory=$true)][string]$ActivationEnvelope,
 [Parameter(Mandatory=$true)][string]$ExpectedActivationSha,
 [Parameter(Mandatory=$true)][ValidateRange(1,4)][int]$Slot,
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
if ($env:GITHUB_RUN_ATTEMPT -ne "1") {throw "no rerun of actual public cohort"}
CheckSha $ActivationEnvelope $ExpectedActivationSha
$act=Get-Content $ActivationEnvelope -Raw | ConvertFrom-Json -AsHashtable
if ($act.version -ne "endogenous-public-study-native-stage-b-activation-v2" -or $act.scope -ne "four-fixed-public-pairs" -or $act.external_precommit_sha256 -ne $ExpectedExternalPrecommitSha -or $act.freeze_bundle_sha256 -ne $ExpectedFrozenBundleZipSha -or $act.freeze_bundle_manifest_sha256 -ne $ExpectedBundleManifestSha -or $act.no_reroll -ne $true -or $act.no_replacement -ne $true -or $act.preserve_all_outcomes -ne $true -or $act.max_parallel_slots -ne 2 -or $act.slots.Count -ne 4 -or $act.slots[$Slot-1].slot -ne $Slot -or $act.ranking_eligible -ne $false -or $act.score_eligible -ne $false) {throw "separate exact cohort activation differs"}
if (Test-Path $OutputRoot) {throw "fresh fixed directory required"}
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
 CheckSha $FrozenBundleZip $ExpectedFrozenBundleZipSha
 Expand-Archive $FrozenBundleZip "$OutputRoot\bundle"
 $bundle="$OutputRoot\bundle"
 RunChecked {python -I -B "$h\artifact_manifest.py" verify $bundle $ExpectedBundleManifestSha}
 CheckSha "$bundle\runtime-win-cp312-hashes.txt" $RuntimeLockSha
 CheckSha "$bundle\frozen-plan\external-precommit.json" $ExpectedExternalPrecommitSha
 $p=Get-Content "$bundle\frozen-plan\external-precommit.json" -Raw | ConvertFrom-Json -AsHashtable
 CheckSha "$bundle\frozen-plan\stage-a-approval.json" $p.stage_a_approval_sha256
 $approval=Get-Content "$bundle\frozen-plan\stage-a-approval.json" -Raw | ConvertFrom-Json -AsHashtable
 CheckSha $PSCommandPath $approval.runner_files_sha256["native_stage_b.ps1"]
 foreach ($name in $approval.runner_files_sha256.Keys) {CheckSha "$bundle\external-runner\$name" $approval.runner_files_sha256[$name]}
 foreach ($name in $approval.verifier_files_sha256.Keys) {CheckSha "$bundle\external-verifier\$name" $approval.verifier_files_sha256[$name]}
 CheckSha "$bundle\external-aggregate\aggregate_endogenous_public_study_v2.py" $approval.aggregate_reducer_sha256
 $hostCommit=$p.source_artifacts.source_commit
 $hostTree=$p.source_artifacts.source_tree
 if ((git rev-parse "$hostCommit^{tree}") -ne $hostTree) {throw "host tree differs"}
 $hostWheel=Get-ChildItem "$bundle\host\*.whl"
 if ($hostWheel.Count -ne 1 -or (Get-ChildItem "$bundle\wheelhouse" -File).Count -ne 20) {throw "exact wheelset differs"}
 RunChecked {python -I -B "$h\artifact_manifest.py" preinstall $bundle}
 $phase="actual-fresh-isolated-runtime-install"
 RunChecked {python -m venv --copies --without-pip "$OutputRoot\runtime"}
 $runtime="$OutputRoot\runtime\Scripts\python.exe"
 RunChecked {python -m pip --python $runtime install --require-hashes --no-deps --no-index --no-compile --find-links "$bundle\wheelhouse" -r "$bundle\runtime-win-cp312-hashes.txt"}
 RunChecked {python -m pip --python $runtime install --no-index --no-deps --no-compile $hostWheel.FullName}
 RunChecked {python -m pip --python $runtime check}
 RunChecked {python -I -B "$h\artifact_manifest.py" preimport $bundle "$OutputRoot\runtime\Lib\site-packages\marketworld" "$OutputRoot\safe-preimport.json"}
 $phase="actual-slot-host-and-independent-verifier"
 RunChecked {& $runtime -I -B "$bundle\external-runner\native_driver.py" supervise --bundle $bundle --precommit-sha256 $ExpectedExternalPrecommitSha --freeze-bundle $FrozenBundleZip --freeze-bundle-sha256 $ExpectedFrozenBundleZipSha --bundle-manifest-sha256 $ExpectedBundleManifestSha --activation $ActivationEnvelope --activation-sha256 $ExpectedActivationSha --slot $Slot --output-root "$OutputRoot\private-actual" --private-root "$OutputRoot\private-supervisor" --safe-root "$OutputRoot\safe"}
} catch {
 if (-not (Test-Path "$OutputRoot\safe")) {New-Item -ItemType Directory "$OutputRoot\safe" | Out-Null}
 @{version="endogenous-public-study-stage-b-failure-v2";slot=$Slot;stage=$phase;failure_class=$_.Exception.GetType().Name;ranking_eligible=$false;score_eligible=$false;no_reroll=$true} | ConvertTo-Json -Compress | Set-Content -Encoding utf8 "$OutputRoot\safe\safe-stage-b-failure.json"
 throw
}
# Only the specific safe aggregate paths in the inert workflow may be uploaded.
