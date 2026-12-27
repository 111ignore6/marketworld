"""Windows packaged economic-market acceptance with a real external process."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--profile", choices=("phase4", "standard"), default="standard")
    parser.add_argument("--world-model", choices=(
        "economic-world-v1", "economic-network-accounting-v2",
    ), default="economic-world-v1")
    parser.add_argument("--scenario", choices=(
        "normal", "speculation", "supply_crisis", "information_noise", "transition",
    ), default="information_noise")
    parser.add_argument("--background-group-traders", type=int, choices=range(1, 65), default=16)
    parser.add_argument("--history-mode", choices=("reference", "traded-v1", "continuous-v1"),
                        default="reference")
    parser.add_argument("--entrant", choices=(
        "probe", "equal-weight", "information-probe", "http-equal-weight",
    ),
                        default="probe")
    parser.add_argument("--liquidity-profile", choices=("legacy", "notional-v1"), default="legacy")
    args = parser.parse_args()
    network = args.world_model == "economic-network-accounting-v2"
    if network and args.entrant not in ("information-probe", "http-equal-weight"):
        parser.error("network acceptance requires independent statement probe")
    if os.name != "nt":
        raise SystemExit("This test requires the extracted Windows package on Windows")
    app = args.app.resolve(strict=True)
    output = args.output.resolve()
    runtime = app / "runtime/python.exe"
    script_name = {
        "probe": "economic_execution_probe.py",
        "equal-weight": "economic_baseline.py",
        "information-probe": "economic_information_probe.py",
        "http-equal-weight": "economic_http_entrant.py",
    }[args.entrant]
    script = app / "entrants" / script_name
    output.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ)
    system_root = os.environ["SystemRoot"]  # Windows environment lookup is case-insensitive.
    env["PATH"] = system_root + "\\System32;" + system_root
    env["PYTHONHOME"] = str(output / "missing-python-home")
    env["LOCALAPPDATA"] = str(output / "用户 数据")
    # Ensure the Windows entry point exists and correctly parses its argument.
    help_result = subprocess.run(
        f'cmd.exe /d /s /c ""{app / "economic.cmd"}" --help"',
        env=env, capture_output=True, text=True, encoding="utf-8", timeout=15,
    )
    if help_result.returncode or "--profile" not in help_result.stdout:
        raise RuntimeError("packaged economic.cmd help failed")
    world = output / "经济 世界"
    argv = [str(runtime), "-I", "-S", str(script)]
    if args.entrant == "equal-weight":
        argv += ["--strategy", "equal-weight", "--policy-seed", "123"]
    command = json.dumps(argv)
    information_flags = (
        ["--public-info-http", "--public-statements-http"]
        if args.entrant in ("information-probe", "http-equal-weight")
        else []
    )
    # Direct bundled module invocation gives JSON argv without CMD re-parsing.
    trial_args = [
        str(runtime), "-IB", "-X", "utf8", "-m", "marketworld.scenarios.economic_trial",
        "--output", str(world), "--profile", args.profile, "--scenario", args.scenario,
        "--seed", "42", "--background-group-traders", str(args.background_group_traders),
        "--maker-depth-multiplier",
        "1" if args.liquidity_profile == "notional-v1" else "4",
        "--maker-policy", "inventory-v1", "--range-codec", "zstd-9",
        "--liquidity-profile", args.liquidity_profile,
        "--history-mode", args.history_mode,
        "--max-wall-seconds", "600",
        "--max-rss-mib", "1024", "--max-workspace-mib", "1024",
        *information_flags,
    ]
    if network:
        trial_args += ["--world-model", args.world_model]
    if args.entrant == "http-equal-weight":
        session = output / "operator-session.private.json"
        trial_args += [
            "--http-entrant-session", str(session), "--timing-mode", "budgeted",
            "--decision-timeout", "10",
        ]
        runner = subprocess.Popen(trial_args, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8")
        entrant = None
        try:
            deadline = time.monotonic() + 15
            while True:
                try:
                    json.loads(session.read_text(encoding="utf-8"))
                    break
                except (FileNotFoundError, json.JSONDecodeError):
                    if runner.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("HTTP entrant session not created") from None
                    time.sleep(0.05)
            entrant = subprocess.Popen([
                str(runtime), "-I", "-S", str(script), "--session", str(session),
                "--strategy", "equal-weight", "--check-information", "--idle-timeout", "60",
            ], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            stdout, stderr = runner.communicate(timeout=660)
            result = subprocess.CompletedProcess(trial_args, runner.returncode, stdout, stderr)
            if result.returncode == 0 and entrant.wait(timeout=10) != 0:
                raise RuntimeError("external HTTP entrant did not finish normally")
        finally:
            for process in (runner, entrant):
                if process is not None and process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
    else:
        result = subprocess.run(
            [*trial_args, "--entrant-command", command],
            env=env, capture_output=True, text=True, encoding="utf-8", timeout=660,
        )
    if result.returncode:
        # Print only structured operator failure fields; never arbitrary
        # entrant stderr, commands, credentials, or seed material.
        failure_file = world / "failure.json"
        if failure_file.exists():
            failure = json.loads(failure_file.read_text(encoding="utf-8"))
            print(json.dumps({key: failure.get(key) for key in (
                "status", "error_type", "completed_windows", "wall_seconds", "budget_exceeded",
            )}))
        raise RuntimeError(f"packaged economic world execution failed: {result.returncode}")
    report = json.loads(result.stdout)
    companies, population = (20, 100) if args.profile == "standard" else (12, 50)
    assert report["companies"] == companies
    assert report["background_traders"] == population
    assert report["decision_windows"] == 180 and report["trade_days"] == 30
    # Fast-forward slower than the original 360s paced target cannot support
    # that target; passing this does not prove the paced protocol itself.
    assert report["wall_seconds"] < 360, report["wall_seconds"]
    assert report["status"] == "completed" and report["recovery_verified"] is True
    assert report["maker_policy"] == "inventory-v1" and report["range_codec"] == "zstd-9"
    assert report["history_mode"] == args.history_mode
    assert report["liquidity_profile"] == args.liquidity_profile
    if args.entrant in ("information-probe", "http-equal-weight"):
        assert report["public_information_http"]["published_windows"] == 300
        assert report["public_information_http"]["published_records"] > 1000
        assert report["public_information_http"]["published_financial_statements"] > 0
        assert len(report["public_information_http"]["financial_statement_release_sha256"]) == 64
    if args.entrant == "http-equal-weight":
        assert report["timing"]["transport"] == "http"
        assert report["timing"]["mode"] == "budgeted"
    assert report["entrant_actions"] > 0 and report["entrant_fills_on_actions"] > 0
    assert report["background_submitted"] > population
    storage = report["storage_profile"]
    assert storage["durable_submit_cancel_actions"] == (
        report["background_submitted"] + report["background_cancelled"] + report["entrant_actions"]
        + (report["traded_prehistory"]["actions"] if args.history_mode == "continuous-v1" else 0)
    )
    assert storage["retained_database_bytes"] == report["database_bytes"]
    assert report["terminal_compaction"]["fully_reclaimed"] is True
    assert storage["sqlite_freelist_pages"] == 0
    assert storage["sampled_peak_workspace_bytes"] <= 1024 * 1024 * 1024
    assert storage["sqlite_reusable_page_bytes"] + storage["sqlite_nonfree_page_bytes"] == (
        report["database_bytes"]
    )
    assert report["terminal_liquidation"]["policy_version"]
    assert report["instrument_windows"] == companies * 180
    database = world / "market.sqlite3"
    with closing(sqlite3.connect(database)) as sql:
        assert sql.execute("PRAGMA user_version").fetchone()[0] == 14
        assert sql.execute("SELECT COUNT(*) FROM participants").fetchone()[0] == population + 1
        assert sql.execute("SELECT COUNT(*) FROM timeline").fetchone()[0] == 0
    with database.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if args.history_mode in ("traded-v1", "continuous-v1"):
        history = report["traded_prehistory"]
        assert history["history_days"] == 120 and history["recovery_verified"] is True
        assert history["continuous_with_formal_exchange"] == (args.history_mode == "continuous-v1")
        bars = json.loads((world / "public-traded-history.json").read_text(encoding="utf-8"))
        assert len(bars) == 120 * companies and {bar["day"] for bar in bars} == set(range(-120, 0))
        assert history["trade_count"] == sum(bar["trade_count"] for bar in bars) > 0
        assert history["bars_without_trades"] == sum(not bar["trade_count"] for bar in bars)
        for bar in bars:
            if not bar["trade_count"]:
                assert bar["volume"] == 0
                assert all(bar[key] is None for key in (
                    "open_ticks", "high_ticks", "low_ticks", "close_ticks",
                ))
        if args.history_mode == "traded-v1":
            historical_db = world / "prehistory.sqlite3"
            assert history["database_bytes"] == historical_db.stat().st_size
            with closing(sqlite3.connect(historical_db)) as sql:
                assert sql.execute("PRAGMA user_version").fetchone()[0] == 14
                assert sql.execute("SELECT COUNT(*) FROM participants").fetchone()[0] == population
                assert sql.execute("SELECT COUNT(*) FROM timeline").fetchone()[0] == 0
        else:
            assert report["formal_tick_offset"] == 120
            assert report["independent_metrics"]["start_tick"] == 120
            assert report["independent_metrics"]["observation_count"] == 182
            assert not (world / "prehistory.sqlite3").exists()
    public = {key: report[key] for key in (
        "companies", "background_traders", "decision_windows", "background_submitted",
        "background_cancelled", "background_fills_on_actions", "entrant_actions",
        "entrant_accepted", "entrant_fills_on_actions", "wall_seconds", "database_bytes",
        "window_p95_ms", "window_p99_ms", "instrument_windows", "two_sided_instrument_windows",
        "resource_samples", "observed_resource_budget", "storage_profile", "terminal_compaction",
        "maker_policy", "range_codec", "history_mode", "traded_prehistory", "liquidity_profile",
        "public_information_http", "timing",
        "recovery_verified",
    )}
    if network:
        from hashlib import file_digest

        assert report["world_model"] == args.world_model
        assert report["public_information_http"]["financial_statement_version"] == (
            "marketworld-network-financial-statement-v2"
        )
        assert (report["public_information_http"]["published_financial_statements"]
                == 148 * companies)
        network_summary = report["network_accounting"]
        assert network_summary["independent_recovery_verified"] is True
        assert network_summary["initial_money_minor"] == network_summary["final_money_minor"]
        assert network_summary["intercompany_paid_minor"] > 0
        assert network_summary["final_paid_minor"] > 0 and network_summary["service_paid_minor"] > 0
        ledger = world / "private-network-ledger.jsonl"
        with ledger.open("rb") as stream:
            ledger_digest = file_digest(stream, "sha256").hexdigest()
        assert ledger_digest == network_summary["ledger_sha256"]
        # Independent packaged fresh process regenerates and compares all
        # retained private rows. Never echo raw child stdout or stderr.
        proof_script = (
            "import json,sys;from pathlib import Path;"
            "from marketworld.scenarios.economic_world import WorldConfig;"
            "from marketworld.scenarios.network_world import "
            "generate_network_world,verify_network_ledger;"
            "root=Path(sys.argv[1]);"
            "w=generate_network_world(WorldConfig(**json.loads((root/'world-config.json').read_text(encoding='utf-8'))));"
            "d,r=verify_network_ledger(w,root/'private-network-ledger.jsonl');"
            "print(json.dumps(dict(r.summary,ledger_sha256=d,independent_recovery_verified=True)))"
        )
        proof = subprocess.run(
            [str(runtime), "-IB", "-X", "utf8", "-c", proof_script, str(world)],
            env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        if proof.returncode or json.loads(proof.stdout) != network_summary:
            raise RuntimeError("independent packaged network ledger replay differs")
        with ledger.open("rb") as stream:
            assert file_digest(stream, "sha256").hexdigest() == ledger_digest
        with database.open("rb") as stream:
            assert file_digest(stream, "sha256").hexdigest() == digest
        public["world_model"] = args.world_model
        public["network_accounting"] = network_summary
        public["state_fingerprint"] = report["state_fingerprint"]
        public["formal_observation_count"] = report["independent_metrics"]["observation_count"]
        public["independent_packaged_network_replay"] = True
    public["database_sha256"] = digest
    public["entrant"] = args.entrant
    liquidation = report["terminal_liquidation"]
    equity = liquidation["terminal_marked_equity_minor"]
    public["terminal_marked_stock_exposure"] = (
        (equity - liquidation["settled_cash_minor"]) / equity if equity else None
    )
    public["terminal_executable_inventory_fraction"] = (
        liquidation["marked_inventory_executable_fraction"]
    )
    public["status"] = "passed"
    (output / "acceptance.json").write_text(json.dumps(public, indent=2), encoding="utf-8")
    print(json.dumps(public, indent=2))


if __name__ == "__main__":
    main()
