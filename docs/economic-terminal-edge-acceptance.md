# Actual economic terminal browser acceptance

The independent browser harness drives the local terminal through its public UI against a real supervised host and separate external entrant; no mock responses or injected operator actions. Native Windows workflow uses the exact built ZIP, launches `ControlServer.cmd`, and starts the bundled entrant with the bundled Python runtime in a restricted environment. Playwright is CI-only (pinned 1.56.0), using installed Microsoft Edge, not a product dependency.

The test registers one phase4 run (12 listed firms, 50 background traders, continuous 120-day history, 180 formal decisions, fixed seed42, fast-forward HTTP entrant), observes committed live progress, reveals/hides the session explicitly, and starts a separate actual equal-weight entrant using only the displayed URL/token. It checks participant credentials cannot authorize operator API and credentials are not in browser web storage. Completion requires actual accepted orders/fills and normal entrant exit. The UI independent evaluation must return a verified report and the same score and full state fingerprint as the worker, with the underlying database hash unchanged. Historical series must match its report commitment. A separate actual HTTP run is cancelled from the UI before an entrant connects; no formal score report or terminal session is allowed. A third actual five-second timed cash run exercises the browser quote cohort/catch-up series and cancellation without a score. The packaged timed cash comparator uses the current embedded interpreter rather than system Python. Finally, a bounded actual CLI-registered two-arm matrix is independently evaluated from the browser; all five dimensions and matched contrasts appear, with 33 unselected trials explicitly missing rather than scored. All worker identities terminate and the host shuts down without leaving its lock/listener.

Only sanitized `acceptance.json` and completed/cancelled/intraday/matrix screenshots are CI artifacts. No screenshot occurs during credential entry or revealed handoff. Fields must be cleared and masked; visible text must not contain known credentials or private workspace paths. Host logs, temporary credential file, raw workspace, browser trace/video and database are not uploaded. A failed test reports a fixed stage and exception type rather than a potentially sensitive browser error body.

Native:
```powershell
python -m pip install uv "playwright==1.56.0"
python tools/build_windows.py --output MarketWorld.zip
Expand-Archive MarketWorld.zip -DestinationPath MarketWorld
python -B -X utf8 tools/test_economic_terminal_edge.py --app MarketWorld --output edge-acceptance
```

POSIX source diagnostics, not native certification (requires source package installed and actual available Chromium):
```sh
python -m pip install "playwright==1.56.0"
python tools/test_economic_terminal_edge.py --source . --chromium /path/to/chromium --output edge-source
```

An actual source diagnostic passed Chromium 141.0.7390.37 on a live current product checkout, 120 history + 180 formal windows, 287 accepted entrant actions and 287 fills, 2.152464% simulated return, independent replay with unchanged database, cancellation, and ordinary shutdown. This is a single engineering smoke, not a representative financial performance claim or evidence that Windows Edge/portable packaging has passed. The dedicated Windows job must independently pass on its exact tested commit.


The integrated source browser gate (Chromium 141.0.7390.37) also passed the
actual two-window live intraday catch-up, timed cash cancellation without a
score, and the actual two-arm matrix browser evaluation, with 2 scored /
33 explicitly missing and all five independent dimensions plus contrasts.
Operator workflow is therefore demonstrated locally, not yet packaged Edge
certification. The browser asset wheel was checked for all three bundled files.
