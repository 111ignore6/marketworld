"""Manual loopback director client. Credentials are read from environment, not arguments."""

import argparse
import json
import os
from urllib.parse import urlsplit

from pilot import request


def main():
    p = argparse.ArgumentParser()
    p.add_argument("url")
    p.add_argument(
        "action", choices=("state", "public", "entrant", "event", "participant-state", "action")
    )
    p.add_argument("--event-json")
    p.add_argument("--action-json")
    a = p.parse_args()
    u = urlsplit(a.url)
    if (u.scheme, u.hostname, u.path, u.query, u.fragment, u.username, u.password) != (
        "http",
        "127.0.0.1",
        "",
        "",
        "",
        None,
        None,
    ) or not u.port:
        p.error("loopback HTTP only")
    token = os.environ.get(
        "MW_DIRECTOR_ENTRANT_TOKEN"
        if a.action in ("entrant", "participant-state", "action")
        else "MW_DIRECTOR_OPERATOR_TOKEN",
        "",
    )
    path = {
        "state": "/operator/state",
        "public": "/public",
        "entrant": "/entrant",
        "event": "/operator/events",
        "participant-state": "/participant/state",
        "action": "/participant/actions",
    }[a.action]
    status, response = request(
        a.url,
        path,
        token=token,
        body=json.loads(a.event_json or a.action_json) if (a.event_json or a.action_json) else None,
    )
    print(json.dumps({"status": status, "response": response}))
    if status not in (200, 201):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
