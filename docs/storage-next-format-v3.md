# Storage Next sealed-range format v3

Status: opt-in experimental sealed-range format. It reuses the v2 hashless
reconstruction contract and adds exact binary encoding for 128-character
hexadecimal strings. It does not change the SQLite schema version or archive
format.

## Wire contract

Range block version 3 uses the distinct digest domain
`marketworld-sealed-range-v3\0`. Its timeline and trade columns retain the
existing v2 field order, row limits, compression labels, frame bounds, block
metadata, and exact hash reconstruction rules. The only additional scalar
encodings are:

| Tag | Value | Payload |
| --- | --- | --- |
| `0x04` | 128 ASCII lowercase hexadecimal characters | Exactly 64 decoded bytes |
| `0x05` | 128 ASCII uppercase hexadecimal characters | Exactly 64 decoded bytes |

Readers reconstruct the original lowercase or uppercase spelling before
logical hash-chain verification. Strings with mixed case, other lengths, or
non-hexadecimal characters retain the v2 UTF-8 scalar encoding, preserving
their exact original value. Numeric-only hexadecimal strings use tag `0x04`;
their spelling is unchanged by that choice.

Column encoding uses column tags `0x04` and `0x05` when every non-null value is
uniformly lowercase or uppercase hex, respectively. A one-bit-per-row presence
map distinguishes NULL values; the 64-byte values follow in row order. Column
tag `0x06` handles a column whose identifiers are individually all-lowercase
or all-uppercase but use both cases across rows. Its two-bit-per-row codes are
`0=NULL`, `1=lowercase`, and `2=uppercase`; code `3` is invalid. Mixed-case
characters within an identifier use the generic UTF-8 column representation.

Tags `0x04` and `0x05` are accepted only while decoding range version 3. V1
and v2 bytes and digest domains remain unchanged. Archive v1/v2 encodings do
not use these scalar tags. Unknown block or scalar versions fail closed.

## Construction and compatibility

The opt-in APIs are `build_range`, `build_hot_range`,
`build_hybrid_direct`, `GroupWriter.seal`, `GroupWriter.prepare_seal`, and the
V10 operator `--compact-hex-identifiers` option. The option requires
`omit_chain_hashes=True`; otherwise construction is rejected. The encoding is
lossless and does not remove or rewrite source V8/V10 evidence. V11 and V12
migrations carry the versioned block bytes forward unchanged.

Readers must support range version 3 before opening a candidate that contains
it. This is a block-format compatibility change, not a SQLite user-version
migration. V12 remains read-only, and the new range format remains opt-in
until high-entropy million-action size, recovery, memory, and cross-platform
gates pass.

The optional range codec label `zstd-19` selects Zstandard level 19 and is
recorded in each range block so readers can use the same decoder. The archive
v1/v2 codec table and numeric tags remain unchanged. Level 19 is not the
default: small payload probes show substantially higher encode CPU for a modest
size gain. The million-action certification compares storage and elapsed time
before this policy is considered for any broader use.

Online million-action acceptance requires both the writable V10 candidate and
the run-ID-free V11 candidate to retain no more than 20% of the matched V8
file family (at least 80% reduction), with exact independent recovery and
unchanged V8 source bytes. Keep the V10 below-50% control as a diagnostic gate,
and cap sampled workspace at 1,000,000,000 bytes. The 11.9% result in the local
engine screen used only 4,000 durable actions and does not satisfy or measure
this million-action target.

## Integrity limits

Each block digest authenticates the exact v3 payload bytes under the new
domain. Hashless decoding reconstructs `previous_hash` and `event_hash` from
the original identifier strings and event/trade evidence, then checks the
block head and the full run chain through the existing recovery path. The
encoding does not change locator fingerprints, source evidence, event hash
semantics, durability, or external anchor key custody. A trusted external
anchor is still required to detect coordinated rewriting of an entire
candidate.
