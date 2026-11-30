"""Initial health and protocol discovery API."""

from fastapi import FastAPI

from marketworld import __version__

app = FastAPI(title="MarketWorld", version=__version__)


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/api/v1/protocol", tags=["participant"])
def protocol() -> dict[str, object]:
    return {
        "protocol_version": "1.0",
        "operations": ["observation", "submit_action", "receipt"],
        "status": "contract_scaffold",
    }
