# Windows portable research product (optional package extension)

Extract the entire ZIP into a writable directory. No system Python, pip, Git,
Rust or installation is required to launch this package. The old Start.cmd,
Batch.cmd, ControlServer.cmd, Terminal.cmd, doctor.cmd, economic.cmd and other
legacy tools are unchanged. New product launchers are in addition to, not a
replacement for, the general simulator/control paths. This is research-only,
not an official competitive rank or general multi-tenant security claim.

## 1. Start a standard research simulator

Double-click **ProductSession.cmd** with no parameters. It creates a fresh
simulator output under `%LOCALAPPDATA%\MarketWorld\Product\sim-...` and prints
its ephemeral loopback URL and two bearer tokens in the trusted operator console.
Alternatively from PowerShell in the extracted package:

    .\ProductSession.cmd ".\my-new-run" --mode simulator

The output directory must not exist. Never share the operator token or whole
run directory. Give an entrant only its URL and entrant token via a separate
trusted channel. Do not save tokens to source, board files or public logs.

In another PowerShell window (or an external agent with an HTTP client):

    $base = "http://127.0.0.1:PORT"
    $env:MW_PRODUCT_ENTRANT_TOKEN = "<entrant token only>"
    .\ProductClient.cmd $base contract
    .\ProductClient.cmd $base ready
    .\ProductClient.cmd $base status
    .\ProductClient.cmd $base window --summary

Or open `http://127.0.0.1:PORT/participant` and paste the entrant token only.
The client sends JSON locally read with `--file` (not a host-path request).
`window` 204 means poll status/retry. Submit one decision per current round
with exact observed revision; explicit hold is `actions: []`, not a timeout.
A transport 202 is not an executed fill. The next window exposes actual own
receipts/fills. Best bid/ask quantity is first FIFO order, not total depth.
After 180 decisions obtain terminal then ACK rounds180. See the machine
`contract` endpoint and existing terminal; frontend must use the same scoped
API, not access the private run folder or invent future facts/prices.

For a basic real external-process demo without manual 180-round polling:

    .\runtime\python.exe -IB -X utf8 .\clients\reference_agent.py $base --policy hold

This explicitly holds every round, observes actual receipts, and acknowledges
terminal. The alternative `--policy one-buy` attempts one small observed-book
buy in round1 only if affordable; neither is a strategy or model benchmark.
For an agent on another isolated host, copy only the stdlib
`clients\product_client.py` / `clients\reference_agent.py` files and give it
the scoped URL/token. It may use any language; the server never executes
arbitrary entrant code. A standard Python on the *external agent's host* is
optional if it chooses these reference files; the package runtime is enough
for local examples.

## 2. Modes and operator control

- `--mode simulator`: discretionary information events, truthful already
  released references, unverified rumors and corrections; same standard
  research profile. Free simulator `--decision-seconds` 1..120 and
  `--wall` set before launch. Old broader simulator/control paths unchanged.
- `--mode simulator --physical [--early-fact]`: fixed standard verified D5
  live physical command and optional D6 authorized commitment, not future
  realized economic data. Exact30s decision budget; operator physically
  submits through scoped live boundary.
- `--mode benchmark-rehearsal`: no discretionary runtime interventions,
  known engineering standard profile, exact30s, terminal ACK required.
- `--mode scripted-exam-demo`: separately precommitted exact plan and launch
  edition, fixed budgets, no arbitrary live operator commitments; authenticated
  frozen script only. No official score/rank, no hidden seed challenge.

The operator token is distinct from entrant token:

    $env:MW_PRODUCT_OPERATOR_TOKEN = "<operator token only>"
    .\ProductClient.cmd $base operator-state

Only simulator mode accepts operator event/physical submissions (typed JSON
with exact current active boundary). Scripted/rehearsal deny manual intervention.
No price-setting API. Loopback binds 127.0.0.1 only, ephemeral port, bounded
transport; remote participants require separately secured tunnel/host and
isolated OS account/filesystem. Same-user process access is not a sandbox.
Never expose trusted operator console, server process environment or raw
private DB/ledger to a participant.

## 3. Known engineering scripted demo — exact precommit

The bundled `operator-only\known-exam-plan.json` is a PUBLIC-KNOWN
engineering fixture (seed314159265), not a hidden exam. Keep even this fixture
out of the participant's active decision view; genuine future hidden plans
must be supplied by the operator, not shipped publicly. Its exact plan SHA
and base PR45 edition are in PRODUCT-SOURCE.json. The extracted package has
its own actual source commit/tree/module digest, which must be committed in
a NEW launch edition *before* running any entrant; the fixture base is not
the actual host source.

Operator can predeclare the two bundled deterministic reference policies:

    .\ProductPrepareExam.cmd ".\launch-edition.json" --entrants ".\operator-only\demo-entrants.json"

This creates a new file exclusively, verifies installed source map and demo
solver file+invocation hashes, prints exact launch edition SHA and plan SHA.
It does not launch a trial or execute untrusted code. Keep output unchanged
for all independent runs. The bundled invocation commitments describe exact
policy arguments with dynamic URL/token/approved edition SHA placeholders.
For own external agents supply a JSON list of at least two operator-attested
`{solver_id,artifact_sha256,invocation_sha256}` records and, if different,
`--plan PATH --plan-sha SHA256`. These are operator-supplied identities, not
remote code attestation; no ranking eligibility.

Before either run, preserve the same launch edition bytes/hash. Start one
independent fresh run per solver, changing only run directory and solver ID:

    $planSha = "<printed plan SHA>"
    $editionSha = "<printed launch edition SHA>"
    .\ProductSession.cmd ".\exam-hold-run" --mode scripted-exam-demo --exam-manifest ".\operator-only\known-exam-plan.json" --exam-sha $planSha --exam-launch-edition ".\launch-edition.json" --exam-edition-sha $editionSha --solver-id portable-hold

Give its individual entrant URL/token to the separate entrant shell and run:

    .\runtime\python.exe -IB -X utf8 .\clients\reference_agent.py $base --policy hold --expected-plan-sha $planSha --expected-launch-sha $editionSha

Second independent run: new `exam-one-buy-run`, solver ID
`portable-one-buy`, policy `one-buy`; exact same plan/launch edition. The
plan includes public rumor round3/correction5, trusted physical command D5,
authorized future commitment D6, effect D8–17 and public D10 physical notice.
Private fact is a committed future action, not guaranteed outcome or profit.
Both independent market runs must be judged by verified edition/receipt/tape
evidence; merely launching or comparing returns is not official scoring.

## 4. Public research board and provenance

This delivery includes the independently verified **native Windows two-entrant
scripted engineering reproduction** from original exact host S; start that current
unranked publication first:

    .\ProductBoard.cmd demo ".\examples\current-engineering-board.json" --sha256 "3997f41a3c77f43408485ffb12e592b985c3ecdbf11792ada912e14535a6f507"

Its original native reproduction workflow 52286564400 completed successfully;
safe board checkpoint artifact 18047136644, exact board bytes SHA256
bd1f0826bd5ef0c9551a372face31a8eed38e4d109394b441c5110fe552c468f, canonical envelope SHA256 3997f41a3c77f43408485ffb12e592b985c3ecdbf11792ada912e14535a6f507.
This is the separately declared deterministic reproduction of an earlier
artifact-publication failure, **not an additional independent seed/sample or
formal cohort rank**.

For the separate historical Linux sample:

    .\ProductBoard.cmd demo ".\examples\public-research-board.json" --sha256 "<example_public_board_sha256 from PRODUCT-SOURCE.json>"

The example is a historical known engineering Linux publication, explicitly
unranked, included solely for public board UI/API demonstration; it is not a
new native or package result. Any other board requires operator-approved
immutable publication path and exact canonical JSON envelope SHA256 (not a raw
file-byte digest with a trailing newline). Board service only publishes
the whitelisted research board and no private provenance/credentials. Stop
the loopback board when done. See `/v1/research/leaderboards` on printed URL.

`ProductSource.cmd` reports actual installed host source map and digest.
PRODUCT-SOURCE.json distinguishes frozen qualified host Git revision/tree
from its packaging-only descendant and requires identical host package source
tree and pyproject manifest, installed selected source bytes, project wheel and
known fixture/example board/agent commitments.
Verify the package ZIP SHA against trusted delivery evidence; this metadata
is not a signature. Product acceptance must use a fresh extraction with no
system Python on PATH, actual external one-buy order/fill and terminal ACK, retained
independent replay, and exact precommitted package edition. No hidden seed,
full-hour timing, generalized multi-agent security or formal leaderboard claim.

The delivery host is the separately native-focused Unicode Doctor compatibility
child of S (3a3f03018c0801c684f2e74ea9674bfef9693767). Only the worker-import check removed an unnecessary
Unicode installation path print; real subprocess import and nonzero failure
gate unchanged. The selected economic/product engine source digest and all
previous T board results remain exact original S, not a new competitive run.
The rebuilt package has a new exact host Git identity and must validate its
own operator/source edition and fresh extraction.
