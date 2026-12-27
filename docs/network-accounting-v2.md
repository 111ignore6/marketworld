# Opt-in actual-settlement economic network

`economic-network-accounting-v2` is a separate economic world and statement
regime. The default `economic-world-v1`, its existing FirmDay accounting
model, public v1 statements, default control settings and paired baseline matrix do
not change. This new model is selected explicitly from the economic trial
CLI/API parameter, and must not be mixed into a v1 benchmark plan or existing
leaderboard without a newly committed evaluation protocol.

## Ledger rules

Each firm produces one commodity. Materials and energy firms own **finite
primary raw reserves**; industrial firms use one assigned primary supplier,
technology uses industrial, and consumer uses technology. Other firms
cannot manufacture intermediate inputs. Initial cash and each inventory
bucket/cost are explicit genesis capital, not historical sales.

At each daily step, previous-day supplier offers are rationed against actual
opening output stock and affordable orders, using integer largest-remainder
allocation and deterministic identifier tie breaks. Intermediate buyers can
spend only opening cash, and a single external household/service wallet is
apportioned across all final-demand orders before they compete with internal
purchases. Today's supplier receipts or service receipts cannot fund
same-day purchases. There is no auto-credit, borrowing, or cash minting.

A successful intercompany shipment transfers title and money on trade day:
the seller receives actual cash and recognizes revenue and COGS; the buyer
owns physical goods in transit at the exact paid invoice cost. Delivery
moves those units and cost to the input bucket the next day. An external
final-demand purchase transfers actual wallet cash to its seller and consumes
the delivered physical goods outside the commodity network immediately.
There is no extra proxy revenue for demand or production.

Production uses actual physically present raw/input units and paid external
conversion services. It is limited by committed current capacity, material,
and opening cash after input payments. Fixed operating service is purchased
and expensed only when production occurs; unpurchased service creates no
payable. Weighted-average inventory consumption uses integer floor allocation
with the exact residual retained in the remaining cost bucket. Input cost
and variable conversion payment capitalize output; COGS is the weighted
opening output cost of units actually shipped or finally sold. Fixed assets
are static, debt is zero, no financing items are fabricated. The same
external wallet receives paid conversion and operating services.

Revenue, cash flow, cost, raw/input/in-transit/output inventories and equity
join by exact integer equations. The audit independently reconstructs
opening offers, affordability, rationing, actual receipts and payments,
shipment arrivals, production/cost basis, physical conservation and total
company+external cash for every day. Commodity units are conserved across
supplier output, each buyer's physical input and paid in-transit goods,
less actual intermediate use/final consumption. Primary raw reserves are
independently consumed; production is a transformation, not phantom stock.
B2B receipts are actual firm revenue but **not GDP**: internal payments and
external final-demand spending are reported separately.

## Public boundary and independent replay

A distinct `marketworld-network-financial-statement-v2` provides four
physical/cost buckets on each balance sheet, internal/final receipts and
revenue, conversion and input/operating payments, and quantity flows. The
catalog admits the exact selected statement type and version; v2 is never
coerced into v1's production/inventory identities.

The existing public security-market window/disclosure schema carries the
actual company book equity, daily income and receipts only at T+2, with
reference marks derived from released book equity and trailing income.
The v2 detail projector advances strictly through released windows and can
only publish the matching cohort for that disclosure. No seed, private
ledger, future rows or private event schedule are sent in entrant requests.
An explicit `world_model` field identifies the new public contract. The
operator's private ledger includes every day and actual settlement, with an
exact canonical SHA256. At trial completion the network is independently
regenerated from committed config, its independent physical/accounting audit
reruns, and the retained private ledger bytes and public window projection
must match exactly. The security exchange is separately replayed and its
formal-only score verified using the ordinary mechanism. A mismatch is a
failed unscored trial, not a valid partial accounting result.

Do not publish `private-network-ledger.jsonl` as an entrant artifact. The
local subprocess protocol is not an OS-level security sandbox. An operator
who needs untrusted remote competition must build a separate isolation layer.

## Try the bounded explicit mode

For a local engineering test only:

```
python -m marketworld.scenarios.economic_trial --profile phase4 --scenario supply_crisis --world-model economic-network-accounting-v2 --history-mode continuous-v1 --maker-policy inventory-v1 --liquidity-profile notional-v1 --range-codec zstd-9 --public-info-http --public-statements-http --output new-network-trial
```

The detailed public information host requires the same participant
credential/visibility rules as v1; the report records version, exact private
ledger commitment and reconciliation totals, not the private rows.

## Scope and limitations

This is still a synthetic accounting model: one assigned input source per
firm, fixed quote policy, integer moving-average cost, explicit single
external wallet rather than a population of households, finite raw genesis
stock and no debt/depreciation/taxes/capital markets financing. It is not
a general-equilibrium model, endogenous commodity price discovery, multiple
supplier substitution, multi-stage production with endogenous labor,
or a real-market predictor. Security trading and its payouts are a separate
ledger; buying a stock does not transfer operating cash to the firm. The
existing speculation/news scenarios affect beliefs through released public
news, not hidden real economic transactions. Formal multi-seed/control/matrix
admission awaits independently versioned acceptance.

The focused tests cover exact finite money and physical accounting, actual
one-day transport and multi-stage outage lag, external budget constraints,
tampering/future requests, v2 T+2 release and type exclusion from v1, full
20-firm ledger generation and independent replay, and a small actual 5/5
continuous security exchange using a genuine independent JSONL entrant and
loopback v2 financial-information queries. This does not certify 20/100
matching or 100/1000 extreme operation.

### Typed local operator control and native gate

The normal authenticated `POST /control/runs/economic` typed admission also
supports `"world_model": "economic-network-accounting-v2"`. Omission (or
explicit `economic-world-v1`) preserves the old persisted settings identity,
worker command and evaluation wire shape. The optional v2 evaluation fields
contain the world version and independently reconstructed aggregate accounting
totals/ledger digest. The evaluator regenerates the v2 private network,
compares every retained ledger line, checks the detailed v2 statement
projection commitment, verifies the security exchange and checks original
database, report and raw ledger bytes did not change. The private raw ledger is
excluded from ordinary artifact listing/download; only the evaluator can open
its exact verified operator-local workspace path. No participant credential
authorizes the operator endpoint.

The separate experiment branch `experiment/windows-network-accounting-v2`
builds one exact Windows portable ZIP and uses independent jobs for:
(1) original 20 firms/100 background traders, 120 continuous history sessions,
180 formal windows, actual independent JSONL information/statement probe,
and separate packaged exact private ledger replay; (2) typed ControlServer
12/50 HTTP equal-weight entrant, v2 statement probe, independent typed score,
private-ledger artifact exclusion and tamper rejection, graceful host
shutdown. Fixed budgets, no retries; only aggregate acceptance JSON and the
public candidate ZIP are retained. No raw DB/private ledger, credential or
unreleased accounting rows leave their runners. This is opt-in engineering
acceptance, not formal matrix/leaderboard or default-model promotion.

The optional five-second intraday cadence composes with v2 without changing
daily physical or monetary accounting. It remaps news release positions,
keeps the T+2 v2 statement cohort on the first release window, and requires
independent verification of the actual market tape as well as the private
network ledger. The integrated test completes 720 real market windows and
180 acknowledged HTTP decisions on an injected clock with a test-only
5/5 exchange; it does not certify a native Windows one-hour combined run.
See [intraday cadence](economic-intraday-v1.md). The original six-window
baseline matrix and default v1 workflow are not changed.
