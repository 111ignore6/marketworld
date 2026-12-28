# Director information pilot v1 (research only)
Exact parent PR35 f516b1805401a6e2ae4f43676f887b4afdbdd415. No changes to engine, formal scoring, default run, or existing public endpoints. Eight actual V14 Lab windows, seed 42, 20 firms, 100 background actors, generated reference history rather than continuous traded prehistory. This is an information experiment, not physical intervention or a full contest.

## Try the operator experience
Install the repository with Python 3.12, then from repository root:
```
python tools/director_information/pilot.py director-example --mode interactive --seconds 15
```
A private controller console prints an ephemeral loopback URL and two separate tokens. Keep them private. In a separate shell set MW_DIRECTOR_OPERATOR_TOKEN for operator and MW_DIRECTOR_ENTRANT_TOKEN for entrant. Use client.py with the printed URL:
```
python tools/director_information/client.py http://127.0.0.1:PORT state
python tools/director_information/client.py http://127.0.0.1:PORT public
python tools/director_information/client.py http://127.0.0.1:PORT entrant
```
Operator can submit one JSON object via `event --event-json JSON`; take expected_tick and expected_revision from state, and choose a later release_tick (max 8). Example after tick 1:
```json
{"event_id":"director-supply-note","kind":"rumor","audience":"entrant:entrant","industry":"materials","release_tick":3,"expected_tick":1,"expected_revision":104,"headline":"Unconfirmed distributor report of possible shortage.","signal_bps":5000}
```
Revision 104 is illustrative, use the returned exact revision. After release, schedule a correction using a fresh event ID, kind correction, same industry and exact audience, future release_tick and corrects_event_id "director-supply-note". The old message remains in the recipient history. A truth event instead has kind truth and symbol, and generates a truthful *already observed* reference-price statement as of the operator's submission. There is no claim that this creates an insider advantage. Arbitrary operator claims cannot be stamped true; future macro-event truth would require a trusted committed actual physical intervention receipt with independently verified fact/provenance and an audience release policy. No such integration in this pilot.

Run `python tools/director_information/verify.py OUTPUT` for four matched arms and three objective regenerations from admitted journals, and `python tools/director_information/manual_acceptance.py OUTPUT` for separately launched operator/recipient CLI processes during a live market. The interactive mode entrant holds; the private-trade engineering fixture is explicitly separate and reacts to delivered rumor/correction by buying/selling 10 shares at observable quotes. No genuine LLM process here.

## Evidence and boundary
All releases leave actual exchange state unchanged immediately before actor execution. Public rumor feeds existing public sentiment, influencing background order choices. Private packet is not added to public catalog or sentiment, but recipient receives it under separate bearer auth. A deterministic fixture buys/sells through the original order API; no synthetic fill or manual price editing. Replay reconstructs the same journal and state from same seed and admitted events, then confirms read-only durable DB recovery. Hash chain is not an external signature, does not replace trusted artifact commitment or verify actor identities. A new pilot is used for replay; no crash-resume support or atomic cross-database commit guarantee. Credential isolation here is protocol-only local loopback, not process/filesystem isolation.

At seed 42 private hold matched baseline exactly, private reaction traded F01 10 shares at 1363 then 1362 with terminal -22 minor units (spread and fees), public rumor produced 64 more background orders and fills; correction removes sentiment but cannot undo previous trading and inventory. These are useful behavioral opportunities (including loss), not demonstrated skill differentiation or universal economic effects. Test deliberately uses large artificial signal +5000 bps; it must not be treated as calibrated. Public rumor changes actual mass trading; the author-selected intensity is a confound. Interactive user-selected asymmetric cases cannot be ranked as fair comparisons.

## Gaps exposed by actual operator workflow
The state/revision CAS makes a stale form fail rather than inject at an unintended boundary, but forces operator to refresh then submit; a GUI needs state freshness, explicit effect/release previews and a clear rejection reason (current 409 is deliberately generic). CLI JSON is cumbersome and requires separate credentials; no journal reader UI, actual multi-entrant contest, scoped background-role feed, durable resume, or independent participant transport. Direct user manual sessions are unranked, and broad private truth delivery needs verified macro truth rather than operator free text. Scope is a partial reference-history pilot, no real-time performance qualification. The separate director journal contract and physical economic path must be reviewed together before integration.
