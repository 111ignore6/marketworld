# Opt-in finite intercompany input market (economic-network-v1)

Standalone, tested operator component. This is **not yet integrated into the
existing economic-world-v1 generator**, which still uses its industry fill/price
proxy and retains identical default projections and scores. The component
addresses one missing mechanism: limited intercompany goods, actual purchases,
one-day transit, cash settlement and measurable propagation of supply outages.

## Model and release order

Each firm has a unique output commodity, a fixed daily production ceiling,
integer input units per output, and one designated supplier (or a primary raw
reserve). Genesis explicitly grants each firm nonnegative cash, input inventory
and output stock. For primary producers, input is a finite raw reserve, not a
newly created supplier asset. For other firms, input stock is already-held
supplier output. No replenishment except settled shipments.

At day d:
1. Deliver only earlier paid shipments with arrival day d, moving quantity from
   transit to the buyer's input inventory. No cash is moved a second time.
2. Buyers submit explicit dated requests against published day d−1 offers.
   Requests may exceed stock/budget. Eligibility is capped by opening cash
   divided by the published integer ask. No anticipated same-day selling income
   may finance purchases. A single supplier per buyer prevents duplicate
   simultaneous commitments against the same cash.
3. Each supplier allocates no more than the previous published offer and its
   actual opening output inventory. If oversubscribed, allocate proportionally
   to eligible requests using integer largest remainders, with stable lexical
   buyer ID tie-break. Simultaneously settle price × allocated quantity from
   buyer cash to seller cash. Ownership moves into explicit shipments due d+1;
   goods cannot be used in d.
4. Production consumes actual on-hand input (including shipments delivered at
   the start of d), up to current production limit and conversion ratio, adding
   output. Only **current** capacity overrides are accepted. A zero limit
   represents an outage without destroying existing finished stock.
5. Publish day d offers using actual closing output and finite offer limits,
   for day d+1 requests. Prices are fixed ex-ante modeled integer asks, not a
   clearing-price equation. The day −1 genesis offer is based on initial stock.

EconomicNetwork.advance stages all stock and payments and validates them before
committing, so invalid/stale/duplicate input fails without changing live state.
No hidden future schedule or private world passed to this component. Allocation
and settlement are deterministic independent of enumeration order. All quantities
and cash are integers; no borrowing, short inventory, duplicate transfer or
price override. An immutable NetworkDay records original offered quantities,
requested/affordable/allocated amounts (including zero), payments, outgoing
shipments, actual arrivals, production and opening/closing balances.
Cash is conserved across all firms. For each output commodity:

    opening quantity (supplier stock + downstream stock + in transit)
    + newly produced − actually consumed = closing quantity

Raw primary reserves reconcile separately. Conversion does not claim total
mass conservation across different commodities or a physical process model.

## Operator integration seam

Example:

    model = EconomicNetwork(firm_specs, opening_stocks)
    offers = model.offers
    report = model.advance(0, dated_input_requests, capacity_limits={"F01": 0})

offers is the preceding publication only. stock_for and in_transit
are operator-owned internal state, not a participant API or authenticated
service. A future integration must expose only the public offer snapshot and
authorized individual firm information, and delay broader financial/operational
reports to the explicit T+2 statement policy. The returned ledger can be
projected into an operator-owned artifact (dataclasses.asdict(report)).
The owner is responsible for persistence/replay and single-writer synchronization;
this class is a bounded, deterministic in-memory transition function, not a
durable exchange or threaded network service.

A future versioned world generator should construct firms and finite stocks,
derive procurement requests from causal planning, and use these actual input
receipts as production limits **instead of** the current proxy. Intermediate
supplier revenue and customer production payments must flow through the same
company balance sheets/inventory cost accounting, not be added on top of
existing revenue or expenditure. Final consumer demand and its finite funding,
inventory valuation/COGS, non-material operating expenses, debt/interest,
firm-to-firm multi-input contracts and market price formation still need
consistent integration. There is no claim that the current statement generator
already reflects this ledger. The standalone network records cash transfers
and physical stock, not new GAAP balance sheets or a securities market. It
does not invent households, money creation, taxes, fixed asset depreciation,
labor production, logistics costs, financial instruments or price discovery.

## Actual tests and limits

Bounded 1..100 firms, 180 relative days (map day0 to whatever start date a
future version declares), max one request per non-primary firm per day, input
and output stocks <=1e9 units, positive integer prices <=2^31−1, whole-network
opening cash <=2^63−1. Runtime scales with firm count and sorting eligible
buyers; one day's active stocks and transit are bounded by the firm universe.
The owner may retain daily records separately.

Tests exercise actual finite chain MATERIAL→INDUSTRIAL→TECH: outage on day0,
first divergent industrial production on day2 and technology production on
day4 (not instantaneous or future-informed); exact pro-rata competition, stock
and opening-cash limits; no same-day financing by incoming payment; explicit
two-input-units conversion; finite raw depletion; stale/future/duplicate
requests and invalid limits atomically rejected. An independent audit rebuilds
every per-firm cash/stock and commodity balance instead of trusting the
component's own conservation result. A deterministic 100-firm/180-day fixture
runs the entire bounded horizon and verifies the old world generator remains
identical. No Windows runtime certification or formal market acceptance claimed.
