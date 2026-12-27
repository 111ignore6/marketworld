# Opt-in public financial statements v1

Existing economic-world-v1 produces simplified, integer daily firm accounting.
Previously a released filing supplied only equity, income, revenue and a
reference valuation. This opt-in side projection exposes more of **the existing
accounting**, without changing the economic dynamics, public window schema,
reference marks, timing, score or exogenous public-projection hash.

Each versioned record `marketworld-financial-statement-v1` is generated solely
for an existing Disclosure on its actual publication window (day T+2/window0).
The operator-owned `FinancialStatementProjector(world)` accepts only the exact
next public window; no arbitrary date query or future statement preload.
It looks up the corresponding accounting row and public release identity.
Neither the projector nor the private world is given to participant code.

The following sections use minor currency units, unless identified as physical
units:

- **Opening and closing balance sheet:** cash, inventory cost, constant modeled
  fixed assets, total assets, debt, book equity.
- **Income:** sales revenue, COGS, gross profit, operating expenses, operating
  income, interest, net income.
- **Cash flows:** sales receipts, production payments, operating payments,
  interest payments, net operating cash, debt draw and repayment, net financing
  cash and net change in cash.
- **Production:** opening inventory units, actual units produced and sold,
  ending inventory units, actual selling price.

These are simulated daily management statements, not real-world GAAP/IFRS/A-share
filings. The model contains no receivables, payables, tax computation, capex,
depreciation or separate investing cash flows; such values are **not fabricated
or displayed as observed zeros**. Private demand, input fill ratio, supplier
constraints, company capacity, hidden shocks, effective shock schedules and seed
are not disclosed through this record. Production/sales figures may naturally
convey operational disruptions once their actual financial reports are released.

All identities reconcile exactly: assets less debt = equity, opening equity
plus net income = closing equity, revenue less COGS/op ex/interest = income,
operating cash = net income minus inventory cost change, debt and cash changes,
sold quantity × selling price = revenue, opening units + production − sales =
ending units, and opening inventory cost + production payments − COGS = ending
cost. Summary revenue/income/equity must agree with the matching public filing.

## Catalog integration

`catalog.release(public, statements=projector.release(public))` adds exactly
one statement per currently released disclosure (complete cohort or none).
The catalog validates every section and matching release identity atomically;
invalid/missing/duplicated/future cohorts are refused without changing its head.
For an operator using staged release failures, abort the trial rather than
reusing a projector after a failed catalog publication. Default
`catalog.release(public)` adds no statement records and changes no old behavior.

Authenticated public information query uses existing endpoint and filters:

    GET /api/v1/economic-information?kind=statement&symbol=F01&limit=32

Response record includes version, symbol, effective_day, published_day and the
above four sections. Existing ordinal/pinned history semantics apply. Statement
publication is optional; an empty query in default mode is not missing or
fabricated data. Generic public-information app requires its run-scoped
observation credential and remains read-only.

Tests cover all five actual scenario histories and formal windows (3,700
released statements total), exact accounting row identities, the supply crisis
first affecting the day5 financial record at released day7/window0, unchanged
information-only noise/speculation statements, no disclosure for last two
private days, unchanged original public projection, atomic rejection of
malformed cohorts, and the authenticated query. No new matching, world
generation, pricing, economic policy or durability behavior is introduced.
