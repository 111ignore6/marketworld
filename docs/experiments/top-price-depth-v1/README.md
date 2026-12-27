# Best-price level depth (research only)

Base: exact PR #25 head `66a5d3e6a0a897324e7e239c6f8d53fee346d50d`. This candidate changes no official world policy, matching, accounting, wire message, score, checkpoint layout, snapshot schema, or state fingerprint.

## Confirmed discrepancy

Both original and compact books historically return `best_bid` / `best_ask` as `(price_ticks, remaining_quantity_of_first_FIFO_order)`. In an actual V14 Lab run, two sellers post 1 and 999 shares at 2,000 ticks. The published pair is `(2000, 1)`, yet a same-price limit can fill 1+999. A consumer that interprets this pair as aggregated price-level liquidity underestimates depth. Existing depth studies that use the pair should label it first-FIFO order notional, not aggregate level notional.

## API and migration

The additive, explicitly invoked internal query `Market.top_price_depth(instrument_id, side)` (and matching methods on Exchange and both book engines) returns a frozen `TopPriceDepth` with names `price_ticks`, `first_fifo_quantity`, `aggregate_quantity`. It exposes no order identifier or owner. An empty side returns None. Quantity is gross resting depth at best price: it includes one's own orders, does not guarantee execution, and can be present while trading is halted. Do not conflate quantity with participant-specific executable depth or liquidity availability.

- Existing snapshots and wire fields are deliberately unchanged, including `best_bid`, `best_ask`, replay/state fingerprints, and score logic.
- New consumers may opt in only after a versioned application capability or endpoint is agreed. Existing clients continue reading the legacy tuple; documentation/UI should call its quantity first FIFO rather than price-level depth.
- A later public read path should be versioned, preserve both named quantities, state instrument and halt status, and clarify self-trade restrictions. Do not silently swap the old tuple quantity.
- This research candidate is not wired into default snapshots, background decisions, scoring, control/API routes, or frontend. No data migration required.

## Complexity and measured costs

The query traverses best-price heap branches, pruning worse-price descendants, skips expired/cancelled live entries and does not scan compact historical slots. Its cost scales with the equal-price heap region (including bounded lazy stale entries) and is worst-case linear in active level size. No default snapshot overhead. A dense level should not be implicitly added to high-frequency polling; measure actual users' query rate and consider revision-keyed cache or maintained aggregates before changing that contract.

Linux x64 Python 3.12.16, five measured batches with 10,000 live orders:

| Book | Singleton best, 9,999 worse | All 10,000 at best |
|---|---:|---:|
| Original | 0.906 µs | 2.782 ms |
| Compact | 1.032 µs | 2.424 ms |

Raw measurements in `linux-measurement.json`. These are local single-process read timings, not network request latency or an SLA.

## Verification

Focused tests cover both sides, original and CompactBook, multiple same-price orders, partial fills, cancellation of interior lazy slots, root cancellation, historical cancellation, 500 mixed deterministic transitions per backend compared to independently aggregated state-view oracle; a V14 Lab storage-backed test checks old snapshot pair, exact new named fields, unchanged state+ledger fingerprint before and after aggregate read, actual partial fills, cancellation, and independent sealing/recovery equality. Existing order book, compact/frontier and market tests are included.

Local Linux: 56 tests passed. Windows workflow runs the same test set and benchmarks on exact checkout and archives JUnit + measurement evidence; native results should be linked after the workflow completes.
