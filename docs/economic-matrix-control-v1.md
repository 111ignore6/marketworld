# Operator economic matrix groups

An explicit private matrix commitment may now be submitted in groups of at
most fourteen trial arms through the typed control API. This is distinct
from the generic legacy batch, does not change the committed v3 economic
matrix, and does not launch the entire matrix implicitly.

- POST `/control/runs/economic-matrix`: operator-owned plan file path,
  expected plan SHA-256, request ID, explicit pair IDs and strategies.
  Admission verifies the entire commitment and the entrant artifact.
- GET `/control/runs/{id}/economic-matrix-status`: bounded registry and
  per-trial receipt reads; no complete private plan scan or ledger replay
  per poll. Individual receipts are labeled `reported_scored`,
  `reported_unscored`, or `reported_failed`, not independent verification.
- POST `/control/runs/economic-matrix/evaluate` with an explicit list of
  terminal group IDs: independently reconstruct and verify the claimed
  public evidence from durable market artifacts. Mixed commitments,
  duplicate trial selection, nonterminal groups and changed evidence do
  not become valid results. Failed or cancelled groups retain admitted
  partial evidence; unadmitted selected arms remain missing. The response
  contains the full matrix coverage plus registered selection and unadmitted
  groups. The full matrix is complete only when every committed arm is scored.

The normal supervisor owns a group's process and resource limits; the
existing per-trial hard limits still apply, with a separate group workspace/RSS
bound using committed plan limits and bounded replay allowance. Every group
is fresh, with no automatic retries or in-place resume. Pause/resume remains
rejected; cancel instead. Group size remains capped at fourteen. Multiple
disjoint groups can be scheduled concurrently through ordinary supervision;
operator chooses how many, and retains the full plan identity. A worker
freezes and revalidates the private plan in its own workspace before dispatch.
It can independently aggregate even if the original plan file is deleted.
The private plan and retained databases are operator-only, not exposed to
entrants. Local trusted operator and trusted entrant assumptions remain;
this is not an OS or network security sandbox.

A real installed Linux operator API test registered and executed two
continuous 5/5 actual arms from the 35-trial engineering plan, independently
verified both after deleting the original plan, and rejected a deliberately
tampered DB receipt as invalid. The remaining 33 arms stayed missing, not
ranked. Authorization, admission bounds, duplicate selection, cancellation,
unadmitted coverage and overlap tests also passed. A dedicated native Windows
workflow runs the same test with the original 20 companies and 100 funded
background traders, two explicit arms, fixed 180-second per-arm guard, and
no retry; this is not the separately running 175-arm full engineering matrix.

Native run 52113909309 passed typed admission/auth/bounds but the initial
original-scale two-arm group test hit its separate 300-second outer test
deadline before the worker completed. No completed result or timing claim
was retained, and the original per-arm 180-second limit was not changed.
The follow-up explicitly tests two separate one-arm groups, each still
limited to 300s externally and 180s per arm, then independently aggregates
the disjoint terminal groups. It also executes the smaller actual two-arm
control test. This is a distinct normal operator scheduling topology,
not retroactive passage of the original timed-out test. Each timeout
reports safe progress and explicitly cancels its worker.

The next native diagnostic retains the combined two-group acceptance and adds
independent fresh-job single-arm cash/equal-weight runs. Each uses a short,
fresh pytest workspace and still requires actual independent replay, the
same original 20/100 continuous 120+180 fixture, 180s trial budget and 300s
outer guard. No retries. A worker exit code 1 is a dispatch aggregate marking
at least one claimed arm failed, missing, unscored or invalid, not necessarily
a process crash. On success or failure the acceptance prints bounded
allowlisted numeric timing and budget evidence, sample resource/stage totals,
file hashes for the exact retained world configuration and market manifest,
receipt status and independently reported aggregate counts. It never prints
raw failure/log text, paths, tokens or private world/entrant seeds.

The prior 175-arm CLI run used packaged Python, five engineering world seeds,
and a different policy-seed root. The operator test uses installed Python,
one of those world seeds and its own policy-seed root, with the same committed
per-arm limits and economic settings. Consequently the old 175-arm result
does not certify this control topology or prove a systemic control defect.
The fresh-job arms distinguish repeatable failures from residual host
contention; resource/stage evidence is required before attributing an exit
to durability I/O, decision timeout, replay, or control overhead.

The [subsequent native Windows diagnostic](https://github.com/111ignore6/marketworld/actions/runs/52117608980)
passed the two separate original-size jobs (cash 54.75s and equal-weight
89.50s test wall, one test each) and the combined control job (four tests
passed, two fresh-job-only tests skipped, 190.08s total across multiple
trial workers). Both exact 180s trial gates and 300s outer guards remained.
The previous failures remain valid evidence; the later run establishes
passing native acceptance, not a guaranteed absence of host variance.
The unified product branch enables the same dedicated workflow.
