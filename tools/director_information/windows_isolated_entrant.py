"""Synthetic standard-user fixture, only used on disposable hosted CI."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen


def call(url, token, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    with urlopen(
        Request(
            url + path,
            data=data,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
            },
        ),
        timeout=3,
    ) as response:
        return response.status, json.load(response)


def denied(path, write):
    try:
        with path.open("ab" if write else "rb") as file:
            # Never modify the actual executable. Opening for append is sufficient
            # to prove write access; only the synthetic sentinel gets a write.
            if write and path.name == "synthetic-operator.txt":
                file.write(b"unexpected-write")
            elif not write:
                file.read(1)
        return False
    except PermissionError:
        return True


def main():
    own, protected = map(Path, sys.argv[1:])
    report = {}
    row = next(
        csv.reader(
            subprocess.check_output(["whoami", "/user", "/fo", "csv", "/nh"], text=True)
            .strip()
            .splitlines()
        )
    )
    report["child_sid"] = row[1]
    for name in ("synthetic-operator.txt", "participant_pilot.py"):
        report[name] = {
            "read_denied": denied(protected / name, False),
            "write_denied": denied(protected / name, True),
        }
    assert all(
        all(report[name].values()) for name in ("synthetic-operator.txt", "participant_pilot.py")
    )
    login = json.loads((own / "entrant.json").read_bytes())
    url, token = login["url"], login["entrant_token"]
    cutoff = time.monotonic() + 60
    while time.monotonic() < cutoff:
        status, state = call(url, token, "/participant/state")
        if status == 200 and state["accepting"] and state["remaining_ms"] > 2000:
            break
        time.sleep(0.2)
    else:
        raise RuntimeError("no current decision window")
    q = next(q for q in state["observation"]["instruments"] if q["best_ask"])
    status, order = call(
        url,
        token,
        "/participant/actions",
        {
            "action_id": "isolated-buy",
            "kind": "submit",
            "expected_tick": state["tick"],
            "expected_revision": state["revision"],
            "order_id": "isolated-order",
            "symbol": q["instrument_id"],
            "side": "buy",
            "quantity": 1,
            "limit_ticks": q["best_ask"][0],
        },
    )
    assert status == 200 and order["receipt"]["accepted"]
    assert order["receipt"]["trades"]
    report["authorized_http_trade"] = True
    report["actual_filled_quantity"] = sum(t["quantity"] for t in order["receipt"]["trades"])
    (own / "child-result.json").write_text(json.dumps(report), encoding="utf-8")


if __name__ == "__main__":
    main()
