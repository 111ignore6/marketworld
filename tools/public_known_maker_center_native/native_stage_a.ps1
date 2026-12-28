# INERT SOURCE-ONLY H-mask Stage A. No exchange/DB/market.
param(
 [Parameter(Mandatory=$true)][string]$PriorRuntimeZip,
 [Parameter(Mandatory=$true)][string]$ExternalNativeDriver,
 [Parameter(Mandatory=$true)][string]$ExpectedNativeDriverSha,
 [Parameter(Mandatory=$true)][string]$PriorHelper,
 [Parameter(Mandatory=$true)][string]$ExternalStageBScript,
 [Parameter(Mandatory=$true)][string]$ExternalVerifierDir,
 [Parameter(Mandatory=$true)][string]$ArchivedSafeZip,
 [Parameter(Mandatory=$true)][string]$StageAApproval,
 [Parameter(Mandatory=$true)][string]$ExpectedStageAApprovalSha,
 [Parameter(Mandatory=$true)][string]$OutputRoot
)
$ErrorActionPreference="Stop"
# Exact prior retained Stage12 bundle and source/host identity, not a replacement artifact.
$PriorZipSha="28283a2cf8e4794644bbd335c1b908c98da4d6b7dd7cf714bfe465ad57e8f41d"
$PriorManifestSha="f3621d58d392dd39ed14d160e4dc5aa6a8050ed27ca76abe9ffb5b6a00e410f0"
$RuntimeLockSha="e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
$HostCommit="f807da5a6dd4ced4bc87ba3072a43de9f44025eb"
$HostTree="be9041189658aaed17ef486aa34cc4adf4676b17"
$HarnessCommit="9f0f06f8f1ea667e771d4b86d7d7fee50f622693"
$HarnessTree="44765cd2658df1c4e3eba78b94d58effdeeb212f"
$HarnessMapSha="38ee72735f01af7d0fd20fc508245a25f074185e1a6b19beedf87fd552c956e9"
# Independent externally approved canonical no-market envelope mandatory. The actual workflow is still inert outside .github/workflows.

function RunChecked([scriptblock]$Cmd) { & $Cmd; if ($LASTEXITCODE -ne 0) {throw "external command failed"} }
function CheckSha([string]$Path,[string]$Expected) {
 if ((Get-FileHash $Path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Expected) {throw "exact raw SHA differs"}
}
CheckSha $StageAApproval $ExpectedStageAApprovalSha
$approval=Get-Content $StageAApproval -Raw | ConvertFrom-Json -AsHashtable
if ($approval.version -ne "marketworld-public-known-maker-center-native-stage-a-approval-v1" -or $approval.scope -ne "known-public-H-mask-no-exchange-no-DB-freeze-only" -or $approval.host_source_commit -ne $HostCommit -or $approval.host_source_tree -ne $HostTree -or $approval.prior_runtime_zip_sha256 -ne $PriorZipSha -or $approval.prior_runtime_manifest_sha256 -ne $PriorManifestSha -or $approval.runtime_hash_lock_sha256 -ne $RuntimeLockSha -or $approval.native_driver_sha256 -ne $ExpectedNativeDriverSha -or $approval.stage_b_authorized -ne $false -or $approval.no_exchange_no_DB -ne $true) {throw "exact root Stage A H-mask no-market approval differs"}
CheckSha $PSCommandPath $approval.native_stage_a_script_sha256
CheckSha $ExternalStageBScript $approval.native_stage_b_script_sha256
CheckSha $ExternalNativeDriver $ExpectedNativeDriverSha
CheckSha $PriorHelper "30d1b703cb388b6766f1f2516db0370c027d8544403c4a7c9fdae9b3096f466f"
CheckSha $ArchivedSafeZip "dcd5d09508a0921e0f0bb4da1c339ae977846fe69f30becd91a2ee992902e093"
$verifierMap=@{
 "public_known_hold_pair_metrics_v1.py"=$approval.base_metrics_sha256
 "verify_public_known_hold_pair_v1.py"=$approval.base_verifier_sha256
 "public_known_maker_center_metrics_v1.py"=$approval.metrics_sha256
 "verify_public_known_maker_center_ablation_v1.py"=$approval.verifier_sha256
}
foreach ($name in $verifierMap.Keys) {CheckSha "$ExternalVerifierDir\$name" $verifierMap[$name]}
if (Test-Path $OutputRoot) {throw "fresh fixed directory required"}
New-Item -ItemType Directory $OutputRoot | Out-Null
$bundle="$OutputRoot\bundle"
New-Item -ItemType Directory $bundle,"$bundle\host","$bundle\external-runner","$bundle\external-verifier" | Out-Null
$hpath="docs/research/bound-native-qualification-v1"
if ((git rev-parse "$HostCommit^{tree}") -ne $HostTree) {throw "host tree differs"}
if ((git rev-parse "$HarnessCommit^{tree}") -ne $HarnessTree) {throw "harness tree differs"}
RunChecked {git -c core.autocrlf=false -c core.eol=lf archive --format=zip --output="$OutputRoot\harness.zip" $HarnessCommit $hpath}
Expand-Archive "$OutputRoot\harness.zip" "$OutputRoot\harness"
$h="$OutputRoot\harness\$hpath"
CheckSha "$h\harness-input-map.json" $HarnessMapSha
$map=Get-Content "$h\harness-input-map.json" -Raw | ConvertFrom-Json -AsHashtable
foreach ($name in $map.Keys) {CheckSha "$h\$name" $map[$name]}
RunChecked {python -I -B -c "import sys,platform;assert sys.version_info[:3]==(3,12,10) and platform.system()=='Windows' and platform.machine().lower() in ('amd64','x86_64')"}
# Prior raw ZIP externally obtained exact artifact 18076524963. Verify before extracting.
CheckSha $PriorRuntimeZip $PriorZipSha
Expand-Archive $PriorRuntimeZip "$OutputRoot\prior"
$prior="$OutputRoot\prior"
RunChecked {python -I -B "$h\artifact_manifest.py" verify $prior $PriorManifestSha}
CheckSha "$prior\runtime-win-cp312-hashes.txt" $RuntimeLockSha
# Same exact builder binary dependency closure and same runtime wheel files.
Copy-Item "$prior\builder-lock.txt","$prior\runtime-win-cp312-hashes.txt","$prior\prior-runtime-win-cp312-hashes.txt" $bundle
Copy-Item -Recurse "$prior\builder-wheelhouse","$prior\wheelhouse" $bundle
if ((Get-ChildItem "$bundle\wheelhouse" -File).Count -ne 20) {throw "runtime wheel count differs"}
# Exact fixed host source from raw Git, not checkout CRLF conversion.
RunChecked {git -c core.autocrlf=false -c core.eol=lf archive --format=zip --output="$bundle\source.zip" $HostCommit}
Expand-Archive "$bundle\source.zip" "$OutputRoot\raw-source"
RunChecked {python -m venv --copies "$OutputRoot\builder"}
$builder="$OutputRoot\builder\Scripts\python.exe"
RunChecked {& $builder -m pip install --require-hashes --no-deps --no-index --find-links "$bundle\builder-wheelhouse" -r "$bundle\builder-lock.txt"}
RunChecked {& $builder -m pip check}
RunChecked {& $builder -m pip wheel --no-index --no-build-isolation --no-deps --wheel-dir "$bundle\host" "$OutputRoot\raw-source"}
$hostWheel=Get-ChildItem "$bundle\host\*.whl"
if ($hostWheel.Count -ne 1) {throw "exactly one actual host wheel"}
RunChecked {& $builder -I -B "$h\dependency_closure.py" $hostWheel.FullName "$bundle\wheelhouse" "$bundle\prior-runtime-win-cp312-hashes.txt" "$bundle\runtime-win-cp312-hashes.txt" "$bundle\safe-dependency-closure.json"}
RunChecked {python -I -B "$h\artifact_manifest.py" expected $bundle $HostCommit $HostTree $RuntimeLockSha}
RunChecked {python -I -B "$h\artifact_manifest.py" preinstall $bundle}
# Exact prior isolated runtime shape: no pip metadata in runtime, no pyc.
RunChecked {python -m venv --copies --without-pip "$OutputRoot\runtime"}
$runtime="$OutputRoot\runtime\Scripts\python.exe"
RunChecked {python -m pip --python $runtime install --require-hashes --no-deps --no-index --no-compile --find-links "$bundle\wheelhouse" -r "$bundle\runtime-win-cp312-hashes.txt"}
RunChecked {python -m pip --python $runtime install --no-index --no-deps --no-compile $hostWheel.FullName}
RunChecked {python -m pip --python $runtime check}
RunChecked {python -I -B "$h\artifact_manifest.py" preimport $bundle "$OutputRoot\runtime\Lib\site-packages\marketworld" "$bundle\safe-preimport.json"}
# Only raw exact separately reviewed helper/driver/4 independent sources, old safe artifact.
Copy-Item $ExternalNativeDriver "$bundle\external-runner\native_mask_driver.py"
Copy-Item $PriorHelper "$bundle\external-runner\native_driver.py"
Copy-Item $ArchivedSafeZip "$bundle\archived-original-safe.zip"
foreach ($name in $verifierMap.Keys) {Copy-Item "$ExternalVerifierDir\$name" "$bundle\external-verifier\$name"}
$specSha=(Get-FileHash "$bundle\expected-artifacts.json" -Algorithm SHA256).Hash.ToLowerInvariant()
RunChecked {& $runtime -I -B "$bundle\external-runner\native_mask_driver.py" freeze --source-zip "$bundle\source.zip" --host-wheel $hostWheel.FullName --wheelhouse "$bundle\wheelhouse" --runtime-hash-lock "$bundle\runtime-win-cp312-hashes.txt" --artifact-spec "$bundle\expected-artifacts.json" --expected-artifact-spec-sha256 $specSha --known-stimulus "$OutputRoot\raw-source\tools\exam_stimulus_known_demo.json" --verifier-dir "$bundle\external-verifier" --prior-helper "$bundle\external-runner\native_driver.py" --archived-safe-zip "$bundle\archived-original-safe.zip" --stage-a-script $PSCommandPath --stage-b-script $ExternalStageBScript --stage-a-approval $StageAApproval --expected-stage-a-approval-sha256 $ExpectedStageAApprovalSha --freeze-root "$bundle\frozen-plan"}
$manifestSha= & python -I -B "$h\artifact_manifest.py" seal $bundle
if ($LASTEXITCODE -ne 0) {throw "exact H-mask freeze bundle seal failed"}
Write-Output "bundle-manifest-sha256=$manifestSha"
