# Optional Windows portable Rust block encoder

The ordinary Windows package and its launchers remain Python by default.
This separate, opt-in package includes an already built x64 CPython 3.12 abi3
Rust wheel and installed extension. No Python installation, Rust compiler,
Cargo, build tools, local database server or network setup is required to run
the extracted package. This is not a native rewrite of the exchange;
the native block codec is used in actual compact block encoding/decoding.
The locator stays Python.

Build on Windows x64 with a clean CPython 3.12 installation and uv. The
product builder accepts an exact wheel plus its independently retained SHA256:

    python tools/build_windows.py --output MarketWorld-native-x64.zip --native-wheel marketworld_block_kernel-0.4.1-cp312-abi3-win_amd64.whl --native-wheel-sha256 <64-hex-digest>

The builder copies and checks the wheel before installation, rejects wrong
version/tag, symlinks, unsafe paths and unexpected package members, and
installs offline without dependencies or substitution. The optional ZIP
retains the exact wheel and a manifest containing wheel digest, extension
digest and ABI. Verify the downloaded artifact against its supplied ZIP SHA256.
The normal build without the two flags remains unchanged.

Extract the ZIP and run the existing launchers as usual for the Python codec,
or use the separate native launcher:

    economic-native.cmd --output "native world" --profile standard --scenario information_noise --seed 42 --history-mode continuous-v1 --liquidity-profile notional-v1 --maker-policy inventory-v1 --range-codec zstd-9 --bundled-execution-probe

The bundled execution probe is a genuine external JSONL process using only
published observations. It is a diagnostic, not an investment strategy.
Alternatively provide an external entrant using the ordinary economic options.
The native launcher checks the embedded runtime, exact wheel/extension digest,
and native ABI before startup. Missing/mismatched native components fail
rather than silently falling back. Use `--native-proof <new-file.json>` for
explicit safe instrumentation of actual native compact encode/decode calls.
No proof file or timing instrumentation is added without this option.

Native package acceptance uses an isolated PATH with no system Python/Rust/Cargo
and invalid PYTHONHOME, exercises the actual CMD launcher and 20-company,
100-background continuous 120-day prehistory + 180 formal window simulation,
verifies real entrant trades, native compact calls, durable record counts, final
recovery/compaction and resource bounds. Only aggregate public evidence and
the exact tested optional ZIP are retained. The default ZIP is separately built,
and every old launcher is byte-identical; the optional package itself still
defaults to Python under the old launchers. The native locator, typed operator
settings, default engine promotion, native full extreme and Windows speed gates
are outside this optional packaging acceptance.

## Unified product validation

The optional native product workflow now also triggers on the product branch
`work/economic-market-foundation`. One locked Rust wheel and exact pair of
default/native ZIPs are built and SHA256 committed. The default package and
every ordinary launcher (including any new quickstart) are checked for
absence of native-only artifacts and byte identity between the two packages.
The actual Rust/reference differential tests require the exact ABI before
the package is built. Raw ZIP member names are checked before Windows path
normalization, including malformed backslash and NUL archive headers.

Two independent Windows jobs consume those same ZIPs: the original v1
continuous 20/100 market and an explicit network-accounting-v2 20/100 market
with actual 120-day prehistory, 180 formal decisions, and the same genuine
external execution probe. The v2 run enables the T+2 public statement host;
its own retained statement projection and private network ledger must
independently reconcile. In both arms a **fresh embedded default Python**
process (no Rust codec selected) reopens the Rust-produced sealed database
and checks the same fingerprint, score, liquidation, history and action
counts. The private report, database and any network ledger must retain
their exact SHA256. The actual native invocation/ABI proof still comes from
the native launcher itself. The v2 statement host is validated by the
world's independent projection, not read by the simple execution probe.
Each trial retains its 600s/1 GiB limits, 660s launcher guard and a separate
180s cross-codec replay deadline. No retry. Only safe public aggregate and
the verified native ZIP are published; the candidate archive is explicitly
labeled unverified until both jobs complete. Neither the default Python
package nor ordinary operator settings gain a Rust requirement.

This is a validation of optional native compact encoding and read
compatibility, not a performance benchmark or approval to use
the native locator, combine with experimental checkpoint layouts or switch
the default codec. The prior Windows native portable evidence came from the
isolated experiment source; unified-product native acceptance requires its
own successful exact-commit CI run.
