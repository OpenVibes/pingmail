"""The product is called Ping Mail; internal names (package, health `app`, MCP key) stay `smartmail`."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from smartmail import __version__
from smartmail.mcp_tools import INSTRUCTIONS, create_mcp

WEB = Path(__file__).parent.parent / "smartmail" / "web"


def test_pages_and_api_say_ping_mail(client: TestClient) -> None:
    landing = client.get("/").text
    assert "<title>Ping Mail" in landing and "Open Ping Mail" in landing
    assert "<title>Ping Mail</title>" in client.get("/app/").text
    assert client.get("/api/openapi.json").json()["info"]["title"] == "Ping Mail"


def test_health_keeps_internal_app_name(client: TestClient) -> None:
    h = client.get("/api/v1/health").json()
    assert h["app"] == "smartmail"
    assert h["version"] == __version__ == "0.2.0"


def test_mcp_server_name_and_instructions(app) -> None:
    servers, _ = create_mcp(app)
    assert {s.name for s in servers.values()} == {"Ping Mail"}
    assert INSTRUCTIONS.startswith("Ping Mail is")


def test_web_files_have_no_old_name() -> None:
    for f in WEB.rglob("*"):
        if f.is_file() and f.suffix in {".html", ".js", ".svg", ".css"}:
            assert "Smart Mail" not in f.read_text(), f
