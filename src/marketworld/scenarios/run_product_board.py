"""Operator-approved, read-only unranked engineering leaderboard; no engine or entrant."""

from __future__ import annotations

import argparse
import json
import socket
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from marketworld.evaluation.exam_registry_research import open_public_board, router
from marketworld.scenarios.product_research import BoundedH11


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("board_id")
    p.add_argument("publication", type=Path)
    p.add_argument("--sha256", required=True)
    a = p.parse_args()
    publication = a.publication.resolve()
    open_public_board(publication, a.sha256)
    app = FastAPI(title="MarketWorld unranked research boards", openapi_url=None)
    app.include_router(router({a.board_id: (publication, a.sha256)}))
    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen(16)
        print(
            json.dumps(
                {
                    "url": f"http://127.0.0.1:{listener.getsockname()[1]}",
                    "boards": "/v1/research/leaderboards",
                    "official_ranking": False,
                }
            ),
            flush=True,
        )
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=0,
            loop="asyncio",
            http=BoundedH11,
            ws="none",
            timeout_keep_alive=2,
            limit_concurrency=32,
            access_log=False,
            log_level="warning",
        )
        uvicorn.Server(config).run(sockets=[listener])
    finally:
        listener.close()


if __name__ == "__main__":
    main()
