# Explicit HTTP terminal acknowledgement

A Windows failure occurred after a successfully completed external HTTP trial:
the child exited nonzero while the server was being closed, with stderr
discarded. The previous sample treated any URLError or HTTP 410 after at
least one received round as success, but raw socket resets or remote
disconnects could escape that handler. Abrupt partial termination could also
be reported as successful by that logic. The exact Windows exception was
unavailable; the race is a concrete protocol deficiency, not a proven
historical exception diagnosis.

The bundled entrant now negotiates terminal acknowledgement v1 using
X-MarketWorld-Terminal-Ack: v1 on POST /ready. The authenticated ready response
echoes terminal_ack: v1. Legacy clients omitting the capability retain their
existing ready/window/close behavior and are **not terminal-ack certified**.

After all formal decisions have been applied and the independent durable
recovery verifies market results, the operator publishes an explicit terminal
message through GET /window for an enrolled entrant:

    {"terminal":"completed","completed_rounds":180}

The entrant must check the exact number of completed decisions and then POST
/terminal-ack?completed_rounds=180 with the same observation credential.
The operator requires this exact authenticated acknowledgement within five
seconds (separate from, and not a relaxation of, the decision deadline).
Acknowledgement is recorded only after the ASGI response send. The operator
does not write its completed report until the negotiated acknowledgement is
received; timeout remains a failed trial with a distinct terminal-ack failure
stage. Before publishing this terminal message, the operator reserves the full
five-second acknowledgement interval within the remaining trial wall budget
and checks the current resource limits. Insufficient remaining wall budget
fails with `http_terminal_ack_budget_insufficient` without publishing terminal
completion. Legacy clients need no reservation because no acknowledgement is
required. The message signifies verified market completion, not final operator
admission: post-acknowledgement resource checks and successful report writing
remain necessary. Old clients have http_terminal_acknowledged=false; the sample has true
only after actual acknowledgement. The bounded shutdown timeout stays unchanged.

The client does not infer successful completion from any disconnect after
partial decisions, and retries transient polling and POST delivery only within
their existing bounded deadlines. The bridge retains just the last accepted
transport message, so retry of the exact last canonical decision returns
already_received even after the operator consumed the original. It never
re-enqueues or reapplies an action; conflicting, older or future decisions
remain rejected. Upon already verified terminal completion, an acknowledgement
response lost during server shutdown can be retried for two seconds. If it is
still lost, the operator's independent acknowledgement gate determines whether
the trial succeeds (the entrant has already received an explicit completion
message, not an inferred connection close).

Sample failure diagnostics on stderr are bounded structured class names,
fixed phase name and numeric errno/winerror/HTTP status only; no raw exception,
tokens, URLs, filenames or decision contents. The real subprocess test keeps
its five-second post-close wait and exit-code-zero requirement and reports only
recognized structured diagnostic fields or an unclassified stderr byte count.

Linux actual loopback tests exercise authenticated terminal handshake, refused
wrong round/unauthed ACK, bounded acknowledgement timeout, exact last-decision
retries without resolving the next window, raw reset/disconnect retry,
abrupt partial close with a real external cash entrant (nonzero exit), and
the existing full actual separate HTTP entrant with continuous history,
information and financial disclosures, recovered market report and terminal
acknowledgement. This is a protocol/lifecycle fix, not a market or scoring
change. Native Windows tests are required before attributing the original
failure or claiming it fixed.
