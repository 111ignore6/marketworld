# INERT source-only known-material A-only technical reproduction freeze.
param(
 [Parameter(Mandatory=$true)][string]$PriorRuntimeZip,
 [Parameter(Mandatory=$true)][string]$Design,
 [Parameter(Mandatory=$true)][string]$ExpectedDesignSha,
 [Parameter(Mandatory=$true)][string]$Approval,
 [Parameter(Mandatory=$true)][string]$ExpectedApprovalSha,
 [Parameter(Mandatory=$true)][string]$RunnerDir,
 [Parameter(Mandatory=$true)][string]$VerifierDir,
 [Parameter(Mandatory=$true)][string]$OriginDesign,
 [Parameter(Mandatory=$true)][string]$OriginBlock,
 [Parameter(Mandatory=$true)][string]$OriginAStatus,
 [Parameter(Mandatory=$true)][string]$OriginWaveStatus,
 [Parameter(Mandatory=$true)][string]$OutputRoot
)
$ErrorActionPreference="Stop"
$PriorZipSha="28283a2cf8e4794644bbd335c1b908c98da4d6b7dd7cf714bfe465ad57e8f41d"
$PriorManifestSha="f3621d58d392dd39ed14d160e4dc5aa6a8050ed27ca76abe9ffb5b6a00e410f0"
$RuntimeLockSha="e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
$HarnessCommit="9f0f06f8f1ea667e771d4b86d7d7fee50f622693"
$HarnessTree="44765cd2658df1c4e3eba78b94d58effdeeb212f"
$HarnessMapSha="38ee72735f01af7d0fd20fc508245a25f074185e1a6b19beedf87fd552c956e9"
function RunChecked([scriptblock]$Cmd) { & $Cmd; if ($LASTEXITCODE -ne 0) {throw "external command failed"} }
function CheckSha([string]$Path,[string]$Expected) {
 if ($Expected -notmatch '^[0-9a-f]{64}$' -or (Get-FileHash $Path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Expected) {throw "exact raw SHA differs"}
}
if ($env:GITHUB_ACTIONS -ne "true" -or $env:GITHUB_RUN_ATTEMPT -ne "1") {throw "hosted attempt1 only"}
CheckSha $Design $ExpectedDesignSha
CheckSha $Approval $ExpectedApprovalSha
$d=Get-Content $Design -Raw | ConvertFrom-Json -AsHashtable
$a=Get-Content $Approval -Raw | ConvertFrom-Json -AsHashtable
$hc=$d.source_commit;$ht=$d.source_tree
if ($a.version -ne "marketworld-endogenous-local-A-technical-reproduction-freeze-approval-v2" -or $a.scope -ne "one-A-only-known-material-technical-reproduction" -or $a.design_sha256 -ne $ExpectedDesignSha -or $a.source_commit -ne $hc -or $a.source_tree -ne $ht -or $a.no_exchange_no_DB -ne $true -or $a.no_launch -ne $true -or $a.no_new_seed_or_key -ne $true -or $a.no_original_cohort_replacement -ne $true -or $a.technical_reproduction_only -ne $true) {throw "exact separate no-exchange approval differs"}
CheckSha $OriginDesign "b6ce93bb0375ac4d1d6118c45a903ed70a6306e964091a77b6c6e6a7adcd5464"
CheckSha $OriginBlock "717404721d62ef213bbd671479f81dbaae677cb6a5d075f2e33f538274904ae9"
CheckSha $OriginAStatus "305fe89ecab1bbb730f1792cc14a7f912da6845495832a4233fe41dd47528376"
CheckSha $OriginWaveStatus "53cf4fe21d7f6c58275682a0382394526443b2f9c079f80cadee521b578d9440"
CheckSha $PSCommandPath $a.runner_files_sha256["native_diagnostic_freeze.ps1"]
foreach ($name in $a.runner_files_sha256.Keys) {CheckSha "$RunnerDir\$name" $a.runner_files_sha256[$name]}
foreach ($name in $a.verifier_files_sha256.Keys) {CheckSha "$VerifierDir\$name" $a.verifier_files_sha256[$name]}
if (Test-Path $OutputRoot) {throw "fresh preparation path required"}
New-Item -ItemType Directory $OutputRoot | Out-Null
$bundle="$OutputRoot\bundle"
New-Item -ItemType Directory $bundle,"$bundle\host","$bundle\external-runner","$bundle\external-verifier" | Out-Null
$hpath="docs/research/bound-native-qualification-v1"
if ((git rev-parse "$hc^{tree}") -ne $ht -or (git rev-parse "$HarnessCommit^{tree}") -ne $HarnessTree) {throw "exact host/harness tree differs"}
if ((git rev-parse "$($a.design_commit)^{commit}") -ne $a.design_commit) {throw "published design unavailable"}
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
RunChecked {git -c core.autocrlf=false -c core.eol=lf archive --format=zip --output="$bundle\source.zip" $hc}
Expand-Archive "$bundle\source.zip" "$OutputRoot\raw-source"
RunChecked {python -m venv --copies "$OutputRoot\builder"}
$builder="$OutputRoot\builder\Scripts\python.exe"
RunChecked {& $builder -m pip install --require-hashes --no-deps --no-index --find-links "$bundle\builder-wheelhouse" -r "$bundle\builder-lock.txt"}
RunChecked {& $builder -m pip check}
RunChecked {& $builder -m pip wheel --no-index --no-build-isolation --no-deps --wheel-dir "$bundle\host" "$OutputRoot\raw-source"}
$hostWheel=Get-ChildItem "$bundle\host\*.whl"
if ($hostWheel.Count -ne 1) {throw "exactly one host wheel"}
RunChecked {& $builder -I -B "$h\dependency_closure.py" $hostWheel.FullName "$bundle\wheelhouse" "$bundle\prior-runtime-win-cp312-hashes.txt" "$bundle\runtime-win-cp312-hashes.txt" "$bundle\safe-dependency-closure.json"}
RunChecked {python -I -B "$h\artifact_manifest.py" expected $bundle $hc $ht $RuntimeLockSha}
RunChecked {python -I -B "$h\artifact_manifest.py" preinstall $bundle}
RunChecked {python -m venv --copies --without-pip "$OutputRoot\runtime"}
$runtime="$OutputRoot\runtime\Scripts\python.exe"
RunChecked {python -m pip --python $runtime install --require-hashes --no-deps --no-index --no-compile --find-links "$bundle\wheelhouse" -r "$bundle\runtime-win-cp312-hashes.txt"}
RunChecked {python -m pip --python $runtime install --no-index --no-deps --no-compile $hostWheel.FullName}
RunChecked {python -m pip --python $runtime check}
RunChecked {python -I -B "$h\artifact_manifest.py" preimport $bundle "$OutputRoot\runtime\Lib\site-packages\marketworld" "$bundle\safe-preimport.json"}
foreach ($name in $a.runner_files_sha256.Keys) {Copy-Item "$RunnerDir\$name" "$bundle\external-runner\$name"}
foreach ($name in $a.verifier_files_sha256.Keys) {Copy-Item "$VerifierDir\$name" "$bundle\external-verifier\$name"}
RunChecked {& $runtime -I -B "$bundle\external-runner\local_launch.py" freeze --bundle $bundle --design $Design --design-sha256 $ExpectedDesignSha --approval $Approval --approval-sha256 $ExpectedApprovalSha --template "$OutputRoot\raw-source\tools\exam_stimulus_known_demo.json" --origin-design $OriginDesign --origin-block $OriginBlock --origin-A-status $OriginAStatus --origin-wave-status $OriginWaveStatus}
$manifestSha= & python -I -B "$h\artifact_manifest.py" seal $bundle
if ($LASTEXITCODE -ne 0) {throw "exact local block freeze manifest seal failed"}
Write-Output "bundle-manifest-sha256=$manifestSha"
