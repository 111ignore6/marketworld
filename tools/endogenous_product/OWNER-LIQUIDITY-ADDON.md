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
DB hash and replay head. It requires exact protected owner/SYSTEM parent and
operator directory ACLs. The original V14 publication uses Python 3.12.10
mode-0700 staging and hardlink publication; the only additional permitted
source DACL is the exact known protected full-control SYSTEM / builtin
Administrators / Owner Rights layout, with verified expected owner and
single-link file identity. Unknown principals, extra grants, reparse points,
sidecars or changed inventory/hash remain rejected. The bridge copies into a
fresh exclusive sibling file, enforces the original strict inherited
owner/SYSTEM target ACL and exact source/copy digest, and never changes the
original source ACL. Copy uses a 1 MiB buffer and checks 64 MiB disk reserve
plus a 1 GiB retained-workspace/copy ceiling; sampled process RSS and transient
copy bytes are reported. It starts a separate process with the precommitted
add-on source checkout at the front of its import path. This uses the same
delivered CPython/dependencies, but explicitly a **different evaluator source
identity**, not the original installed host module. No files are replaced in
the portable product. No host/Agent is launched, no network, no credentials are
transmitted. Every exact closed cut from the distinct copy is
reconciled against the independent fee trace. Original risk rows hash, final
head, state fingerprint and DB hash must agree. The bridge verifies the
complete original retained inventory again and removes the exclusive copy
on success or error. A successful aggregate exposes the copy cleanup and
source unchanged checks. No old declaration can be silently reused after
this source revision.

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

The first full completed-owner optional gate 52565004034 retained a genuine
primary 720/180/181/721 ACK and full independent verification, but the old
optional bridge failed before evaluator input was written. No diagnostic
result was published and the original primary and package bytes stayed
unchanged (readback e6370fcd). The original V14 native genesis-only publication
ACL probe 52568126786 found that the original published DB fails the old
strict-inherited-file ACL check, whereas an exclusive clean sibling copy passes
with exact bytes and independently recovered head/state. The native proof
readback is 542f3ecf. This is a source-specific blocker, not evidence of
arbitrary unauthorized principals: exact [CPython 3.12.10 mkdir implementation](https://github.com/python/cpython/blob/v3.12.10/Modules/posixmodule.c#L5024-L5034)
and [Microsoft Owner Rights SID documentation](https://learn.microsoft.com/en-us/windows/security/identity-protection/access-control/security-identifiers)
identify the known legacy protected source ACL; this revision checks exact
well-known SIDs rather than inferring any unknown ACE. The source hardlink
publication must remain regular, single-link after staging cleanup, with
verified committed bytes and strictly protected parent directories. The
new bridge copy guards are tested locally; a full completed-owner run of
this corrected optional bridge is **not** yet verified. Do not reuse the
previous preview freeze with this revised evaluator source identity.

The standalone diagnostic and separate offline adapter have local short real
fee-bound V14 SQLite fixture coverage: actual fills, thin/one-sided/empty books,
FIFO/fee arithmetic, five independently verified closed cuts, original risk
output equality, failed identity checks and unchanged durable bytes. Fixture
and platform-neutral bridge guard tests do not qualify Windows ACL or the
full product add-on command. One explicitly approved same known engineering sample was run for the first
optional full gate; its primary passed and diagnostic RED is retained. No
new full owner rerun was performed for the narrow copy correction. Before
routine use, complete a separately predeclared actual owner session diagnostic;
retain failures.
