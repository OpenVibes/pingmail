from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from smartmail.app import create_app
from smartmail.cli import main as cli_main
from smartmail.config import Settings
from smartmail.db import Forbidden
from smartmail.demo import seed as seed_demo
from smartmail.mcp_tools import Caller, Tools

from .conftest import EMAIL, H, PASSWORD, Clock


def test_ai_lane_triage_existing_labels_and_unreachable(tmp_path: Path, clock: Clock) -> None:
    mode = {"ok": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if not mode["ok"]:
            raise httpx.ConnectError("Ollama down")
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})
        if request.url.path == "/api/chat":
            return httpx.Response(200, json={
                "message": {
                    "content": json.dumps({
                        "summary": "Build pipeline completed after retrying two flaky tests.",
                        "labels": ["builds", "brandnewlabel"],
                        "priority": "high",
                    })
                }
            })
        return httpx.Response(404)

    ai_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(Settings(data=tmp_path / "d", ai=True, run_background=False), ai_client=ai_client, clock=clock)

    with TestClient(app) as c:
        c.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD, "name": "Owner"})
        # Probe sets health ai -> ready
        asyncio.run(app.state.ai.probe())
        assert c.get("/api/v1/health").json()["ai"] == "ready"

        # Seed one existing label "builds" so we verify no label sprawl
        c.post("/api/v1/mails", json={"subject": "Seed label", "priority": "low", "labels": ["builds"]}, headers=H)

        # Mail 1: priority="auto" -> AI updates priority and adds ONLY existing label "builds"
        m_auto = c.post("/api/v1/mails", json={
            "subject": "Pipeline report",
            "body": "x" * 300,
            "priority": "auto",
        }, headers=H).json()["mail"]
        assert m_auto["priority"] == "normal" and m_auto["priority_source"] == "ai"

        res1 = asyncio.run(app.state.ai.process_mail(m_auto["id"]))
        assert res1 is not None
        got1 = c.get(f"/api/v1/mails/{m_auto['id']}").json()["mail"]
        assert got1["priority"] == "high"
        assert got1["labels"] == ["builds"]
        assert "brandnewlabel" not in got1["labels"]
        assert got1["ai"]["summary"].startswith("Build pipeline")

        # Mail 2: sender-chosen priority="low" + long body -> AI stores summary but NEVER changes priority
        m_fixed = c.post("/api/v1/mails", json={
            "subject": "Long FYI",
            "body": "y" * 320,
            "priority": "low",
        }, headers=H).json()["mail"]
        asyncio.run(app.state.ai.process_mail(m_fixed["id"]))
        got2 = c.get(f"/api/v1/mails/{m_fixed['id']}").json()["mail"]
        assert got2["priority"] == "low"
        assert got2["priority_source"] == "sender"
        assert got2["ai"] is not None

        # Ollama unreachable -> health becomes unreachable and new mail stays untouched
        mode["ok"] = False
        m_down = c.post("/api/v1/mails", json={"subject": "While down", "body": "z" * 320, "priority": "auto"}, headers=H).json()["mail"]
        assert asyncio.run(app.state.ai.process_mail(m_down["id"])) is None
        assert c.get("/api/v1/health").json()["ai"] == "unreachable"
        got3 = c.get(f"/api/v1/mails/{m_down['id']}").json()["mail"]
        assert got3["ai"] is None
        assert got3["priority"] == "normal"


def test_daily_digest_with_and_without_ollama(tmp_path: Path) -> None:
    # 2026-06-15 09:00 UTC (after default 08:30 digest time)
    t_now = datetime(2026, 6, 15, 9, 0, tzinfo=timezone.utc).timestamp()
    t_yday = datetime(2026, 6, 14, 15, 0, tzinfo=timezone.utc).timestamp()
    clock = Clock(t_now)

    mode = {"ok": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if not mode["ok"]:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"message": {"content": "**AI Digest:** Backup succeeded and 1 release arrived."}})

    ai_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(Settings(data=tmp_path / "d1", ai=True, run_background=False), ai_client=ai_client, clock=clock)
    with TestClient(app) as c:
        u = c.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD, "name": "Owner"}).json()["user"]
        uid = u["id"]
        # Create yesterday's unread low + normal + urgent (urgent excluded from digest)
        from smartmail.deps import Actor
        app.state.store.create_mail(uid, {"subject": "Backup ok", "body": "12 GB", "priority": "low"}, Actor("Cron", "api"), at=t_yday)
        app.state.store.create_mail(uid, {"subject": "New release", "body": "v2.0", "priority": "normal"}, Actor("GH", "watcher"), at=t_yday)
        app.state.store.create_mail(uid, {"subject": "Fire", "body": "now", "priority": "urgent"}, Actor("Mon", "watcher"), at=t_yday)

        dig = asyncio.run(app.state.ai.generate_digest_for_user(uid))
        assert dig is not None
        assert dig["from"] == {"kind": "system", "name": "Ping Mail"}
        assert dig["priority"] == "low"
        assert dig["labels"] == ["digest"]
        assert "AI Digest" in dig["body"]

        # Second call same day does nothing (already sent today)
        assert asyncio.run(app.state.ai.generate_digest_for_user(uid)) is None

        # Forced digest with Ollama down falls back to plain list
        mode["ok"] = False
        dig_fb = asyncio.run(app.state.ai.generate_digest_for_user(uid, force=True))
        assert dig_fb is not None
        assert "Backup ok" in dig_fb["body"]
        assert "New release" in dig_fb["body"]
        assert "Fire" not in dig_fb["body"]


def test_mcp_tools_scopes_and_activity(tmp_path: Path, clock: Clock) -> None:
    app = create_app(Settings(data=tmp_path / "d", ai=False, run_background=False), clock=clock)
    with TestClient(app) as c:
        c.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD, "name": "Owner"})
        u = app.state.auth.find_user(EMAIL)
        assert u is not None
        _, t_send = app.state.auth.issue(u["id"], "key", "claude-send", "send")
        _, t_read = app.state.auth.issue(u["id"], "key", "reader-key", "read")
        _, t_full = app.state.auth.issue(u["id"], "key", "full-key", "full")

        c_send = Caller(u, t_send, "http://100.64.0.1:8770")
        c_read = Caller(u, t_read, "http://100.64.0.1:8770")
        c_full = Caller(u, t_full, "http://100.64.0.1:8770")
        tools = Tools(app)

        # whoami works for all
        assert tools.whoami(c_send)["scope"] == "send"
        assert tools.whoami(c_send)["key_name"] == "claude-send"

        # send key: send_mail, ask, get_replies on own mail
        sent = tools.send_mail(c_send, subject="From MCP", body="Hello", labels=["mcp"])
        assert sent["deduped"] is False
        asked = asyncio.run(tools.ask(c_send, question="Deploy now?", choices=["Yes", "No"]))
        assert asked["reply"] is None

        # User replies -> send key reads reply via get_replies
        c.post(f"/api/v1/mails/{asked['id']}/reply", json={"choice": "Yes"}, headers=H)
        reps = asyncio.run(tools.get_replies(c_send, asked["id"]))
        assert len(reps["replies"]) == 1
        assert reps["replies"][0]["choice"] == "Yes"

        # send key blocked from inbox reading and full-only mutations
        with pytest.raises(Forbidden):
            tools.list_mail(c_send)
        with pytest.raises(Forbidden):
            tools.read_mail(c_send, sent["id"])
        with pytest.raises(Forbidden):
            tools.mark_mail(c_send, sent["id"], read=True)
        with pytest.raises(Forbidden):
            tools.add_watcher(c_send, "W", "http", {"url": "https://example.com"})

        # read key can list/read, cannot write
        assert len(tools.list_mail(c_read)["mails"]) == 2
        assert tools.read_mail(c_read, sent["id"])["mail"]["subject"] == "From MCP"
        with pytest.raises(Forbidden):
            tools.send_mail(c_read, subject="Nope")
        with pytest.raises(Forbidden):
            tools.mark_mail(c_read, sent["id"], read=True)

        # full key can mark, add/list/remove watchers, and send key can ping that watcher
        marked = tools.mark_mail(c_full, sent["id"], read=True, starred=True)
        assert marked["mail"]["starred"] is True
        w = tools.add_watcher(c_full, "HB", "heartbeat", {"every_s": 60})["watcher"]
        assert len(tools.list_watchers(c_read)["watchers"]) == 1
        assert tools.ping_watcher(c_send, w["id"], note="ok") == {"ok": True}
        assert tools.remove_watcher(c_full, w["id"]) == {"ok": True}

        # Activity records via="mcp" and key name as who
        act = c.get("/api/v1/activity").json()["activity"]
        assert any(a["via"] == "mcp" and a["who"] == "claude-send" for a in act)
        assert any(a["via"] == "mcp" and a["who"] == "full-key" for a in act)

        # /mcp rejects unauthenticated request with 401
        assert c.post("/mcp", json={}).status_code == 401

        # /mcp tools/list exposes only the caller's scoped tools
        raw_send, _ = app.state.auth.issue(u["id"], "key", "mcp-send", "send")
        raw_full, _ = app.state.auth.issue(u["id"], "key", "mcp-full", "full")

        def list_mcp_tools(tok: str) -> set[str]:
            r = c.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                headers={"Authorization": f"Bearer {tok}", "Accept": "application/json, text/event-stream"},
            )
            assert r.status_code == 200, r.text
            ctype = r.headers.get("content-type", "")
            if "text/event-stream" in ctype:
                payload = next(
                    json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")
                )
            else:
                payload = r.json()
            return {t["name"] for t in payload["result"]["tools"]}

        assert list_mcp_tools(raw_send) == {"send_mail", "ask", "get_replies", "ping_watcher", "whoami",
                                            "open_mailbox", "check_mailbox"}
        assert list_mcp_tools(raw_full) == {
            "send_mail", "ask", "get_replies", "ping_watcher", "whoami", "open_mailbox", "check_mailbox",
            "list_mail", "read_mail", "list_watchers",
            "mark_mail", "add_watcher", "remove_watcher", "changes",
        }


def test_demo_seed_and_cli_admin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    app = create_app(Settings(data=tmp_path / "demo", ai=False, demo=True, run_background=False))
    key = seed_demo(app)
    assert key.startswith("smk_")
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/login", json={"email": "demo@example.com", "password": "demo-password-1"})
        assert r.status_code == 200
        counts = c.get("/api/v1/mails").json()["counts"]
        assert counts["inbox"] >= 20
        assert counts["needs"] >= 3
        assert counts["snoozed"] == 1
        assert len(c.get("/api/v1/mails?view=archive").json()["mails"]) >= 3
        assert len(c.get("/api/v1/mails?view=trash").json()["mails"]) == 1
        assert len(c.get("/api/v1/mails?view=sent").json()["mails"]) == 6   # 2 replies + 4 mails to mailboxes
        assert len(c.get("/api/v1/watchers").json()["watchers"]) == 4
        boxes = {b["name"]: b for b in c.get("/api/v1/mailboxes").json()["mailboxes"]}
        assert {n: b["display"] for n, b in boxes.items()} == {"garden": "Garden Helper", "recipes": "Recipe Box"}
        assert boxes["garden"]["unread"] == 1 and boxes["recipes"]["unread"] == 0   # what the agent hasn't fetched
        assert counts["mailboxes"] == {"garden": 0, "recipes": 1}                    # agent answers you haven't read
        threads = c.get("/api/v1/mails?view=mailbox&mailbox=garden").json()["mails"]
        assert [t["thread_count"] for t in threads] == [1, 3]

    # CLI create-key & reset-password against that DB
    monkeypatch.setenv("SMARTMAIL_DATA", str(tmp_path / "demo"))
    assert cli_main(["create-key", "--email", "demo@example.com", "--name", "cli-test", "--scope", "full"]) == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith("smk_")

    assert cli_main(["reset-password", "--email", "demo@example.com"]) == 0
    out2 = capsys.readouterr().out
    assert "New password for demo@example.com:" in out2
