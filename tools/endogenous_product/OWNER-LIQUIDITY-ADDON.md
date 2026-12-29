# Optional owner-local standardized book liquidity diagnostic

**Separate research add-on, not part of the already delivered portable ZIP.**
The original owner product and its exact source 2d1b98, strict result schema,
session admission, matching/scoring, 1200-second host budget and prior results
are unchanged. This add-on must be reviewed and Windows-native smoke tested
before recommending routine use. The original portable runtime stays untouched.

## Before a new owner session starts

Keep a separate complete checkout of this add-on branch. From the existing
portable product, use the ordinary `example-manifest` and `prepare` commands
to obtain the original session path, precommit and activation SHA256. **Do not
execute run yet.** Choose an unused direct LocalAppData sibling directory for
the diagnostic (not a subfolder of the primary session; the product requires
the primary folder to contain only its original fresh admission files).

Example PowerShell (replace paths and the three exact values):

```powershell
$python = "D:\MarketWorld\endogenous-runtime\python.exe"
$runner = "<absolute path to delivered operator_local_product.py>"
$bridge = "<addon checkout>\tools\endogenous_product\owner_liquidity_bridge.py"
$session = "<primary prepared session>"
$precommit = "<primary precommit sha256>"
$activation = "<primary activation sha256>"
$diagnostic = "$env:LOCALAPPDATA\MarketWorld-liquidity-mytrial"
& $python -I -B -X utf8 $bridge freeze-liquidity --product-runner $runner --session $session --precommit-sha256 $precommit --activation-sha256 $activation --diagnostic-root $diagnostic
```

The bridge runs with the **original** portable interpreter and validates the
exact delivered runner/source artifacts and owner/SYSTEM ACL. It creates a
protected sibling policy record binding the original precommit/activation,
separate evaluator source digest, opening instrument prices, every formal
closed tick 120..840 and three fixed reference-notional tiers ¥1,000/10,000/
100,000 (100,000/1,000,000/10,000,000 minor units). The quantity target rounds
up to whole lots using the committed opening reference price, not current
midpoint or entrant holdings. Quote age threshold uses the original risk
contract (4 ticks). Save the printed `diagnostic_precommit_sha256` before
running the market. This is an explicit owner-local predeclaration, not an
independently trusted timestamp or hidden-seed proof.

Now run the original product normally with its **unchanged** three values.

## After an independently verified completed primary session

```powershell
$diagnosticPrecommit = "<diagnostic_precommit_sha256 printed before run>"
& $python -I -B -X utf8 $bridge diagnose-liquidity --product-runner $runner --session $session --precommit-sha256 $precommit --activation-sha256 $activation --diagnostic-root $diagnostic --diagnostic-precommit-sha256 $diagnosticPrecommit
```

The bridge verifies original completion gate, terminal ACK, independent result,
source commitments, manifest/edition, protected retained inventory, original
DB hash and replay head. It starts a separate process with the precommitted
add-on source checkout at the front of its import path. This uses the same
delivered CPython/dependencies, but explicitly a **different evaluator source
identity**, not the original installed host module. No files are replaced in
the portable product. No host/Agent is launched, no network, no credentials are
transmitted. Every exact closed cut is reconciled against the independent fee
trace. Original risk rows hash, final head, state fingerprint and DB hash must
agree. The bridge verifies the complete original retained inventory again.

Success publishes only protected sibling `safe-liquidity-diagnostic.json`.
If failure occurs, no successful diagnostic is published; the original primary
result is unaffected, and the diagnostic attempt is retained separately.
An absent predeclaration, changed source, completed/attempted session at freeze,
invalid ACK or changed retained inputs are explicit failures. Do not apply this
prospective command retroactively to the previous cohort.

## Interpreting output

Separate hypothetical buy and sell probes walk actual resting third-party
depth, FIFO within each price, excluding the entrant's own orders. Old but
still-live orders count as executable; freshness metrics remain separate.
Each tier/side independently starts with zero hypothetical fee carry; fees
are never paid. Halted instruments have zero synthetic fills. One-sided and
empty books remain in the denominator. Slippage is positive for worse fills
relative to best or midpoint, exact fraction in basis points, null/zero
denominator when undefined; displayed quote existence is not the same as
full executable liquidity. Filled-notional and share-age weighting are
explicit. The streaming rows digest covers each cut sequence/event hash and
all static probes; the first/last observed cut are separate from the final
verified chain head. No raw book rows, participant orders or account records
are published, and no ranking, composite score, retrospective risk imputation
or generalized market-effectiveness claim follows from this metric.

## Verification scope

The standalone diagnostic and separate offline adapter have local short real
fee-bound V14 SQLite fixture coverage: actual fills, thin/one-sided/empty books,
FIFO/fee arithmetic, five independently verified closed cuts, original risk
output equality, failed identity checks and unchanged durable bytes. Fixture
and platform-neutral bridge guard tests do not qualify Windows ACL or the
full product add-on command. No prior full sample was replayed or rerun for
this add-on. Before routine use, run a separate native short fixture/smoke
against the exact approved source; retain failures.
