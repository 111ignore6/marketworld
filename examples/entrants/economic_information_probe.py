"""External probe of current, authenticated public information over real HTTP."""

import json
import runpy
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

decide = runpy.run_path(
    str(Path(__file__).with_name("economic_execution_probe.py")),
)["decide"]

for line in sys.stdin:
    request = json.loads(line)
    info = request["public_information_http"]
    endpoint = info["url"]
    url = urlsplit(endpoint)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port:
        raise RuntimeError("information probe accepts loopback only")
    headers = {"Authorization": "Bearer " + info["observation_token"]}
    query = urlencode({"through": info["through"], "kind": "news", "limit": 16})
    with urlopen(Request(endpoint + "?" + query, headers=headers), timeout=2) as response:
        result = json.load(response)
    current = {"day": request["world"]["day"], "window": request["world"]["window"]}
    if result["through"] != info["through"] or result["snapshot_release"] != current:
        raise RuntimeError("information visibility does not match decision")
    if any(
        (row["release_day"], row["release_window"]) > (current["day"], current["window"])
        for row in result["records"]
    ):
        raise RuntimeError("unreleased public information")
    if request["round"] == 1:
        try:
            request_future = Request(
                endpoint + "?" + urlencode({"through": info["through"] + 1}), headers=headers,
            )
            with urlopen(request_future, timeout=2):
                raise RuntimeError("future cursor was accepted")
        except HTTPError as exc:
            if exc.code != 400:
                raise
    print(json.dumps(decide(request)), flush=True)
