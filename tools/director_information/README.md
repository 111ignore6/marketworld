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

## Follow-up: actual manual participant actions (separate research version)

Original PR38 is frozen and its interactive mode is **observe/hold only**. This follow-up adds a different executable:
\`\`\`
python tools/director_information/participant_pilot.py director-trading-example --seconds 30
\`\`\`
This is an eight-step actual market with an explicit operator/participant input period after each background update; it is **not** the 5-second official cadence. Increase the per-window seconds up to 120 for manual experimentation. Separate role credentials from the launch console into separate shell environments. On the participant shell:
\`\`\`
python tools/director_information/client.py http://127.0.0.1:PORT participant-state
\`\`\`
This is the complete current scoped snapshot: latest released public world/reference information, live current market quotes, own available/reserved cash and positions, own open orders and up to 16 recent own execution receipts, director messages delivered to this recipient. \`best_bid\` and \`best_ask\` are [price_ticks, first FIFO order's remaining quantity], **not aggregated level depth**. They are null if there is no quote. References are not executions. Fee 5 bps, 1-share unit. Public observer gets quotes/public world and public director messages only, never own account/receipt or targeted private rumor. Truth remains only a verified previously observed reference, not a secret future macro fact.

Copy exact current \`tick\` and \`revision\` from \`participant-state\`, not a previous tick or future quote. Select an observable symbol/side/limit/quantity. Examples (illustrative tick/revision/price; use the actual snapshot):
\`\`\`
python tools/director_information/client.py http://127.0.0.1:PORT action --action-json '{"action_id":"buy-1","kind":"submit","expected_tick":3,"expected_revision":473,"order_id":"my-buy","symbol":"F01","side":"buy","limit_ticks":1363,"quantity":10}'
python tools/director_information/client.py http://127.0.0.1:PORT action --action-json '{"action_id":"cancel-1","kind":"cancel","expected_tick":3,"expected_revision":474,"order_id":"my-buy"}'
python tools/director_information/client.py http://127.0.0.1:PORT action --action-json '{"action_id":"done-3","kind":"hold","expected_tick":3,"expected_revision":475}'
\`\`\`
For cancellation, the order must still be live and visible in own_orders. If filled, choose a different live order or do not cancel. Hold means **explicitly finish this boundary with no additional orders**, even if earlier orders were submitted. It is not equivalent to no request/late request; the journal retains these distinctions. Every action ID is immutable. The exact same body and action ID returns the original receipt, including after revision changes; altering body under a consumed ID fails. A stale tick/revision sends 409 and never reprices or retries automatically. Refresh and choose a new action ID for a newly reasoned order. A 503 pending receipt means retry exactly the same ID/body; do not create a second order. HTTP 200 for submit/cancel is a transport response with an actual engine receipt; check receipt.accepted and receipt.trades. The returned remaining_quantity is based on the actual post-action own-order lookup, not a fabricated fill. Process failures are not treated as a hold.

For operators, use the same operator state/event commands above. A correction must use **exactly** this typed payload, no headline or arbitrary truth:
\`\`\`json
{"event_id":"director-retract-1","kind":"correction","audience":"entrant:entrant","industry":"materials","release_tick":5,"expected_tick":4,"expected_revision":844,"corrects_event_id":"director-supply-note"}
\`\`\`
The expected revision is illustrative; use the current operator state, which changes when actual participant orders execute. The correction headline is generated from the target. If the original was public, choose public; do not broaden a private correction to public. Target must already have been released and not previously corrected. The first PR38 user tried an extra headline and received opaque 409, while exact fields accepted; the new typed error explains required schema. If a boundary changed, refresh and decide deliberately whether the event remains appropriate, then submit a fresh current expected tick/revision for a future tick.

\`python tools/director_information/participant_acceptance.py OUTPUT\` uses separately launched documented CLI processes, public quote/account and information state to create real limit orders/cancel/hold, and independently regenerates the offline journal and market from the committed commands. It does not invoke a model or give an official rank. The market owner thread executes actions after background matching and only within the current explicit input period, and all requests use separate scoped transport. No async production integration, multi-entrant support, protected process isolation or atomic crash resume. Result/replay is partial and unranked. Operator and participant capability separation is protocol-scoped; the trusted operator who launched the pilot receives both initial credentials, must distribute only the correct role's token.

## Public issuer identity, true own passive fills and session closure (v2 follow-up)

Independent PR39 first-user acceptance found a material information gap: a private materials-sector report did not supply any issuer-to-industry identity, so a participant could make a general uncertainty trade but could not identify affected securities. The current version exposes **only** the exact public company records already released at the first predecessor session (-120), with symbol, industry, listed shares and that first-public day. These records are identical for public viewers and the participant, and are not private firm capacity, costs, latent truth, secret event schedule or future prices. They do not imply a guaranteed payoff. Use the same launcher and credentials, then:
\`\`\`
python tools/director_information/client.py http://127.0.0.1:PORT participant-state --summary
python tools/director_information/client.py http://127.0.0.1:PORT public --summary
\`\`\`
The client joins already-visible director news industry to public affected issuer symbols, with current quotes and initial/last traded mark information, and own-only account/reservations/orders. The quote quantity is first FIFO order remaining quantity, not total depth. Affected issuer list is simply industry membership; the information may be unreliable, irrelevant, or already priced. Full participant-state remains available without --summary.

The own_fill_feed is an actual authenticated durable fill feed drained to the committed cursor, including passive execution even if the original order submit receipt had no trades. It retains the latest 64 specific own fills, total_seen and earlier_fills_omitted, next cursor and committed through_sequence. Each row gives own order ID, trade ID, sequence/index, symbol, side, price, quantity and executed_at; no counterparty or other participant fills. The feed is not inferred from position changes. The recent list is bounded, not a full history download endpoint.

Every current snapshot has session_status, remaining_ms (monotonic remaining time when captured), window_seconds, last_window, total_windows. Use the time together with expected_tick/revision; transport delay means a late request can still reject. No deadline extension on refresh or retry. Explicit hold ends additional decisions for this boundary but does not cancel outstanding orders. Exact previously committed action retries can still retrieve its fixed execution receipt while the host is live. When all eight input periods end, the server closes and does not accept another order. Do not treat connection refusal as successful liquidation.

After normal exit the launcher writes a separate participant-only \`OUTPUT/participant-result.json\`. The trusted operator may deliver only this file to that recipient; the containing directory also holds private journals and must not be shared wholesale. Result includes \`pilot_session_closed: true\`, \`partial: true\`, \`official_report: false\`, \`liquidated: false\`, actual final mark policy (last-trade or initial), settled cash, marked equity, residual positions, open orders and bounded own fill feed, with final tick/revision. These are read-only partial-market marks, not a guaranteed cash liquidation or official report. The underlying engine run is intentionally partial. The server is not kept alive deceptively to simulate a closed tradable market.

\`participant_acceptance.py\` now chooses the target issuer through the actual visible sector mapping and quote, not a hard-coded symbol inference. This is a deterministic engineering fixture (not a model or ranking). \`passive_fill_acceptance.py\` preserves the exact order case independently observed in archived PR39 first-use test 5c0457cd0ec3c4cdc34ddde0bac07cf10837ec5a: F08 initial seven-share buy, passive 11-share resting buy, actual seven-share passive fill from a later background tick, cancellation of remaining four. It validates a real durable fill not inferred from holdings, then retains final residual shares in the partial result rather than force-selling. Known seed and observed scenario are deliberate regression fixtures, not independent economic validation or prospective benchmark seeds. No changes to engine/official scoring, private truth or production UI.
