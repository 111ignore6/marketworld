# MarketWorld participant terminal v1

The participant workbench is a separate same-origin, local HTTP client on the existing economic entrant listener. It is intended for a human first-user experience, API debugging, and observing the participant-side information boundary. It is not an extra participant attached to an active AI agent, a matching engine, an operator panel, or an independent scoring implementation.

## Launch from the Windows terminal

1. Start the Windows portable package with Terminal.cmd and paste the operator token into the operator terminal.
2. Create an economic experiment with external HTTP entrant, continuous history and a suitable decision budget. For deliberate manual participation select budgeted mode (60 seconds) and allow enough whole-trial wall time; 180 windows still require an explicit decision or hold in each window.
3. After the worker waits for the entrant, explicitly show its scoped session credentials. Follow **打开独立参赛工作台** and separately paste only the participant token. The link contains no credential. Do not connect an external Agent and a participant browser to the same run.
4. Review the observed account, quotes/depth, public profiles and history/news. Add one or more exact buy/sell/cancel actions, then submit the current round, or explicitly hold. No automatic orders, automatic holds or skips. A transport acknowledgement is not an execution receipt. Observe returned fills and accepted/rejected actions at the next round.
5. After the verified terminal message, the browser acknowledges only the completely observed and submitted exact round sequence. Final independently replayed metrics remain on the operator terminal.

The workbench is a static allowlist on the existing entrant listener: /participant, /participant/participant.css and /participant/participant.js. The existing /ready, /window, /decision and /terminal-ack contract is unchanged and bearer-guarded. No cross-origin network access, no persistent token storage, no credentials in URLs, no system Node or CDN. As with other local paths, the trusted local workspace is not an OS security sandbox. Reload loses in-memory state; do not join a run whose first decision was consumed by another client.

The public reference history remains separate from actual historical traded bars. Null bars are not interpolated into trades. Mark-to-market estimates only use actual print provenance and are not official scores. Quotes show the available top level, not deeper liquidity. The interface accumulates only the disclosures, profiles and news actually received in its windows; it does not query a separate information endpoint or claim full financial statements. The final terminal packet does not contain the last round's receipts; rely on the independently replayed operator report. Any partial execution-update pages are explicitly marked incomplete.

## Automated acceptance

The dedicated browser harness builds a real Windows package, starts ControlServer.cmd, connects the operator to the actual HTTP entrant workbench and runs 180 browser decisions against a 12-company/50-background-market continuous trial, including actual buy and sell and explicit holds. It distinguishes transport acknowledgements from actual subsequent receipts/fills, verifies credential isolation, mobile width, no external network and final independent score/database/report digests. The source Chromium mode is diagnostic, not a substitute for packaged Windows Edge certification. No market simulation is mocked.

Actual source test (Chromium 141.0.7390.37): 120 historical sessions + 180 complete browser decisions (two accepted/matched actions and 178 explicit holds), terminal acknowledgement, independent read-only replay with unchanged database and report, verified mobile width, CSP and network/credential isolation, normal host/worker shutdown. Two repeated complete source runs passed. See participant-terminal-source-2026-12-28.json for the final source run. Source diagnostics required a downloaded headless shell due to sandbox limitations in the full Chromium binary; native packaged Edge remains a separate gate.
