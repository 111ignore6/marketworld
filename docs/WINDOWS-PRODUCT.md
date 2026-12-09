# Running MarketWorld on Windows

This is the operator view: what to install, how to check the installation, and
what the current build does and does not do. The certification work happens in
CI on dedicated runners; this page is about a machine a person sits in front of.

## Requirements

| Requirement | Version | Why |
|---|---|---|
| Windows | 10 or 11, 64-bit | The supported operator platform |
| Python | 3.12 or newer | Declared in `pyproject.toml` |
| Free disk | 2 GiB minimum for experiments; much more for certification | A 100k-action run needs tens of MiB; a 1M run needs hundreds |
| SQLite | 3.35 or newer (bundled with Python 3.12+) | WAL plus JSON functions |

Optional: the `storage-next` extra (`zstandard`, `lz4`) is required by the V14
layout pair. `marketworld-doctor` reports it as a warning, not a failure, because
experiments run without it.

## Install and verify

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[storage-next]"
marketworld-doctor
```

`marketworld-doctor` prints one line per check and exits `0` only when every
required check passes. `--json` gives the same data for scripts; `--data-root`
and `--control-root` point it at other locations.

One check deserves its own line in this guide: `worker` runs
`<interpreter> -c "import marketworld"` in a child process, because that is what
an experiment does. On a machine with several Pythons, the supervisor inherits
`PATH` verbatim, and a bare `python` can be an interpreter that never installed
the package - the run then dies with `ModuleNotFoundError: No module named
'marketworld'` after it has already been queued. Pass `--worker-python` to check
the interpreter you actually intend to use.

```
[ok  ] python: 3.14.4 (requires >= 3.12)
[ok  ] packages: required packages import cleanly
[ok  ] worker: <interpreter> imports marketworld
[ok  ] codecs: optional storage codecs available
[ok  ] sqlite: 3.50.4 (requires >= 3.35)
[ok  ] data: data is writable
[ok  ] space: 82512 MiB free in data
[ok  ] control: data\control: {}
```

Exit `2` means the doctor itself could not run; treat that as "unknown", not
"healthy".

## Run one experiment

```powershell
marketworld-benchmark --pairs 10000 --workload matched --database run.sqlite3 --json-output report.json
```

The report carries the timing, storage and verification sections; `--workload`
selects the market shape. This is the same entry point the control plane uses as
a worker in its integration test.

## Run several experiments

```powershell
marketworld-control --root data/control create --request-id exp-1 --config-file exp-1.json
marketworld-control --root data/control supervise --max-parallel 2 --until-idle
marketworld-control --root data/control list
marketworld-control --root data/control status
marketworld-control --root data/control prune --older-than-seconds 2592000
```

`exp-1.json` names the worker command explicitly, using the interpreter that has
MarketWorld installed:

```json
{
  "command": [
    ".venv\Scripts\python.exe", "-m", "marketworld.benchmarks.profile",
    "--pairs", "10000", "--workload", "matched",
    "--database", "market.sqlite3", "--json-output", "report.json"
  ]
}
```

The child inherits a small allowlisted environment (`PATH`, `SYSTEMROOT`, `TEMP`
and friends) and runs with the run workspace as its working directory, so
relative database and report paths land in that workspace. `PATH` is inherited
verbatim: a bare `python` resolves to whatever the supervisor's own environment
would run, which on a machine with several interpreters is usually not the one
that can import `marketworld`. Name the interpreter, or start the supervisor from
an activated environment.

A run whose config has no `command` - and no `--worker-command` fallback on the
command line - fails on its own with `worker_spec_invalid`; the supervisor keeps
draining the rest of the queue.

Each run gets its own workspace, environment allowlist, workspace lock and
artifact manifest; the supervisor bounds parallelism, heartbeats, records peak
RSS and CPU per run in the audit chain, and acts on the whole process tree when a
run is paused or cancelled.

To expose the same control plane from the application instead:

```python
create_app(RunManager(), control_root=Path("data/control"), control_operator_token="<32+ chars>")
```

## What this build does not do yet

- No installer or signed binary. Installation is a virtual environment and
  `pip install`; there is no MSI, no updater, no service registration.
- No CPU, memory or disk quotas. The only resource gate is a free-space
  preflight before a run starts.
- No OS-level sandbox. Run isolation is a separate process with its own workspace
  and environment, which is not the same thing.
- No multi-user support. The control plane assumes one operator on one machine;
  the optional bearer token is the only access control and there is no TLS.
- Certification runs are not driven from a desktop session. They run in CI on
  GitHub-hosted runners, because the screen and the million-action matrix need a
  clean, reproducible machine.

## First run

Three commands, in order, tell you whether the installation works and how the
storage behaves:

```
marketworld-doctor            # environment: python, packages, codecs, worker, sqlite, data, space
marketworld-smoke             # writes a run, checkpoints it, recovers it, compares state
marketworld-benchmark-suite   # the certification stages at laptop scale, one table
```

`marketworld-doctor` exits 0 when the installation is usable, 1 when a check fails
and 2 when the check itself could not run. `marketworld-smoke` exits 0 only when the
independently recovered state and the reopened state both match the written one; it
prints the three fingerprints so a mismatch is visible rather than inferred.
`marketworld-benchmark-suite` runs `generate-v8`, `online-v14` and `verify-v14` for
each workload and reports actions, fills, the reference and candidate peaks, the
retained file family, the reduction, the write rate and whether verification
passed. Two workloads at 1000 pairs take about fifteen seconds.

## Multi-run control plane

`marketworld-control` registers, supervises and archives independent runs. A cycle
that has been verified end to end on this checkout:

```
marketworld-control --root R create --request-id demo-1 --label "first run"
marketworld-control --root R list
marketworld-control --root R events <run_id>      # the id printed by create
marketworld-control --root R act <run_id> start
marketworld-control --root R status               # includes the audit head
marketworld-control --root R audit                # verifies the append-only chain
```

`--request-id` names the request; the run gets its own id, and the event log and
`act` take that id. `status` reports the audit chain head and whether it is intact,
`audit` recomputes it. Resource sampling in this plane is observation: there are no
hard quotas and no OS sandbox.
