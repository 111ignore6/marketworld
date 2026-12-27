# Independent simulated contestant acceptance

Two independent AI assistants, not the backend developers, authored separate
HTTP entrant adapters from the participant-facing protocol. They were asked
not to inspect economic world generation, operator data, private seeds, any
other contestant, or the private score. Their inputs are due public windows,
own account/receipts and observable quote/depth/fees. These are independently
authored adaptive programs executed on each actual window, not claims that an
LLM performs inference on every window.

Precommitted raw bytes before seeds were chosen:

| Contestant | SHA-256 | Declared adaptive policy |
|---|---|---|
| Harbor ([source](../examples/entrants/independent_agent_one.py)) | `2c5b83b5079bd87654092dd831efc2aa0ff31f9302cde844095773b4345a9c98` | Robust median trend/coherence versus entry deviation, weak lagged profit/book rank, spread/fee penalty, four-window cross-sectional targets, per-name and quote depth caps, 25% liquid cash reserve. |
| Rotation ([source](../examples/entrants/independent_agent_two.py)) | `c67744202b97026ce8e433623ab77fbf8ef0f7c28ad9343a605687c5667f1929` | Risk-controlled public relative-value rotation, reference/quote trend and lagged earnings, spread/noise penalty, drawdown/breadth-adjusted cash, per-name cap. |

Both run through the loopback scoped participant protocol with independent
credentials, no operator token and no raw market database. They are trusted
local processes (not an OS-level security sandbox). The policy sources retain
their exact submitted bytes, including style; two narrowly scoped lint style
exceptions and LF checkout prevent changing their committed evidence.

Only after recording both hashes, random paired seeds were fixed:
normal 1610043714 and supply_crisis 52525317. Each entrant runs on each
same-seed scenario in an independent fresh standard-size 20-company/100-background
world, 120 actual predecessor sessions and 180 formal participant decisions.
Compare independently recovered and evaluated results; report absence/failure
explicitly, do not fabricate a score. Four arms constitute an engineering
acceptance and descriptive matched comparison, not a formal statistical
ranking or a general model quality claim.
