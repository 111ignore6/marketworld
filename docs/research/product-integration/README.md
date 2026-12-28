# MarketWorld research product session (not formal admission)

This is the first versioned research integration of the actual standard V2 20-company / 100-background market with continuous 120-day traded history and 180 participant decisions, real V14 matching, original public/entrant terminal and a scoped external HTTP participant. It does not replace existing free simulator, CLI, web terminal, operator control, or paced-intraday paths. The old exact PR38/39/41 pilots are preserved as narrower evidence and PR42 red comparison remains intact. This research session has no official rank or score, no future realized economic facts, and no full-hour timing qualification.

## Start (Windows 10/11 x64)
From a checkout of this research branch with Python 3.12:
```powershell
python -m pip install .
marketworld-product-session .\my-new-research-run --mode simulator
```
The output directory must not exist. The trusted operator console prints an ephemeral loopback URL and **two different bearer tokens**. The server does not execute entrant code. Give only the URL and entrant token to the entrant (separate local shell or separately secured tunnel/host); keep operator token and the output directory private. Do not run tokenless trusted control services on an untrusted participant's accessible network. Local loopback transport with bounded connections/header/body deadlines is not a hostile same-user process sandbox; for actual adversarial competition deploy external participants under separate OS identity or network/host isolation and restrict filesystem/evidence access.

In a second PowerShell window:
```powershell
$env:MW_PRODUCT_ENTRANT_TOKEN = "<entrant token only>"
$base = "http://127.0.0.1:PORT"
marketworld-product-client $base contract
marketworld-product-client $base ready
marketworld-product-client $base status
marketworld-product-client $base window --summary
```
Or open the existing participant terminal at `http://127.0.0.1:PORT/participant` and paste the entrant token only. The terminal and old endpoints remain available; new machine-readable fields are in the HTTP contract. The prompt/config for an external agent should contain only the entrant-scoped URL, token through its environment, and this protocol. No host source, work directory, operator artifacts or model-specific harness required. `GET /public` returns the already-delivered public world, issuer identity and quotes only.

The server gives an exact decision round, logical tick and observation market_revision. When `window` returns204, poll `status` and retry after a short interval. Query `status` for true remaining decision milliseconds. Use full `window` for historical reference + traded history and all first/next fields. `--summary` is a client-side view of actual issuer↔industry and quotes, news, own available resources, reservations/open orders, own action receipts and actual durable fills, not a prediction. Best bid/ask pair is [price in integer ticks, first FIFO order remaining quantity], not aggregate depth. Last-trade tick null denotes initial mark rather than actual execution. No hidden future observations.

Submit exactly one typed decision batch per round. Explicit hold is an empty actions array:
```powershell
marketworld-product-client $base decision --json '{"protocol":"marketworld-economic-window-v1","round":1,"observed_revision":123,"actions":[]}'
```
Replace illustrative round/revision with current observed values. Submit/cancel examples as action objects in the decision array:
```json
{"kind":"submit","order_id":"order-1","instrument_id":"F01","side":"buy","price_ticks":1362,"quantity":5}
{"kind":"cancel","order_id":"order-1"}
```
A 202 `received` is **transport acceptance, not trade execution**. Original market matching validates funds, order ownership, quantity/reservations and executes the action; the next observation carries own sanitized actual receipts, remaining quantity when known, and cursor-based own durable fills including passive fills. Explicit hold differs from missing/deadline response. Invalid typed payload returns400 before enqueue, stale/future/revised accepted payload409, identical last accepted retry202 already_received and no duplicate action; timed-out session fails unscored. Do not silently reprice or send actions under a stale revision. No order field permits choosing another participant. Final terminal delivery is gated on independent retained matching/ledger/tape and causal information journal reconstruction; call `terminal` then `ack --rounds 180` within the negotiated five-second terminal ACK interval. A missing ACK is not success. The operator's `participant-result.json` is recipient-only mark/own receipts/fills/orders, not a liquidation or official rank. Do not share the whole output directory.

Minimal stdlib Python entrant (external process, this deliberately holds):
```python
from marketworld.scenarios.product_client import call
import os,time
url = "http://127.0.0.1:PORT"
token = os.environ["MW_PRODUCT_ENTRANT_TOKEN"]
assert call(url,"/ready",token,ready=True)[0] == 200
while True:
    code,w = call(url,"/window",token)
    if code == 204:
        time.sleep(.05); continue
    if code != 200:
        raise RuntimeError(code)
    if w.get("terminal") == "completed":
        assert call(url,"/terminal",token)[0] == 200
        assert call(url,"/terminal-ack?completed_rounds="+str(w["completed_rounds"]),
                    token,post=True)[0] == 200
        break
    decision = {"protocol":w["protocol"],"round":w["round"],
                "observed_revision":w["observation"]["market_revision"],"actions":[]}
    assert call(url,"/decision",token,decision)[0] == 202
```
The reference helper is pure stdlib; an agent may use any HTTP library/language against the machine-readable `contract`, not the host Python package. No backend subprocess launch of arbitrary entrant code. The provided product test invokes a frozen reference policy **in the separate test client process only**, not in the server. This is not OS security isolation evidence.

## Trusted simulator/operator
Simulator permits deliberate scoped information interventions while a live decision is active, with no price-setting API. Human or agent operator sees public observations at `public`, exact boundary at `operator-state`. In a separate trusted shell:
```powershell
$env:MW_PRODUCT_OPERATOR_TOKEN = "<operator token only>"
marketworld-product-client $base operator-state
```
Schedule one future-round typed immutable event. Quote revision/tick/round exactly from the current boundary; operator has a separate credential and cannot inspect own-account/participant endpoint. Example:
```json
{"event_id":"director-first","kind":"rumor","audience":"entrant:entrant","industry":"materials","release_round":5,"expected_round":2,"expected_tick":122,"expected_revision":23456,"headline":"Unconfirmed distributor warning.","signal_bps":5000}
```
Use `marketworld-product-client $base event --file .\event.json` (client reads local JSON; path never sent to server). Public audience influences background sentiment only after actual release; targeted private packet arrives only in recipient's scoped request. Truth kind accepts symbol instead of headline/signal and references already released observable reference mark, not a secret future fact; correction accepts corrects_event_id only, same audience/industry, after target released, no retroactive deletes. Reactor trading may lose money or do nothing, no guaranteed market response. Do not mistake issuer industry for causality or a guaranteed recommendation. The regular free simulator remains available through legacy controls and PR41 manual CLI; this standard six-window product simulator supports explicit per-decision 1..120s budget via `--decision-seconds` (default30) and `--wall INTEGER` overall budget, both chosen before launch, no mid-window extension. Existing paced-intraday/raw-clock tests are retained, not conflated with this fast-forward research session.

With `--physical`, exactly one trusted physical intervention can be submitted after the actual D5 completed boundary, via `operator-state` and `physical --file .\command.json`. It requires a matching live request and typed command; actual accepted physical ledger and unchanged before/after exchange state are independently verified. Physical and rehearsal use exact30s decision budget. With --physical --early-fact, a fixed separately qualified grant releases an authenticated commitment at D6/w0 (round37) exclusively to the entrant: private_physical_fact contains the already accepted future intervention action target, duration, rates and public disclosure cutoff. This is an actual committed future action fact, not future realized demand, prices, earnings or a guaranteed payoff. The packet is immutable and independently rederived from authenticated operator receipt, actual ledger and grant; unauthorized/public routes omit it completely. Default --physical has no early fact. The trusted operator launch chooses that grant prospectively before the run. Do not reveal physical operator request/nonce/private provenance to an entrant.

## Benchmark rehearsal
```powershell
marketworld-product-session .\rehearsal --mode benchmark-rehearsal
```
This is an unranked protocol rehearsal, fixed known engineering seed and standard profile, no live operator events or physical intervention. /ready requires the explicit X-MarketWorld-Terminal-Ack: v1 capability and actual terminal ACK; no silent success without it. Lifecycle /ready and /terminal-ack accept empty bodies only. Trusted simulator may use the old no-capability client, but its terminal report explicitly says research-market-completed-no-terminal-ack with unconfirmed delivery, not participant completion. It preserves the same entrant API and observable world, but rejects intervention requests403. Actual competition needs immutable preregistered edition/scenario/seed commitments, independent actor isolation and comparable timing, independently verified scoring/cohort eligibility. The separate registry is a read-only public research board, not yet competition admission. User retains the free simulator functionality; no simplification/removal of legacy modes. Public branch code preserves source ancestry of both parent research branches.

## Validation limits and inspiration
Borrowed concepts (no copied implementation): [PettingZoo AEC](https://github.com/Farama-Foundation/PettingZoo), [OpenSpiel](https://github.com/google-deepmind/open_spiel), [Inspect AI external agent bridge](https://github.com/UKGovernmentBEIS/inspect_ai): explicit observation/action interface, separate trusted host and external agent, terminal lifecycle and action conformance. This remains MarketWorld's original matching and storage architecture. Actual qualification is known-seed engineering evidence, no formal rank, protected future seed trial, LLM skill separation or real-hour performance claim.

The real product integration probe uses separate operator and entrant HTTP processes, 180 actual decisions and exact durable matching, independently verified chain/ledger/tape. It includes physical comparator, public rumor against no-edit benchmark rehearsal, and malformed/stale/duplicate decisions, actual correction, terminal handoff. Cross-run comparison excludes only raw hash chain identity (registration token hashes differ naturally); semantic ordered action/trade tape, independently verified individual chains, public projection and other comparator facts must match. No lowering of actual decision deadlines. Full native qualification must be distinguished from source-only evidence.

Fresh exact PR44 launcher originally failed FastAPI registration because union dict|Response annotations required explicit response_model=None; the child fixes this on both public and terminal routes and runs actual import/launcher tests after final typing and formatting. This is a product startup failure, not concealed or a market timing issue. Original red PR44 remains frozen.

Product transport explicitly uses the standard asyncio loop so optional uvicorn[standard] uvloop installation cannot select an incompatible transport. This is scoped only to the product adapter, not older simulator/control settings. Exact PR45 Linux default uvloop reset is retained as a failed dependency compatibility case; native Windows asyncio product proof remains valid. Ingress and decision deadlines are unchanged.

## Scripted exam demonstration: equal precommitted stimulus, no discretionary operator

The scripted-exam-demo mode is separate from simulator (human/operator discretionary intervention) and benchmark-rehearsal (no interventions, unranked protocol practice). It is an actual comparable engineering demo, not yet an official competition. It supports precommitted stimulus rather than deleting simulator intervention functionality. The known-seed plan fixture is tools/exam_stimulus_known_demo.json, exact SHA256 2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5, standard V2, 20 firms/100 backgrounds, 120 continuous traded history and 180 formal HTTP decisions, fixed 30s decisions / 600s whole-trial observed wall budget and 1GiB sampled RSS/workspace. This fixture is public engineering evidence, not a hidden competition seed.

Before either entrant starts, trusted coordinator freezes a separate immutable launch edition JSON (canonical sorted compact UTF-8 + LF) and externally approved SHA256. It binds exact host source commit/tree, installed source module digest (run python -m marketworld.scenarios.exam_launch to obtain map and digest), plan commitment/edition/script/seed commitments, exact endpoint version and budget, a list of at least two distinct operator-attested solver ID/artifact/invocation hashes, and both rank/score eligibility false. Host verifies exact manifest bytes, actual installed file digest, selected solver identity and frozen world options before serving any market. Git/source tree identity is operator-precommitted; actual native qualification separately verifies installed bytes and exact source checkout. No claim untrusted remote solver identity is cryptographically authenticated merely from operator metadata.

Launch only after that external edition is approved:
```powershell
marketworld-product-session .\exam-first --mode scripted-exam-demo --exam-manifest .\tools\exam_stimulus_known_demo.json --exam-sha 2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5 --exam-launch-edition .\approved-launch-edition.json --exam-edition-sha APPROVED_EDITION_SHA --solver-id FIRST_SOLVER_ID
```
Do not specify --physical, --early-fact, changed deadline/wall or arbitrary board input. The frozen plan itself chooses the physical/authorized grant. The trusted internal operator action signs only the precommitted command when the actual D5 boundary is reached; no discretionary operator endpoint remains enabled in this mode. Actual public rumor/correction releases occur strictly at their committed rounds, authenticated private fact derived only from accepted future physical commitment at the authorized release, not a future realized outcome. All independent worlds see the same stimulus plan; market responses may differ because agents trade. Operator/API edits return403 even on an active decision. Public and participant contract expose commitment digests only, never raw private plan, future event schedule, hidden source data or other entrant artifacts.

The entrant may use the same contract, ready (v1 terminal acknowledgement mandatory), window, decision, status, terminal, ack HTTP lifecycle, as in other modes. Check /contract advertised version and exam_commitment.launch_edition_sha256 against what the trusted coordinator approved before ready. Current committed plan metadata is safe public identity only. Actual private-exam-manifest.json, private-exam-launch-edition.json, operator-attested private-exam-invocation.json, private-product-journal.jsonl and product-research-report.json remain operator-side evidence and must not be shared with entrants. Participant-only participant-result.json contains actual own marked state; no forced liquidation. Independent post-run adapter must verify exact same plan/source/edition, actual participant trace and terminal ACK, actual ledger/tape and journal, and the complete matched entrant cohort before a public demonstration board is published. Missing, late, corrupted or unverifiable worlds must not get fabricated score values.

## Read-only public engineering board
The native-qualified registry query modules remain isolated; they do not admit formal ranking. Serve an operator-approved PUBLIC publication envelope and independently held canonical-object SHA:
```powershell
marketworld-product-board known-seed-demo .\docs\research\exam-cohort-demo-linux-board.json --sha256 9741fa13c47a1892763850d318c9aa1de31cb16905ca526c8b80ea284093f1df
```
This known board is the separately verified PR35 engineering cohort, not scripted exam results. The command prints loopback URL. GET /v1/research/leaderboards lists configured board IDs and official_ranking:false; GET /v1/research/leaderboards/known-seed-demo returns the approved envelope, ranking/score false. Tampered file or digest rejects409; unknown ID404. No write/import or filesystem-path route. Serve board separately after exams or supply a previously approved board to simulator/rehearsal using --board ID PUBLIC_FILE SHA256. Scripted exam refuses arbitrary live board configuration to avoid divergent prior information opportunities; this does not remove the free simulator or the separate board service. New scripted demo cohort will require a separately verified receipt publication, with explicit metric directions, completeness/coverage and known-seed limitations. No official rank from either board.
