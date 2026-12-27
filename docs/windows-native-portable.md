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
