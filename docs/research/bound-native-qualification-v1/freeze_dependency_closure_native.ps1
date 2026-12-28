# Separate no-market dependency-closure diagnostic only. Not a market or StageB approval.
# Checkout is a Git object transport only. Never execute frozen checkout files.
param(
  [Parameter(Mandatory=$true)][string]$HostCommit,
  [Parameter(Mandatory=$true)][string]$HostTree,
  [Parameter(Mandatory=$true)][string]$HarnessCommit,
  [Parameter(Mandatory=$true)][string]$HarnessTree,
  [Parameter(Mandatory=$true)][string]$HarnessMapSha
)
$ErrorActionPreference="Stop"
function InvokeChecked([scriptblock]$Cmd) { & $Cmd; if ($LASTEXITCODE -ne 0) { throw "external command failed" } }
function CheckSha([string]$Path,[string]$Expected) {
  if ((Get-FileHash $Path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Expected) {throw "raw file SHA differs: $Path"}
}
$root="$env:RUNNER_TEMP\mw-bound-native-v1"
if (Test-Path $root) {throw "fresh fixed directory required"}
New-Item -ItemType Directory $root | Out-Null
$bundle="$root\bundle"
New-Item -ItemType Directory $bundle,"$bundle\host","$bundle\wheelhouse","$bundle\builder-wheelhouse" | Out-Null
$hpath="docs/research/bound-native-qualification-v1"
if ((git rev-parse "$HostCommit^{tree}") -ne $HostTree) {throw "host tree differs"}
if ((git rev-parse "$HarnessCommit^{tree}") -ne $HarnessTree) {throw "harness tree differs"}
InvokeChecked {git -c core.autocrlf=false -c core.eol=lf archive --format=zip --output="$root\harness.zip" $HarnessCommit $hpath}
Expand-Archive "$root\harness.zip" "$root\harness"
$h="$root\harness\$hpath"
CheckSha "$h\harness-input-map.json" $HarnessMapSha
$map=Get-Content "$h\harness-input-map.json" -Raw | ConvertFrom-Json -AsHashtable
foreach ($name in $map.Keys) {CheckSha "$h\$name" $map[$name]}
InvokeChecked {python -I -B -c "import sys,platform;assert sys.version_info[:3]==(3,12,10) and platform.system()=='Windows' and platform.machine().lower() in ('amd64','x86_64')"}
# Retain the one raw source archive. No rebuild in B.
InvokeChecked {git -c core.autocrlf=false -c core.eol=lf archive --format=zip --output="$bundle\source.zip" $HostCommit}
Expand-Archive "$bundle\source.zip" "$root\raw-source"
# Runtime binary requirements exact prior approved native Win cp312 graph.
$lockCommit="60205c435224d398a17c004b21af48a67895a09c"
$lockPath="docs/research/pr63-actor-refresh-runtime-lock-native-proof/runtime-win-cp312-hashes.txt"
$priorLockSha="54889ddff7bdfe8f2d4801b83bae2ecbf668ce87c690d45116bdc3577533783c"
$runtimeLockSha="e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
InvokeChecked {git -c core.autocrlf=false -c core.eol=lf archive --format=zip --output="$root\runtime-lock.zip" $lockCommit $lockPath}
Expand-Archive "$root\runtime-lock.zip" "$root\runtime-lock"
Copy-Item "$root\runtime-lock\$lockPath" "$bundle\prior-runtime-win-cp312-hashes.txt"
CheckSha "$bundle\prior-runtime-win-cp312-hashes.txt" $priorLockSha
Copy-Item "$h\runtime-win-cp312-hashes-v2.txt" "$bundle\runtime-win-cp312-hashes.txt"
CheckSha "$bundle\runtime-win-cp312-hashes.txt" $runtimeLockSha
# One trusted no-market builder resolution of pyproject declared hatchling>=1.25.
# Capture actual binary wheels BEFORE installation, then build offline from them.
InvokeChecked {python -m pip download --only-binary=:all: --dest "$bundle\builder-wheelhouse" "hatchling>=1.25"}
InvokeChecked {python -I -B "$h\artifact_manifest.py" build-lock "$bundle\builder-wheelhouse" "$bundle\builder-lock.txt"}
InvokeChecked {python -m venv --copies "$root\builder"}
$builder="$root\builder\Scripts\python.exe"
InvokeChecked {& $builder -m pip install --require-hashes --no-deps --no-index --find-links "$bundle\builder-wheelhouse" -r "$bundle\builder-lock.txt"}
InvokeChecked {& $builder -m pip check}
InvokeChecked {& $builder -m pip wheel --no-index --no-build-isolation --no-deps --wheel-dir "$bundle\host" "$root\raw-source"}
# No runtime dependency resolver drift. Retain exact wheels and use offline install.
InvokeChecked {python -m pip download --require-hashes --no-deps --only-binary=:all: --dest "$bundle\wheelhouse" -r "$bundle\runtime-win-cp312-hashes.txt"}
$hostWheel=(Get-ChildItem "$bundle\host\*.whl").FullName
# Independent actual host+all20 binary METADATA and Windows marker evaluation BEFORE runtime install.
InvokeChecked {& $builder -I -B "$h\dependency_closure.py" $hostWheel "$bundle\wheelhouse" "$bundle\prior-runtime-win-cp312-hashes.txt" "$bundle\runtime-win-cp312-hashes.txt" "$bundle\safe-dependency-closure.json"}
InvokeChecked {python -I -B "$h\artifact_manifest.py" expected $bundle $HostCommit $HostTree $runtimeLockSha}
InvokeChecked {python -I -B "$h\artifact_manifest.py" preinstall $bundle}
InvokeChecked {python -m venv --copies --without-pip "$root\runtime"}
$runtime="$root\runtime\Scripts\python.exe"
InvokeChecked {python -m pip --python $runtime install --require-hashes --no-deps --no-index --no-compile --find-links "$bundle\wheelhouse" -r "$bundle\runtime-win-cp312-hashes.txt"}
InvokeChecked {python -m pip --python $runtime install --no-index --no-deps --no-compile $hostWheel}
InvokeChecked {python -m pip --python $runtime check}
# Before importing MarketWorld: compare all raw package files with exact host/installed.
InvokeChecked {python -I -B "$h\artifact_manifest.py" preimport $bundle "$root\runtime\Lib\site-packages\marketworld" "$bundle\safe-preimport.json"}
# This installed source gate creates external raw canonical lock and verifies it, no exchange.
InvokeChecked {& $runtime -I -B "$h\freeze_runtime_v1.py" $bundle | Set-Content -Encoding utf8 "$bundle\safe-source-admission.json"}
# Record exact builder/runtime versions separately; no claim of prior builder graph.
InvokeChecked {& $builder -m pip list --format=json | Set-Content -Encoding utf8 "$bundle\builder-installed-inventory.json"}
$manifestSha= & python -I -B "$h\artifact_manifest.py" seal $bundle
if ($LASTEXITCODE -ne 0) {throw "bundle seal failed"}
Write-Output "bundle-manifest-sha256=$manifestSha"
# Upload only diagnostic retained bundle (public artifacts+safe provenance), no market or private inputs. Root independently decides future StageA approval.
