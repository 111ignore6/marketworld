# Independent paired contestant acceptance

This is an engineering and fairness smoke using two independently authored external HTTP clients, not a model leaderboard. Neither contestant implementation is imported by the harness. The policy authoring phase committed the two exact source byte hashes before the organizer selected two held-out seeds:

- contestant one: `2c5b83b5079bd87654092dd831efc2aa0ff31f9302cde844095773b4345a9c98`
- contestant two: `c67744202b97026ce8e433623ab77fbf8ef0f7c28ad9343a605687c5667f1929`
- normal: 1610043714; arm order one, two
- supply_crisis: 52525317; arm order two, one

Each actual arm launches a separate contestant process and registered experiment on the supervised typed control host. Standard 20 firms / 100 background traders, actual 120-day continuous traded predecessor history, 180 formal decisions over 30 days, same public-information and financial-statement contract for both contestants. Explicit per-arm budget: 30 seconds per decision, 600 seconds worker wall, 1 GiB RSS and workspace. Terminal acknowledgement is required; no missing results or inactive participants are admitted.

The harness verifies original and copied source SHA before/after each arm. The subprocess is launched in a separate private directory with only the copied client, individually scoped ephemeral participant session, allowlisted environment (no provider keys, proxy inheritance, operator credentials or import paths), and isolated standard-library interpreter mode (`-I -S`). This is an engineering isolation protocol for audited, trusted precommitted example scripts, **not an operating-system sandbox for arbitrary adversarial code**. The root policy audit and exact byte commitment are what establish that these example clients do not call external providers; the harness itself makes no universal network-egress claim.

On native Windows the harness and participants use the exact ZIP's included Python runtime; `ControlServer.cmd` starts resident supervisor and generated token. System Python is used only to build the ZIP in CI, not to execute the benchmark. Private host logs, session files, raw database and participant-level positions are not published. The only retained CI artifact is a sanitized aggregate `acceptance.json`, with atomically emitted arm milestones. A failed arm causes the strict four-arm gate to fail; earlier completed results remain recorded.

The operator independently replays the retained evidence, verifies score/ledger state and report/database hashes, confirms exact formal equity observation boundary (120 to 301; 182 observations), and requires at least one real accepted action and fill in all arms. Exogenous public projection hashes must match within each pair. The report gives actual activity, score dimensions, aggregate executable liquidation, worker wall, sampled resource peaks and database bytes. Paired deltas are descriptive on these two seeds; they are not estimates of general policy quality, investment performance or model ranking.

Run the dedicated `windows-independent-contestants.yml` workflow for native acceptance. Source-only POSIX diagnostic with installed package:
```sh
python -IB tools/test_independent_contestants.py --source . --output paired-source
```

Windows (exact already-built package):
```powershell
& ".\MarketWorld\runtime\python.exe" -IB -X utf8 tools/test_independent_contestants.py --app MarketWorld --output paired-windows
```
