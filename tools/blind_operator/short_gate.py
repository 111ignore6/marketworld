"""Actual short CLI smoke: no full market, no private seed reveal."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import marketworld
from marketworld.scenarios.paced_http_full_plan import Plan
from marketworld.scenarios.paced_http_full_runtime import KNOWN_PLANS
from marketworld.scenarios.product_research import canonical

P = Path(__file__).resolve().parent
TEST = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else P / "cli-short"
TEST.mkdir(mode=0o700)
os.umask(0o077)
root = TEST / "operator"
prefix = [sys.executable, "-B", "-X", "utf8", "-m", "marketworld.scenarios.blind_operator"]
base_prefix = list(prefix)
if os.name == "nt":
    prefix += ["--windows-acl-prepared"]
env = os.environ.copy()
if (P / "test-package").exists():
    env["PYTHONPATH"] = str(P / "test-package")
else:
    env.pop("PYTHONPATH", None)


def cli(*args):
    return subprocess.run(
        prefix + list(map(str, args)), env=env, capture_output=True, text=True, timeout=90
    )


acl_ack_rejected = None
if os.name == "nt":
    test = subprocess.run(
        base_prefix + ["prepare", str(TEST / "missing-acl-ack")],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    acl_ack_rejected = test.returncode == 2 and not (TEST / "missing-acl-ack").exists()
    assert acl_ack_rejected
prep = cli("prepare", root)
assert prep.returncode == 0 and not prep.stderr
public = json.loads(prep.stdout)
assert (
    set(public) == {"version", "commitment_sha256", "ranking_eligible"}
    and public["ranking_eligible"] is False
)
commit = public["commitment_sha256"]
manifest = json.loads((root / "private-commitment/manifest.json").read_text())
seed = str(manifest["world_config"]["seed"])
salt = manifest["salt_hex"]
assert seed not in prep.stdout and salt not in prep.stdout
if os.name == "posix":
    assert (root.stat().st_mode & 0o777) == 0o700 and (
        (root / "private-commitment/manifest.json").stat().st_mode & 0o777
    ) == 0o600
wrong = "0" * 64 if commit != "0" * 64 else "1" * 64
bad = cli("start", root, "--expected-commitment", wrong)
assert bad.returncode == 2 and not (root / "private-market").exists()
altered = TEST / "altered"
shutil.copytree(root, altered)
m = json.loads((altered / "private-commitment/manifest.json").read_text())
m["world_config"]["seed"] ^= 1
(altered / "private-commitment/manifest.json").write_bytes(canonical(m) + b"\n")
tamper = cli("start", altered, "--expected-commitment", commit)
assert tamper.returncode == 2 and not (altered / "private-market").exists()
tamper_reveal = cli(
    "check-reveal", altered / "private-commitment/manifest.json", "--expected-commitment", commit
)
assert tamper_reveal.returncode == 2
incomplete = TEST / "early-reveal.json"
assert (
    cli("reveal", root, "--expected-commitment", commit, "--output", incomplete).returncode == 2
    and not incomplete.exists()
)
fixture = Path(marketworld.__file__).parent / "scenarios/fixtures/exam_stimulus_known_demo.json"
assert all(Plan(profile, fixture).commitment == dig for profile, dig in KNOWN_PLANS.items())
observations = []
with (TEST / "host.stderr").open("x") as err:
    p = subprocess.Popen(
        prefix + ["start", str(root), "--expected-commitment", commit],
        env=env,
        stdout=subprocess.PIPE,
        stderr=err,
        text=True,
    )
    try:
        line = p.stdout.readline()
        assert line, "startup failed before scoped credentials"
        first = json.loads(line)
        assert first["plan_commitment"] == commit and not first["ranking_eligible"]
        assert seed not in line and salt not in line
        url = first["url"]
        token = first["entrant_token"]

        def req(path, auth=False, method="GET", body=None):
            headers = {"X-MarketWorld-Terminal-Ack": "v1"}
            if auth:
                headers["Authorization"] = "Bearer " + token
            raw = (
                json.dumps(body).encode() if body is not None else b"" if method == "POST" else None
            )
            if body is not None:
                headers["Content-Type"] = "application/json"
            try:
                with urllib.request.urlopen(
                    urllib.request.Request(url + path, method=method, data=raw, headers=headers),
                    timeout=8,
                ) as r:
                    t = r.read()
                    c = r.status
            except urllib.error.HTTPError as e:
                t = e.read()
                c = e.code
            assert seed.encode() not in t and salt.encode() not in t
            v = json.loads(t) if t else None

            def walk(x):
                if isinstance(x, dict):
                    assert not {
                        "seed",
                        "salt_hex",
                        "world_config",
                        "physical_command",
                        "fact_grant",
                        "provenance",
                        "private_physical_fact",
                    }.intersection(x)
                    for y in x.values():
                        walk(y)
                elif isinstance(x, list):
                    for z in x:
                        walk(z)

            walk(v)
            observations.append((path, c))
            return c, v

        assert req("/contract")[1]["plan_commitment"] == commit
        assert req("/market-feed?after=720")[0] == 409
        assert req("/operator/state", True)[0] == 401
        assert req("/private-accelerated-plan.json", True)[0] == 404
        assert req("/window")[0] == 401
        assert req("/terminal", True)[0] == 409
        end = time.monotonic() + 360
        while time.monotonic() < end:
            c, h = req("/history")
            if c == 200:
                break
            assert c == 409
            time.sleep(0.1)
        else:
            raise RuntimeError("history incomplete")
        assert len(h["reference_history"]) == 120 and len(h["traded_history"]) == 2400
        assert req("/ready", True, "POST")[0] == 200
        first_fill = None
        for i in (1, 2):
            until = time.monotonic() + 30
            while time.monotonic() < until:
                c, w = req("/window", True)
                if c == 200:
                    break
                assert c == 204
                time.sleep(0.015)
            else:
                raise RuntimeError("no decision window")
            assert w["round"] == i and w["plan_commitment"] == commit
            if i == 2:
                first_fill = w["previous_receipts"][0]["trades"][0]
                assert first_fill["quantity"] == 1
                assert req("/terminal", True)[0] == 409
                assert req("/terminal-ack?completed_rounds=180", True, "POST")[0] == 409
                break
            q = next(
                q
                for q in sorted(w["observation"]["instruments"], key=lambda x: x["instrument_id"])
                if q["best_ask"] and not q["trading_halted"]
            )
            body = {
                "protocol": w["protocol"],
                "round": i,
                "observed_revision": w["observation"]["market_revision"],
                "actions": [
                    {
                        "kind": "submit",
                        "order_id": "blind-cli-short-buy",
                        "instrument_id": q["instrument_id"],
                        "side": "buy",
                        "price_ticks": q["best_ask"][0],
                        "quantity": 1,
                    }
                ],
            }
            assert req("/decision", True, "POST", body)[0] == 202
        # Intentional short stop before a terminal or readiness to reveal.
    finally:
        p.terminate()
        p.wait(timeout=15)
assert (
    cli("reveal", root, "--expected-commitment", commit, "--output", incomplete).returncode == 2
    and not incomplete.exists()
)
assert cli("start", root, "--expected-commitment", commit).returncode == 2
result = {
    "source_only": True,
    "ranking_eligible": False,
    "actual_full_run": False,
    "old_known_commitments_unchanged": True,
    "prepare_safe_stdout": True,
    "wrong_commitment_rejected_before_market": True,
    "mutated_manifest_rejected_before_market": True,
    "tampered_commitment_check_rejected": True,
    "operator_private_permissions": (
        "POSIX0700/0600"
        if os.name == "posix"
        else "Windows operator ACL acknowledgement required, actual ACL not certified"
    ),
    "windows_missing_acl_ack_rejected": acl_ack_rejected,
    "history_reference": 120,
    "history_actual_bars": 2400,
    "actual_completed_decisions": 1,
    "next_round_pending": 2,
    "actual_first_fill": first_fill,
    "early_reveal_rejected_before_and_after_partial": True,
    "one_use_failed_or_partial_market_relaunch_rejected": True,
    "observed_http_no_seed_salt_private_fields": True,
    "scoped_checks": sorted(set(observations)),
    "no_terminal_ack": True,
    "platform": sys.platform,
    "no_formal_score": True,
}
(TEST / "safe-result.json").write_bytes(canonical(result) + b"\n")
print(json.dumps(result, sort_keys=True))
