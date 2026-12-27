# Economic timing policies v1

Fast-forward remains the default; its logical six decision windows/day are
not a claim of a timed contest. The opt-in timing profiles are:

| Mode | Formal window period | Nominal 30-day / 180-window duration | Decision deadline |
| --- | ---: | ---: | --- |
| fast-forward | none | observed compute time only | External default 30s, configurable; in-process cash default retains original behavior. |
| paced-standard | 20s | 3600s | default 10s; explicit positive budget strictly below 20s |
| paced-accelerated | 2s | 360s | default 1s; explicit positive budget strictly below 2s |
| budgeted | none | observed compute and response time | explicit 10, 30, or 60s for each external decision |

A 60-day 360-window pressure profile doubles the nominal paced duration. These
are six scheduled decision windows/day; a separate five-second intraday
stream is not certified by this implementation.

```bash
marketworld-economic-trial --output timed-accelerated --profile phase4 \
  --timing-mode paced-accelerated --decision-timeout 1

marketworld-economic-trial --output timed-standard --profile phase4 \
  --timing-mode paced-standard --decision-timeout 10 --max-wall-seconds 4500

marketworld-economic-trial --output budget30 --profile phase4 \
  --timing-mode budgeted --decision-timeout 30
```

All non-fast modes require a real external decision transport, either the
existing ProcessDecider or the [local HTTP entrant](economic-http-entrant-v1.md).
If the CLI receives
no `--entrant-command`, it launches a small standard-library no-trade process
instead of exempting Cash from deadlines. A caller may use any trusted external
agent via the existing JSON command field. Externally timed decisions receive
public `timing` metadata indicating their mode, budget, and fixed window period
if applicable. The mode never exposes operator seed or future scenario facts.

## Fixed schedule and failure handling

The schedule anchors once to the monotonic clock **after** the public world,
predecessor history (if requested), durable genesis, and formal manager
admission. Window i opens at `anchor + (i-1)*period` and must finish durable
actions and its public evidence by `anchor + i*period`. Idle time is an actual
wait **before** subsequent windows; the last window closes at its scheduled
end, before terminal scoring and sealing. There is no synthetic post-run delay
that makes a fast-forward simulation look paced. Sending the request and
waiting for the external model never occurs inside a database transaction.

A maximum 50 ms OS wake tolerance applies to opening/closing scheduling jitter
and is recorded, not added to the decision/commit deadline. No subsequent
window shifts to accommodate a slow earlier one. If background processing
leaves too little time to offer the entire configured decision budget, the
trial fails at admission instead of silently shortening the entrant's budget.
If external transport (including encoding and complete reply) exceeds its
deadline, the process is terminated and no stale decision is applied. If
committed actions or evidence exceed the window boundary, no following
opponent window is dropped, shifted or synthesized; the trial fails with no
score. Partial durable history remains diagnostic evidence. Clock backwards
movement or a stall during scheduled waiting also fails the trial.

The failure report identifies the window, stage, and relative boundary timing
where known; an external-decision timeout records the configured budget and
observed elapsed including cleanup. Existing failures are not scored and a
missing report is not a zero return. Keep the host awake and sufficiently
provisioned: these are measured monotonic schedules, not real-time OS or
sandbox guarantees. Host scheduling, process creation, I/O and durable market
processing can cause failure even for a no-trade agent.

## Timing/accountability

The completed report includes the actual timing mode and per-decision budget,
the spawn time (Popen return latency, not proof of full model initialization),
preformal setup, formal-window elapsed, completed decision-wall time,
terminal finalize and seal/replay elapsed. Per-window public evidence in paced
mode records scheduled and observed start offsets and observed durable action
completion; the schedule summary includes scheduled wait time, worst start
lag, final closing lag, and completed-window count. For other modes no padded
schedule is invented.

The observed whole-trial wall budget includes genesis, history, formal
windows and terminal evidence, but excludes caller-side process creation and
teardown (spawn measured separately). Unless explicitly specified, timed
modes add 900s of setup/finalization headroom to the nominal paced duration or
the sum of configured decision budgets, while fast-forward retains the
existing 900s default. The bounded resource envelope permits up to 8 hours
for a 60-day/60-second budgeted contest; it is not a promise to run the maximum.
Budgeted mode does not deliberately sleep after early decisions.

Do not compare scores from different clock modes or decision budgets as if
they were paired identical experimental settings. Existing baseline dispatch
uses the committed fast-forward policy, and a paced/budgeted matrix requires
an explicit separate timing commitment.

## Regression scope

Tests cover an injectable monotonic fake clock (no cumulative drift; exact
closing target; start/admission/commit lateness, backward/stalled clock),
three real accelerated windows with an actual external JSONL process, an actual
economic-world decision timeout with no score, whole-trial admission rules,
and an actual budgeted 180-window cash trial with independently replayed
metrics. The short three-window schedule is a scheduler/transport acceptance,
not a full paced economic benchmark. Neither a 3600s standard full trial
nor a 360s accelerated full trial was run by this regression.
