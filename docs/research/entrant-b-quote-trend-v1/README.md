# Entrant B — executable quote trend
Independent stdlib policy. No market or seed has been requested or run.
Frozen policy commit: `ad4c424679f3861cd5c10eb58d073286c869a8c8`. Branch `research/entrant-b-quote-trend-v1`.

## Participant onboarding
The only MarketWorld material reviewed was the explicit Windows
Chinese participant handoff at 9fce2886faac66d8b21d386a112cdaa2ec9b802e
and the public SDK transport/contract declarations (lines 1–165) at
6257d9c2da6f736d30f68efd69b636af655830df. The guide contains mixed
onboarding and published preview results; the latter were not used for
policy calibration or design. No referenced outcome, operator code,
other entrant implementation, or seed was inspected.

The guide establishes a 2-second window, 180 decisions, 16 actions,
1-share lot, 5-bps fee, receipt paging, and a scoped verified SDK.
The new profile must advertise its own commitments and contract. The
old SDK hardcodes its former profile, so it is not interchangeable.
Actual quote and private-fact JSON nesting is not specified by the
guide. Rather than infer wire structure, a separate adapter MUST be
implemented against the new documented profile:

- Normalize verified account cash, available cash, position amounts and
  reserved amount into Frame. Take round, total decisions, max actions,
  fee rate from verified public contract and window. Require explicit
  integer tick / minor-unit semantics as documented; no conversions or
  imputed amounts.
- Each instrument symbol is the actual advertised instrument_id. Bid and
  ask are nullable if the corresponding quote does not exist. If present,
  price and first FIFO available quantity must be positive integer fields
  from the verified current observation; aggregate depth and stale
  samples are not substitutes. If unavailable, pass missing side as
  (None, None). No market-feed pull within pending decision window.
- Include only active own order IDs and their actual instrument IDs;
  use no other participants' orders or account. SDK validates actual
  receipts independently; 202 does not imply a fill.
- adverse_fact_symbols contains only explicitly identifiable adverse
  issuer effects from already delivered recipient-authorized, verified,
  unambiguous facts (or empty if unknown/absent). No parsing based on
  future information, predetermined release times, rumor, or private
  operator data. Once adverse, that symbol remains excluded this session.
- Create one Policy object per new session. Do not mutate, reinitialize,
  or call choose twice for the same window. Use SDK exact-request retry.
  Invalid account/round/order inputs raise, rather than silently trade.
- Opaque private fact schema may remain unmapped if not documented; report
  that limitation rather than infer a sign from a field name.

Integration skeleton (new-profile verified SDK and adapter are separate):

```python
policy = Policy()
with VerifiedParticipantSDK.from_env() as sdk:
    opened = sdk.open()
    for _ in range(opened["contract"]["decisions"]):
        verified = sdk.next_window()
        frame = explicitly_normalize(verified, opened["contract"])
        actions = policy.choose(frame)
        sdk.submit(actions, POLICY)
    result = sdk.finish()
```

Never log credentials or readiness secrets. Before starting profile,
confirm SDK trace and independent verification of fees, receipts,
commitments, and exact terminal ACK; preserve any malformed/late
window, admission failure, or unfilled exit as actual failure evidence.
One entrant per scoped session; no direct reuse of old profile token.

## Strategy
Trades only on actual current executable quotes, not a synthetic
reference mark or a fixed scenario. Warm up 12 consecutive two-sided
observations, then rank momentum (4-window mid mean vs 12-window mean),
subtract actual spread and conservative round-trip fee hurdle plus
10 bps. Maximum accepted spread 80 bps. Enter one long name per round
at best ask, bounded by first FIFO quote, 8% initial capital per
entry/name and 45% total opening gross exposure, plus 55% initial
cash reserve. These are entry constraints; marks may move afterward.
Cancel outstanding own orders first, and do not resubmit their symbol
until a later verified observation. Voluntary exits cross current bid
up to first FIFO visible quantity and free shares; adverse facts,
negative trend (<= -10 bps), or final quarter trigger exit. Missing bid,
empty queue, or latency can leave residual inventory. Never fabricate
fills, short, force sale, or alter the market; holds are genuine.
Only two-sided uncrossed quotes contribute to trend; a lone valid bid
can still be used for exit. Ties break by symbol.
Complexity is O(number of instruments log number of instruments); state
is at most 12 observations per encountered instrument. No network,
LLM, random draw, disk, model call, or host dependency inside choose.

## Acceptance
Offline pure in-memory artificial interface fixtures, not a market run,
checked warmup, executable entry size, adverse exit, cancel-first,
reserved position bound, missing quote, final-quarter exit and lone-bid
exit. No actual profit, fill, clock, data adapter, or terminal ACK has
yet been measured. A zero-trade session remains legitimate; do not tune
or force transactions to satisfy a qualification host's fee gate.
