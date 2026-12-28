"""Trusted operator acceptance wrapper, separate installed host and external client."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from marketworld.scenarios.product_client import call
from marketworld.scenarios.product_research import canonical


def require(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--entrant", type=Path, required=True)
    p.add_argument("--entrant-sha", required=True)
    a = p.parse_args()
    root = a.output.resolve()
    root.mkdir()
    market = root / "market"
    trace = root / "external-client.jsonl"
    require(sha(a.entrant) == a.entrant_sha, "frozen external client bytes differ")
    command = shutil.which("marketworld-paced-session")
    require(command is not None, "installed paced CLI missing")
    host = None
    client = None
    with (root / "operator-host-stderr.private.log").open("xb") as stderr:
        try:
            host = subprocess.Popen(
                [command, str(market), "--profile", "v2-scripted"],
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                encoding="utf-8",
            )
            q = queue.Queue()
            safe = []

            def drain():
                first = True
                for line in host.stdout:
                    if first:
                        q.put(line)
                        first = False
                    else:
                        safe.append(line)
                if first:
                    q.put("")

            threading.Thread(target=drain, daemon=True).start()
            startup = json.loads(q.get(timeout=60))
            require(
                startup["version"] == "marketworld-http-paced-accelerated-product-research-v1"
                and startup["ranking_eligible"] is False,
                "wrong installed product endpoint",
            )
            url = startup["url"]
            token = startup["entrant_token"]
            code, contract = call(url, "/contract")
            require(
                code == 200
                and contract["version"] == startup["version"]
                and contract["plan_commitment"] == startup["plan_commitment"],
                "advertised installed plan",
            )
            # The entrant receives only the endpoint and its scoped credential;
            # this trusted fixture is deliberately not a same-UID security sandbox.
            env = {
                k: v
                for k, v in os.environ.items()
                if k.lower()
                in {
                    "path",
                    "systemroot",
                    "windir",
                    "temp",
                    "tmp",
                    "comspec",
                    "pathext",
                    "lang",
                    "lc_all",
                }
            }
            env.update(MW_PRODUCT_URL=url, MW_PRODUCT_ENTRANT_TOKEN=token)
            with TemporaryDirectory(prefix="mw-paced-external-") as work:
                script = Path(work) / a.entrant.name
                shutil.copyfile(a.entrant, script)
                with (
                    trace.open("xb") as out,
                    (root / "external-client-stderr.private.log").open("xb") as client_stderr,
                ):
                    client = subprocess.Popen(
                        [sys.executable, "-I", "-B", str(script)],
                        cwd=work,
                        env=env,
                        stdout=out,
                        stderr=client_stderr,
                        stdin=subprocess.DEVNULL,
                    )
                    require(client.wait(1260) == 0, "independent entrant process failed")
                require(host.wait(90) == 0, "installed operator host failed")
            for f in [trace, *market.glob("*.json"), *market.glob("*.jsonl")]:
                require(token.encode() not in f.read_bytes(), "credential persisted in evidence")
            status = json.loads((market / "public-result.json").read_bytes())
            require(
                status["terminal_ack"] is True and status["ranking_eligible"] is False,
                "actual installed terminal incomplete",
            )
            receipt = {
                "entrypoint": "marketworld-paced-session",
                "product_endpoint": startup["version"],
                "plan_commitment": startup["plan_commitment"],
                "external_entrant_sha256": a.entrant_sha,
                "external_trace_sha256": sha(trace),
                "host_public_result_sha256": sha(market / "public-result.json"),
                "host_private_evidence_sha256": sha(market / "full-evidence.json"),
                "ranking_eligible": False,
                "terminal_ack": True,
            }
            (root / "operator-external-receipt.json").write_bytes(canonical(receipt) + b"\n")
            print(
                json.dumps(
                    {
                        "terminal_ack": True,
                        "operator_receipt_sha256": sha(root / "operator-external-receipt.json"),
                        "ranking_eligible": False,
                    },
                    sort_keys=True,
                )
            )
        finally:
            for proc in (client, host):
                if proc is not None and proc.poll() is None:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    main()
