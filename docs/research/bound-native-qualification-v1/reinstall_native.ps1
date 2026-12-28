# INERT Stage B0/B1 common helper. Download retained Stage A exact artifact into
# fresh $env:RUNNER_TEMP\mw-bound-native-v1\bundle before calling.
param(
  [Parameter(Mandatory=$true)][string]$HarnessCommit,
  [Parameter(Mandatory=$true)][string]$HarnessTree,
  [Parameter(Mandatory=$true)][string]$HarnessMapSha,
  [Parameter(Mandatory=$true)][string]$ApprovedBundleManifestSha,
  [Parameter(Mandatory=$true)][string]$ApprovedSourceLockSha
)
$ErrorActionPreference="Stop"
function InvokeChecked([scriptblock]$Cmd) { & $Cmd; if ($LASTEXITCODE -ne 0) { throw "external command failed" } }
function CheckSha([string]$Path,[string]$Expected) {
  if ((Get-FileHash $Path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Expected) {throw "raw file SHA differs: $Path"}
}
$root="$env:RUNNER_TEMP\mw-bound-native-v1"
$bundle="$root\bundle"
if (!(Test-Path $bundle) -or (Test-Path "$root\runtime") -or (Test-Path "$root\harness")) {throw "fresh runtime/harness and retained bundle required"}
if ((git rev-parse "$HarnessCommit^{tree}") -ne $HarnessTree) {throw "harness tree differs"}
$hpath="docs/research/bound-native-qualification-v1"
InvokeChecked {git -c core.autocrlf=false -c core.eol=lf archive --format=zip --output="$root\harness.zip" $HarnessCommit $hpath}
Expand-Archive "$root\harness.zip" "$root\harness"
$h="$root\harness\$hpath"
CheckSha "$h\harness-input-map.json" $HarnessMapSha
$map=Get-Content "$h\harness-input-map.json" -Raw | ConvertFrom-Json -AsHashtable
foreach ($name in $map.Keys) {CheckSha "$h\$name" $map[$name]}
InvokeChecked {python -I -B -c "import sys,platform;assert sys.version_info[:3]==(3,12,10) and platform.system()=='Windows' and platform.machine().lower() in ('amd64','x86_64')"}
InvokeChecked {python -I -B "$h\artifact_manifest.py" verify $bundle $ApprovedBundleManifestSha}
CheckSha "$bundle\runtime-source-lock.json" $ApprovedSourceLockSha
CheckSha "$bundle\runtime-win-cp312-hashes.txt" "e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
InvokeChecked {python -I -B "$h\artifact_manifest.py" preinstall $bundle}
$hostWheel=(Get-ChildItem "$bundle\host\*.whl").FullName
InvokeChecked {python -m venv --copies --without-pip "$root\runtime"}
$runtime="$root\runtime\Scripts\python.exe"
InvokeChecked {python -m pip --python $runtime install --require-hashes --no-deps --no-index --no-compile --find-links "$bundle\wheelhouse" -r "$bundle\runtime-win-cp312-hashes.txt"}
InvokeChecked {python -m pip --python $runtime install --no-deps --no-index --no-compile $hostWheel}
InvokeChecked {python -m pip --python $runtime check}
InvokeChecked {python -I -B "$h\artifact_manifest.py" preimport $bundle "$root\runtime\Lib\site-packages\marketworld" "$root\safe-preimport.json"}
InvokeChecked {& $runtime -I -B "$h\freeze_runtime_v1.py" $bundle --expected-existing-lock-sha $ApprovedSourceLockSha | Set-Content -Encoding utf8 "$root\safe-source-admission.json"}
# No market. Stage B0 derive commitments with exact known fixture, or B1 compare
# independently root-approved commitments and invoke explicit neutral launcher.
