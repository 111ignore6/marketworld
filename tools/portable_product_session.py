"""Portable operator launcher; explicit args unchanged, no-arg creates a new local simulator."""
from __future__ import annotations

import os
import secrets
import sys
from datetime import UTC, datetime
from pathlib import Path


def default_output() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        raise ValueError("LOCALAPPDATA unavailable; provide an explicit new output directory")
    parent = Path(base) / "MarketWorld" / "Product"
    parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return parent / f"sim-{stamp}-{secrets.token_hex(4)}"


def main() -> None:
    if len(sys.argv) == 1:
        # The session itself exclusively creates this new output; never reuse state.
        sys.argv.extend((str(default_output()), "--mode", "simulator"))
    from marketworld.scenarios.run_product_research import main as product_main

    product_main()


if __name__ == "__main__":
    main()
