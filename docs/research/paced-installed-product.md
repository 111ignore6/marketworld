# Installed paced accelerated research product

Separate optional operator/entrant commands; no change to existing ProductSession,
Start/Batch/ControlServer, standard simulator, or prior packaged release. Full
logical 20/100 market, 120 actual continuous history, 720 market updates and 180
decisions, accelerated without actual 1-hour wait (explicit user preference).
Separate short native real-clock baseline is PR50. This new installed endpoint
version `marketworld-http-paced-accelerated-product-research-v1` is known-seed
engineering demonstration, not held-out LLM ranking or delayed-intent acceptance.

Operator (installed package):
```
marketworld-paced-session ./paced-run --profile v2-scripted
```
`--profile v1` is also supported; the immutable known demonstration fixture is
bundled. Operator stdout first line has scoped entrant URL/token, profile,
endpoint and plan commitment. Only give the external agent URL/token, not
operator workspace or logs. No entrant executable is passed or run by the server;
never expose loopback listener directly to untrusted networks without independently
secured tunnel/OS isolation. Runtime interventions are not allowed in this
precommitted accelerated research profile; ordinary free simulator stays available.

External participant, separately installed or any standard HTTP client:
```
$env:MW_PRODUCT_ENTRANT_TOKEN = "<entrant token>"
marketworld-paced-client $base contract
marketworld-paced-client $base history
marketworld-paced-client $base ready
marketworld-paced-client $base window
marketworld-paced-client $base decision --file decision.json
marketworld-paced-client $base feed --after 0
marketworld-paced-client $base terminal
marketworld-paced-client $base ack --rounds 180
```
For a custom HTTP client, actual decision submission is **POST /decision** with JSON
body `{ "protocol": "marketworld-economic-window-v1", "round": 1,
"observed_revision": 123, "actions": [] }` using the exact current observation
revision (123 is illustrative). Do not force GET merely because a body is
present; incorrect HTTP method returns 405. GET /window only reads.

Use `/history` before ready (409 until actual prehistory built, no premature
start); dataset contains 120 reference and 2400 actual traded bars, nulls where
no trade, reference marks explicitly not traded prices. A protected first decision
carries exact history commitment and route. `/market-feed?after=N` gives at most
32 actually released market boundaries, never a future cursor, distinct market
window and decision round. `/window` requires bearer and contains own account,
open orders and bounded actual fill cursor/previous receipts. Decisions carry
exact observed revision, accepted transport receipt is not execution. Terminal
contains actual account, marked valuation (not guaranteed realizable cash), remaining
own orders, final actual execution receipts and unseen actual fills/cursor across
last three nondecision market ticks; requires actual v1 ACK. Explicit hold is
`actions: []`, missing decision/ack fails, not silently treated as hold.

V2 known precommitted script uses separate 24-window plan; no arbitrary runtime
operator edit; authorized private packet derives from actual accepted immutable
physical command, not future realized outcomes. User result `public-result.json`
is safe run-level diagnostics, not official ranking. `full-evidence.json`, raw
DB, ledgers, individual own orders and private fact proof remain operator-private.
Server independently replays completed market, compacted sealed storage and exact
public tape. External client may retain its own private trace separately for
independent audit; server doesn't claim independently verified client trace by
itself. Use existing `marketworld-product-board` with approved public publication
SHA for read-only comparison of qualified functional profiles.

Actual independent local first-user test: first frozen external client used GET
with a decision body and received HTTP405 before any action; actual history and
readiness worked. Only its transport POST literal was corrected (same policy,
same installed host); corrected known engineering first-user run completed all
720/180, terminal ACK, actual final immediate buy1 filled at tick837 and separate
passive buy1 remained open with reservation. Actual earlier five passive fills
at non-origin ticks122/123 were independently reconciled. All 180 full private
account/position/order views and bounded fill pages matched independently
replayed immutable sealed timeline; actual total13 unique fills (8 immediate
and 5 passive), complete actual terminal receipt and one unseen final fill; no
claim of a final later passive fill. Actual account cash99,920,263 / mark
100,000,531 minor units, no forced liquidation. Actual local wall144.68s;
terminal compaction of same completed sealed DB63,705,088→15,425,536 bytes.

Independent verifier's first replay used the internal read-store hot-only fill
lookup after terminal sealing and wrongly returned zero for a real ten-fill
round2 cursor page; original verifier failure and exact agent trace commitment
preserved. Corrected verifier reconstructs actual trade rows/order and cursor
limits from the immutable sealed timeline (read-only); all180 pages passed.
Supported recovered writer/gateway fill lookup is distinct and was checked on
a separate compacted DB copy: same sealed sequence-range returns all ten actual
fills. Product terminal result is captured before seal and retained; supported
writer/gateway uses `_HybridWriteStore`, not internal read-only verifier's
hot-only method. No general storage/host changes made to address an unsupported
read-store fill query convenience gap.

New submit order IDs must be unique across the session and within a decision
batch, including earlier accepted submissions that the market later rejects.
An exact retry of the same already-accepted decision bytes remains idempotent.
The duplicate-admission correction returns HTTP409 with a clear unique-ID
error **before** a 202 transport receipt or any batch action; no accepted ID is
consumed, and the same still-open decision may submit a valid corrected body.
Cancellation references a previously used submission ID normally (cancel IDs
are not new submit IDs). Market matching/rejection semantics unchanged.

Original PR53 actual malicious/invalid duplicate same-batch fixture retained:
202 received then first actual submit committed, second duplicate failed own
session `order ID reused`, no completed report, sibling host unaffected. See
[evidence/security-native-proof-v1 PR53 scope and duplicate proof](https://github.com/111ignore6/marketworld/blob/evidence/security-native-proof-v1/docs/research/security-native-proof-v1/PR53-PACED-SCOPE-AND-DUPLICATE.md).
Correction is a separate child, older packaged validation remains exact.
