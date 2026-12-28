"""Ordinary installed wheel default fixture startup; never start formal decisions."""
from pathlib import Path
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
import urllib.error
import urllib.request

import marketworld

root = Path(sys.argv[1]).resolve()
root.mkdir()
assert platform.system() == "Windows" and platform.machine().lower() in ("amd64", "x86_64")
fixture = Path(marketworld.__file__).parent / "scenarios/fixtures/exam_stimulus_known_demo.json"
raw = hashlib.sha256(fixture.read_bytes()).hexdigest()
assert raw == "2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
with (root / "stderr").open("w", encoding="utf-8") as err:
    p = subprocess.Popen(
        [sys.executable, "-B", "-X", "utf8", "-m",
         "marketworld.scenarios.paced_http_full_runtime", str(root / "private-market"),
         "--profile", "v2-scripted"],
        env=os.environ.copy(), stdout=subprocess.PIPE, stderr=err, text=True, encoding="utf-8",
    )
    try:
        line = p.stdout.readline()
        if not line:
            err.flush()
            last = (root / "stderr").read_text(encoding="utf-8", errors="replace").splitlines()[-1:]
            raise RuntimeError("host startup before credentials: " + (last[0][:350] if last else "no stderr"))
        start = json.loads(line)
        base = start["url"]
        with urllib.request.urlopen(base + "/contract", timeout=5) as result:
            contract = json.loads(result.read())
        assert contract["version"] == "marketworld-http-paced-accelerated-product-research-v1"
        assert "market_depth" not in contract
        deadline = time.monotonic() + 360
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(base + "/history", timeout=5) as response:
                    history = json.loads(response.read())
                    break
            except urllib.error.HTTPError as exc:
                assert exc.code == 409
            time.sleep(.1)
        else:
            raise RuntimeError("actual history not prepared in startup budget")
        assert len(history["reference_history"]) == 120
        assert len(history["traded_history"]) == 2400
        result = {"platform": platform.platform(), "bundled_fixture_sha256": raw,
                  "explicit_fixture_override": False, "contract_status": 200,
                  "history_status": 200, "history_sessions": 120, "traded_bars": 2400,
                  "history_sha256": history["history_sha256"],
                  "intentional_stop_before_ready": True}
        (root / "safe-result.json").write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
        print(json.dumps(result), flush=True)
    finally:
        p.terminate()
        p.wait(timeout=10)
