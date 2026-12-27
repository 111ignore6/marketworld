# Native Rust V14 compact-identifier encoder experiment

The optional existing PyO3 Rust kernel already decodes compact V14 columns,
but Python retained the encoder path for `compact_hex_identifiers=True`:
V14 economic trials use that path when sealing. This narrowly extends the
existing native kernel rather than changing trading or wire formats.

The new explicit `COMPACT_HEX_ENCODE_API=1` capability on optional
kernel 0.4.1 covers the existing compact scalar/column tags exactly:
uniform lower/upper hexadecimal strings, mixed column case and null
presence bitmaps, and dictionary/plain mixed text with exact fallback for
nonhex, mixed-case-in-one-string, Unicode and blobs. The old encoder call
and wire version are retained. Older native wheels continue to use the
existing Python compact encoder; the Python backend remains unchanged
and default. A supported native error does not silently fall back.
The native encoder validates expanded input/shape bounds before moving
owned data across the GIL boundary.

Native Windows test requires a built 0.4.1 kernel, compares old Python and
new Rust bytes over explicit and randomized columns, then performs two full
independent original-scale V14 economic trials using identical synthetic
fixture credentials, actual 20-firm/100-background continuous history and
180 real decisions from the same deterministic in-process execution policy. Both bounded arms are attempted
even upon failure. It verifies canonical business actions, recovered state,
scores and liquidation, and records actual native compact invocation counts.
The same reference arm's real decoded range rows are also encoded back to
identical compact bytes, with alternating order and CPU/wall timing. Only
the public aggregate is published; no markets, credentials or private agent
records. Locator remains Python, no durability or storage gates changed.

This is a targeted native storage codec experiment, not a claim that Rust
will eliminate Windows FULL-commit latency. Local cloud Python tests
exercise the reference and old-ABI fallback; no local Rust compiler was
available, so the new capability requires native Windows build and tests.

The first native workflow (52113803989) built the Rust wheel and passed all
targeted differential tests, but neither full economic arm passed startup:
Python raised OSError before matching, Rust sqlite OperationalError during
genesis, with zero native compact invocations. Preserve both failed arms;
this is not codec performance evidence. The follow-up uses a distinct short
private temporary workspace, an explicit FULL/DELETE SQLite preflight, and
a deterministic in-process execution policy to remove unrelated subprocess
startup and transport effects from this storage benchmark. Both arms keep
the original 300s/1GiB trial guards, and report only safe phase and numeric
OS/SQLite error identifiers if startup fails. External entrant acceptance is
covered by separate actual HTTP/JSONL workflow evidence.
