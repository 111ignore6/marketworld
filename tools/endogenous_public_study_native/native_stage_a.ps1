# INERT Stage A: exact prior isolated runtime; neutral preparation only.
param(
 [Parameter(Mandatory=$true)][string]$PriorRuntimeZip,
 [Parameter(Mandatory=$true)][string]$Design,
 [Parameter(Mandatory=$true)][string]$ExpectedDesignSha,
 [Parameter(Mandatory=$true)][string]$StageAApproval,
 [Parameter(Mandatory=$true)][string]$ExpectedStageAApprovalSha,
 [Parameter(Mandatory=$true)][string]$ExternalRunnerDir,
 [Parameter(Mandatory=$true)][string]$ExternalVerifierDir,
 [Parameter(Mandatory=$true)][string]$ExternalAggregateFile,
 [Parameter(Mandatory=$true)][string]$OutputRoot
)
$ErrorActionPreference="Stop"
$PriorZipSha="28283a2cf8e4794644bbd335c1b908c98da4d6b7dd7cf714bfe465ad57e8f41d"
$PriorManifestSha="f3621d58d392dd39ed14d160e4dc5aa6a8050ed27ca76abe9ffb5b6a00e410f0"
$RuntimeLockSha="e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
$HarnessCommit="9f0f06f8f1ea667e771d4b86d7d7fee50f622693"
$HarnessTree="44765cd2658df1c4e3eba78b94d58effdeeb212f"
$HarnessMapSha="38ee72735f01af7d0fd20fc508245a25f074185e1a6b19beedf87fd552c956e9"
$PriorHelperSha="30d1b703cb388b6766f1f2516db0370c027d8544403c4a7c9fdae9b3096f466f"

function RunChecked([scriptblock]$Cmd) { & $Cmd; if ($LASTEXITCODE -ne 0) {throw "external command failed"} }
function CheckSha([string]$Path,[string]$Expected) {
 if ($Expected -notmatch '^[0-9a-f]{64}$' -or (Get-FileHash $Path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Expected) {throw "exact raw SHA differs"}
}
if ($env:GITHUB_RUN_ATTEMPT -ne "1") {throw "no rerun of public slot preparation"}
CheckSha $Design $ExpectedDesignSha
CheckSha $StageAApproval $ExpectedStageAApprovalSha
$designRecord=Get-Content $Design -Raw | ConvertFrom-Json -AsHashtable
$approval=Get-Content $StageAApproval -Raw | ConvertFrom-Json -AsHashtable
$hostCommit=$designRecord.source_commit
$hostTree=$designRecord.source_tree
if ($approval.version -ne "endogenous-public-study-native-stage-a-approval-v2" -or $approval.scope -ne "four-public-slots-nominal-fee-source-no-exchange" -or $approval.design_sha256 -ne $ExpectedDesignSha -or $approval.source_commit -ne $hostCommit -or $approval.source_tree -ne $hostTree -or $approval.prior_runtime_zip_sha256 -ne $PriorZipSha -or $approval.prior_runtime_manifest_sha256 -ne $PriorManifestSha -or $approval.runtime_hash_lock_sha256 -ne $RuntimeLockSha -or $approval.stage_b_authorized -ne $false -or $approval.no_exchange_no_DB -ne $true -or $approval.no_reroll -ne $true) {throw "exact Stage A approval differs"}
CheckSha $PSCommandPath $approval.runner_files_sha256["native_stage_a.ps1"]
CheckSha "$ExternalRunnerDir\prior_native_driver.py" $PriorHelperSha
foreach ($name in $approval.runner_files_sha256.Keys) {CheckSha "$ExternalRunnerDir\$name" $approval.runner_files_sha256[$name]}
foreach ($name in $approval.verifier_files_sha256.Keys) {CheckSha "$ExternalVerifierDir\$name" $approval.verifier_files_sha256[$name]}
CheckSha $ExternalAggregateFile $approval.aggregate_reducer_sha256
if (Test-Path $OutputRoot) {throw "fresh fixed directory required"}
New-Item -ItemType Directory $OutputRoot | Out-Null
$bundle="$OutputRoot\bundle"
New-Item -ItemType Directory $bundle,"$bundle\host","$bundle\external-runner","$bundle\external-verifier","$bundle\external-aggregate" | Out-Null
$hpath="docs/research/bound-native-qualification-v1"
if ((git rev-parse "$hostCommit^{tree}") -ne $hostTree) {throw "host tree differs"}
if ((git rev-parse "$HarnessCommit^{tree}") -ne $HarnessTree) {throw "harness tree differs"}
if ((git rev-parse "$($approval.design_commit)^{commit}") -ne $approval.design_commit) {throw "independent published design commit absent"}
RunChecked {git -c core.autocrlf=false -c core.eol=lf archive --format=zip --output="$OutputRoot\harness.zip" $HarnessCommit $hpath}
Expand-Archive "$OutputRoot\harness.zip" "$OutputRoot\harness"
$h="$OutputRoot\harness\$hpath"
CheckSha "$h\harness-input-map.json" $HarnessMapSha
$map=Get-Content "$h\harness-input-map.json" -Raw | ConvertFrom-Json -AsHashtable
foreach ($name in $map.Keys) {CheckSha "$h\$name" $map[$name]}
RunChecked {python -I -B -c "import sys,platform;assert sys.version_info[:3]==(3,12,10) and platform.system()=='Windows' and platform.machine().lower() in ('amd64','x86_64')"}
CheckSha $PriorRuntimeZip $PriorZipSha
Expand-Archive $PriorRuntimeZip "$OutputRoot\prior"
$prior="$OutputRoot\prior"
RunChecked {python -I -B "$h\artifact_manifest.py" verify $prior $PriorManifestSha}
CheckSha "$prior\runtime-win-cp312-hashes.txt" $RuntimeLockSha
Copy-Item "$prior\builder-lock.txt","$prior\runtime-win-cp312-hashes.txt","$prior\prior-runtime-win-cp312-hashes.txt" $bundle
Copy-Item -Recurse "$prior\builder-wheelhouse","$prior\wheelhouse" $bundle
if ((Get-ChildItem "$bundle\wheelhouse" -File).Count -ne 20) {throw "runtime wheel count differs"}
RunChecked {git -c core.autocrlf=false -c core.eol=lf archive --format=zip --output="$bundle\source.zip" $hostCommit}
Expand-Archive "$bundle\source.zip" "$OutputRoot\raw-source"
RunChecked {python -m venv --copies "$OutputRoot\builder"}
$builder="$OutputRoot\builder\Scripts\python.exe"
RunChecked {& $builder -m pip install --require-hashes --no-deps --no-index --find-links "$bundle\builder-wheelhouse" -r "$bundle\builder-lock.txt"}
RunChecked {& $builder -m pip check}
RunChecked {& $builder -m pip wheel --no-index --no-build-isolation --no-deps --wheel-dir "$bundle\host" "$OutputRoot\raw-source"}
$hostWheel=Get-ChildItem "$bundle\host\*.whl"
if ($hostWheel.Count -ne 1) {throw "exactly one actual host wheel"}
RunChecked {& $builder -I -B "$h\dependency_closure.py" $hostWheel.FullName "$bundle\wheelhouse" "$bundle\prior-runtime-win-cp312-hashes.txt" "$bundle\runtime-win-cp312-hashes.txt" "$bundle\safe-dependency-closure.json"}
RunChecked {python -I -B "$h\artifact_manifest.py" expected $bundle $hostCommit $hostTree $RuntimeLockSha}
RunChecked {python -I -B "$h\artifact_manifest.py" preinstall $bundle}
RunChecked {python -m venv --copies --without-pip "$OutputRoot\runtime"}
$runtime="$OutputRoot\runtime\Scripts\python.exe"
RunChecked {python -m pip --python $runtime install --require-hashes --no-deps --no-index --no-compile --find-links "$bundle\wheelhouse" -r "$bundle\runtime-win-cp312-hashes.txt"}
RunChecked {python -m pip --python $runtime install --no-index --no-deps --no-compile $hostWheel.FullName}
RunChecked {python -m pip --python $runtime check}
RunChecked {python -I -B "$h\artifact_manifest.py" preimport $bundle "$OutputRoot\runtime\Lib\site-packages\marketworld" "$bundle\safe-preimport.json"}
foreach ($name in $approval.runner_files_sha256.Keys) {Copy-Item "$ExternalRunnerDir\$name" "$bundle\external-runner\$name"}
foreach ($name in $approval.verifier_files_sha256.Keys) {Copy-Item "$ExternalVerifierDir\$name" "$bundle\external-verifier\$name"}
Copy-Item $ExternalAggregateFile "$bundle\external-aggregate\aggregate_endogenous_public_study_v2.py"
$specSha=(Get-FileHash "$bundle\expected-artifacts.json" -Algorithm SHA256).Hash.ToLowerInvariant()
# First seed derivation happens inside the exact reviewed driver AFTER all source/approval gates;
# nominal and fee commitment only, no exchange or database.
RunChecked {& $runtime -I -B "$bundle\external-runner\native_driver.py" freeze --bundle $bundle --design $Design --design-sha256 $ExpectedDesignSha --approval $StageAApproval --approval-sha256 $ExpectedStageAApprovalSha --spec-sha256 $specSha --template "$OutputRoot\raw-source\tools\exam_stimulus_known_demo.json"}
$manifestSha= & python -I -B "$h\artifact_manifest.py" seal $bundle
if ($LASTEXITCODE -ne 0) {throw "exact four-slot freeze bundle seal failed"}
Write-Output "bundle-manifest-sha256=$manifestSha"
