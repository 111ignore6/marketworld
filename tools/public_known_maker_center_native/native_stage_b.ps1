# INERT SOURCE-ONLY Stage B. No market/dispatch prior to root exact approval.
param(
 [Parameter(Mandatory=$true)][string]$FrozenBundleZip,
 [Parameter(Mandatory=$true)][string]$ExpectedFrozenBundleZipSha,
 [Parameter(Mandatory=$true)][string]$ExpectedBundleManifestSha,
 [Parameter(Mandatory=$true)][string]$ExpectedExternalPrecommitSha,
 [Parameter(Mandatory=$true)][string]$ActivationEnvelope,
 [Parameter(Mandatory=$true)][string]$ExpectedActivationSha,
 [Parameter(Mandatory=$true)][string]$OutputRoot
)
$ErrorActionPreference="Stop"
$RuntimeLockSha="e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
$HostCommit="f807da5a6dd4ced4bc87ba3072a43de9f44025eb"
$HostTree="be9041189658aaed17ef486aa34cc4adf4676b17"
$HarnessCommit="9f0f06f8f1ea667e771d4b86d7d7fee50f622693"
$HarnessTree="44765cd2658df1c4e3eba78b94d58effdeeb212f"
$HarnessMapSha="38ee72735f01af7d0fd20fc508245a25f074185e1a6b19beedf87fd552c956e9"
# Source-capable immutable Stage B; workflow remains inactive pending separate actual root approval.

function RunChecked([scriptblock]$Cmd) { & $Cmd; if ($LASTEXITCODE -ne 0) {throw "external command failed"} }
function CheckSha([string]$Path,[string]$Expected) {
 if ((Get-FileHash $Path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Expected) {throw "exact raw SHA differs"}
}
# Prevent GitHub Actions reruns of an already attempted actual pair.
# External root must authorize exactly one dispatch; this is not a global
# malicious-operator-proof registry, and repeated new runs are prohibited.
if ($env:GITHUB_RUN_ATTEMPT -ne "1") {throw "no rerun of actual pair"}
CheckSha $ActivationEnvelope $ExpectedActivationSha
$act=Get-Content $ActivationEnvelope -Raw | ConvertFrom-Json -AsHashtable
if ($act.version -ne "marketworld-public-known-maker-center-native-activation-v1" -or $act.scope -ne "one-public-known-accelerated-H-mask-only-no-H0-rerun-no-blind-HTTP-LLM-rank" -or $act.external_precommit_sha256 -ne $ExpectedExternalPrecommitSha -or $act.freeze_bundle_sha256 -ne $ExpectedFrozenBundleZipSha -or $act.freeze_bundle_manifest_sha256 -ne $ExpectedBundleManifestSha -or $act.one_H_mask_only -ne $true -or $act.no_H0_actual_rerun -ne $true -or $act.no_reroll -ne $true) {throw "separate exact root Stage B activation differs"}
CheckSha $PSCommandPath $act.native_stage_b_script_sha256
if (Test-Path $OutputRoot) {throw "fresh fixed directory required"}
New-Item -ItemType Directory $OutputRoot | Out-Null
$phase="exact-artifact-preflight"
try {
 $hpath="docs/research/bound-native-qualification-v1"
 if ((git rev-parse "$HostCommit^{tree}") -ne $HostTree) {throw "host tree differs"}
 if ((git rev-parse "$HarnessCommit^{tree}") -ne $HarnessTree) {throw "harness tree differs"}
 RunChecked {git -c core.autocrlf=false -c core.eol=lf archive --format=zip --output="$OutputRoot\harness.zip" $HarnessCommit $hpath}
 Expand-Archive "$OutputRoot\harness.zip" "$OutputRoot\harness"
 $h="$OutputRoot\harness\$hpath"
 CheckSha "$h\harness-input-map.json" $HarnessMapSha
 $map=Get-Content "$h\harness-input-map.json" -Raw | ConvertFrom-Json -AsHashtable
 foreach ($name in $map.Keys) {CheckSha "$h\$name" $map[$name]}
 CheckSha $FrozenBundleZip $ExpectedFrozenBundleZipSha
 CheckSha $ActivationEnvelope $ExpectedActivationSha
 Expand-Archive $FrozenBundleZip "$OutputRoot\bundle"
 $bundle="$OutputRoot\bundle"
 RunChecked {python -I -B "$h\artifact_manifest.py" verify $bundle $ExpectedBundleManifestSha}
 CheckSha "$bundle\runtime-win-cp312-hashes.txt" $RuntimeLockSha
 CheckSha "$bundle\frozen-plan\external-precommit.json" $ExpectedExternalPrecommitSha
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
 $phase="actual-host-and-external-independent-verifier"
 # Actual source-lock, owner activation and exact precommit rechecked inside
 # the pinned driver; native host/verifier source isolated and separately run.
 RunChecked {& $runtime -I -B "$bundle\external-runner\native_mask_driver.py" supervise --freeze-root "$bundle\frozen-plan" --expected-precommit-sha256 $ExpectedExternalPrecommitSha --activation $ActivationEnvelope --expected-activation-sha256 $ExpectedActivationSha --freeze-bundle $FrozenBundleZip --source-zip "$bundle\source.zip" --host-wheel $hostWheel.FullName --wheelhouse "$bundle\wheelhouse" --runtime-hash-lock "$bundle\runtime-win-cp312-hashes.txt" --verifier-dir "$bundle\external-verifier" --prior-helper "$bundle\external-runner\native_driver.py" --archived-safe-zip "$bundle\archived-original-safe.zip" --stage-b-script $PSCommandPath --pair-root "$OutputRoot\private-mask" --private-retention-root "$OutputRoot\private-supervisor" --safe-output-root "$OutputRoot\safe"}
} catch {
 if (-not (Test-Path "$OutputRoot\safe")) {New-Item -ItemType Directory "$OutputRoot\safe" | Out-Null}
 @{version="public-known-native-mask-stage-b-preflight-red-v1";stage=$phase;failure_class=$_.Exception.GetType().Name;ranking_eligible=$false} | ConvertTo-Json -Compress | Set-Content -Encoding utf8 "$OutputRoot\safe\safe-stage-b-failure.json"
 throw
}
# Upload only explicitly enumerated safe result/status/prelaunch/preimport, never DB/logs/traces.
