# Owner-local endogenous Windows participant product

This **separate opt-in** uses the same source-pinned Windows engine and local fee/settlement contract as the verified research block (host source 2d1b98). Existing free simulator, control/paced product, and hosted research workflows are unchanged. No Internet, account creation, secret seed, or shell script is needed for the included example. This is a local **unranked** accelerated session, not a blind benchmark or hostile-code sandbox. Same-user and administrator processes can access same-user files. Only use trusted Agent programs.

## Run the included example

From PowerShell in the extracted product root:

```powershell
.\ProductEndogenousSession.cmd example-manifest --output .\example-agent.json
.\ProductEndogenousSession.cmd prepare --seed 123456789 --policy-manifest .\example-agent.json
```

Preparation creates a fresh owner/SYSTEM-protected folder directly in LocalAppData. It writes exact frozen economic, source, fee and admission records and prints a JSON record with `session`, `precommit_sha256` and `activation_sha256`. It creates no exchange or SQLite DB. Use those exact three values:

```powershell
.\ProductEndogenousSession.cmd run --session "<session>" --precommit-sha256 "<precommit_sha256>" --activation-sha256 "<activation_sha256>"
```

To stop an active session from a second PowerShell window, use the exact same three committed values:
```powershell
.\ProductEndogenousSession.cmd request-stop --session "<session>" --precommit-sha256 "<precommit_sha256>" --activation-sha256 "<activation_sha256>"
```
This requests an owner stop; wait for `safe-local-product-status.json` to report `owner-session-stopped-retained`. The native supervisor terminates the process tree, waits and removes the bearer handoff. A concurrent completion and stop are atomically arbitrated: a completed attempt is never relabeled; repeated stops are safe. Do not hard-kill the supervisor if orderly stop is possible.

For an explicit path, add `--session "$env:LOCALAPPDATA\MarketWorld-local-mytrial"` to prepare. It must be fresh. A session has one attempt; failures stay in place. A new owner experiment needs a new preparation. The example buys a 10-share quoted lot and later attempts to sell it. It is not an optimal policy.

## Your own Agent

Create a JSON file with `version` set to `marketworld-owner-agent-command-v1`, `argv` an array of arguments beginning with an absolute executable path (a real .exe, no shell or .cmd), and `files` mapping that executable and every declared code/artifact path to SHA256. For example, a Python Agent may use the packaged endogenous-runtime/python.exe and an absolute script path. PowerShell's Get-FileHash -Algorithm SHA256 supplies those hashes. Use normal JSON escaping for backslashes. No environment secrets in your manifest. All declared files are checked at prepare, run, actual gateway startup and completion; this does not attest undeclared modules or remote services.

The product-owned gateway opens the actual scoped loopback SDK and records its verified HTTP trace. Your external process (not imported into the market host) speaks UTF-8 JSON Lines on stdin/stdout. No progress/logging on stdout; stderr is retained privately. Every input line is an object with:

- `version`: `marketworld-owner-agent-jsonl-v1`
- `kind`: `open` (actual contract/history), `window` (verified current observation and own fee cut), or `terminal` (verified actual terminal/ACK)
- `value`: the corresponding SDK result.

For each window only, respond with one JSON line:

```json
{"version":"marketworld-owner-agent-jsonl-v1","round":1,"actions":[]}
```

An empty actions array holds. Up to 16 actions may be submitted. Example buy limit order:
```json
{"kind":"submit","order_id":"my-unique-1","instrument_id":"F01","side":"buy","price_ticks":5267,"quantity":10}
```
Use actual current executable quote/quantity, not hard-coded prices. A cancel is `{"kind":"cancel","order_id":"my-unique-1"}`. On `open`, initialize history/state without replying. On `terminal`, exit 0; the SDK already verified and acknowledged the actual completion. The example code shows how to consume frames directly.

**Decision time is exactly 2 seconds** in this accelerated 720-window/180-decision profile. This includes gateway overhead. Slow remote inference does not automatically qualify; use a suitably fast Agent/client or the existing real-time product for different pacing. Only a genuine terminal ACK and independent actual action/receipt/settlement replay can pass this result. An arbitrary black-box Agent cannot prove reproducible policy selection, and there is no selector parity or ranking claim here.

## Outputs

The protected session has `safe-local-product-status.json` and, after genuine independent verification, `safe-independent-local-result.json`. The latter retains the original exact primary verifier result schema (private-source hashes, actual settlement, risk/market diagnostics, resources, paid receipts, terminal ACK); the former explicitly says selector not verified, ranking/score false and actual replay status. Cash-only returns differ from marks and hypothetical exit. Unsupported risk measures remain null. The protected operator store and raw SDK trace stay at their original private local paths; no automatic upload, raw publication, or cleanup of evidence. The temporary bearer handoff is removed when the owner supervisor closes the listener (the same-owner process boundary is not a hostile sandbox). A failure is retained, never silently retried.
