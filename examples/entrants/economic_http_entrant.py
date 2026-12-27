"""Independent standard-library HTTP entrant for the local economic protocol."""

from __future__ import annotations

import argparse
import json
import runpy
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--strategy", default="equal-weight")
    parser.add_argument("--policy-seed", type=int, default=123)
    parser.add_argument("--check-information", action="store_true")
    parser.add_argument("--idle-timeout", type=float, default=120.0)
    args = parser.parse_args()
    baseline_class = runpy.run_path(
        str(Path(__file__).with_name("economic_baseline.py")),
    )["Baseline"]
    baseline = baseline_class(args.strategy, args.policy_seed)
    verify_information = runpy.run_path(
        str(Path(__file__).with_name("economic_information_probe.py")),
    )["verify_information"]
    session = json.loads(args.session.read_text(encoding="utf-8"))
    base_url = session["url"]
    base = urlsplit(base_url)
    if base.scheme != "http" or base.hostname != "127.0.0.1" or not base.port:
        raise ValueError("sample entrant accepts only the local loopback protocol")
    headers = {
        "Authorization": "Bearer " + session["entrant_token"],
        "Content-Type": "application/json",
    }
    with urlopen(Request(base_url + "/ready", headers=headers, method="POST"), timeout=5):
        pass
    completed = 0
    last_progress = time.monotonic()
    while time.monotonic() - last_progress < args.idle_timeout:
        try:
            with urlopen(Request(base_url + "/window", headers=headers), timeout=5) as response:
                if response.status == 204:
                    time.sleep(0.025)
                    continue
                request = json.load(response)
        except HTTPError as exc:
            if exc.code == 410 and completed:
                return
            raise
        except URLError:
            if completed:
                return
            raise
        if request["round"] != completed + 1:
            raise RuntimeError("nonsequential HTTP decision request")
        if args.check_information:
            verify_information(request)
        decision = baseline.decide(request)
        payload = json.dumps(decision, allow_nan=False).encode()
        with urlopen(Request(
            base_url + "/decision", headers=headers, method="POST", data=payload,
        ), timeout=5) as response:
            if response.status != 202:
                raise RuntimeError("entrant decision was not accepted by transport")
        completed += 1
        last_progress = time.monotonic()
    raise TimeoutError("no further HTTP decision window")


if __name__ == "__main__":
    main()
