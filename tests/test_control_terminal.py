"""Same-origin operator UI must never publish credentials or private files."""
from pathlib import Path

from fastapi.testclient import TestClient

from marketworld.control.api import control_app
from marketworld.control.registry import RunRegistry

TOKEN = "private-operator-terminal-test-0123456789"


def test_terminal_only_serves_fixed_public_assets(tmp_path: Path) -> None:
    with RunRegistry(tmp_path / "registry") as registry:
        app = control_app(registry, token=TOKEN)
        with TestClient(app) as client:
            page = client.get("/terminal")
            assert page.status_code == 200
            assert page.headers["content-type"].startswith("text/html")
            assert page.headers["cache-control"] == "no-store"
            assert page.headers["referrer-policy"] == "no-referrer"
            assert page.headers["x-content-type-options"] == "nosniff"
            csp = page.headers["content-security-policy"]
            for policy in (
                "script-src 'self'", "style-src 'self'", "connect-src 'self'",
                "frame-ancestors 'none'", "base-uri 'none'",
            ):
                assert policy in csp
            assert "'unsafe-inline'" not in csp and TOKEN not in page.text
            assert client.get("/terminal/").content == page.content
            for name, mime in (("terminal.js", "text/javascript"), ("terminal.css", "text/css")):
                asset = client.get(f"/terminal/{name}")
                assert asset.status_code == 200
                assert asset.headers["content-type"].startswith(mime)
                assert asset.headers["cache-control"] == "no-store"
                assert TOKEN not in asset.text
            assert client.get("/terminal/private-network-ledger.jsonl").status_code == 404
            assert client.get("/terminal/%2E%2E%2Fregistry.db").status_code == 404
            assert client.get("/control/health").status_code == 401
            assert client.get("/control/runs").status_code == 401
        assert not any(path.startswith("/terminal") for path in app.openapi()["paths"])


def test_optional_browser_launch_waits_for_actual_server_start(monkeypatch) -> None:
    import webbrowser
    from threading import Event

    import uvicorn

    from marketworld.control.cli import _serve_control_app

    opened = Event()
    urls = []

    class Server:
        started = False
        should_exit = False

        def __init__(self, _config):
            pass

        def run(self):
            assert urls == []
            self.started = True
            assert opened.wait(2)

    def open_browser(url):
        urls.append(url)
        opened.set()
        return True

    monkeypatch.setattr(uvicorn, "Server", Server)
    monkeypatch.setattr(webbrowser, "open", open_browser)
    _serve_control_app(object(), 43210, open_terminal=True)
    assert urls == ["http://127.0.0.1:43210/terminal"]
