from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from smartmail import notify as nt

from .conftest import H, make_key


def test_reply_choices_and_long_poll(owner: TestClient) -> None:
    send_tok, _ = make_key(owner, "agent", "send")
    sh = {"Authorization": f"Bearer {send_tok}"}

    m = owner.post("/api/v1/mails", json={
        "subject": "Delete old builds?",
        "needs_reply": True,
        "choices": ["Delete them", "Keep them"],
    }, headers=sh).json()["mail"]

    # Invalid choice rejected
    bad = owner.post(f"/api/v1/mails/{m['id']}/reply", json={"choice": "Something else"}, headers=H)
    assert bad.status_code == 400

    # Long poll using httpx.AsyncClient + ASGITransport so both requests share the same event loop
    async def run_long_poll() -> tuple[float, list[dict]]:
        app = owner.app
        # Bind waiters to this loop (ASGITransport runs in this loop)
        app.state.waiters.bind(asyncio.get_running_loop())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            async def post_reply_soon() -> None:
                await asyncio.sleep(0.15)
                owner.post(f"/api/v1/mails/{m['id']}/reply", json={"choice": "Delete them"}, headers=H)

            t0 = time.monotonic()
            task = asyncio.create_task(post_reply_soon())
            resp = await ac.get(f"/api/v1/mails/{m['id']}/replies?wait=5", headers=sh)
            await task
            dt = time.monotonic() - t0
            assert resp.status_code == 200
            return dt, resp.json()["replies"]

    elapsed, replies = asyncio.run(run_long_poll())
    assert elapsed < 2.0, f"Long poll took too long ({elapsed:.2f}s)"
    assert len(replies) == 1
    assert replies[0]["choice"] == "Delete them"

    # Parent mail is now marked replied & read, and reply shows in `sent` view
    parent = owner.get(f"/api/v1/mails/{m['id']}").json()
    assert parent["mail"]["replied"] is True
    assert parent["mail"]["read_at"] is not None
    assert len(parent["thread"]) == 2
    sent = owner.get("/api/v1/mails?view=sent").json()["mails"]
    assert any(x["id"] == replies[0]["id"] for x in sent)


def test_notify_decision_quiet_hours_across_midnight() -> None:
    tz = "America/New_York"
    settings = {"quiet_hours": {"on": True, "from": "23:00", "to": "07:30"}, "default_notify": "high"}
    sender_default = {"muted": False, "notify": "high"}
    sender_normal = {"muted": False, "notify": "normal"}
    sender_muted = {"muted": True, "notify": "urgent"}
    sender_never = {"muted": False, "notify": "never"}

    def ts(hour: int, minute: int) -> float:
        return datetime(2026, 6, 15, hour, minute, tzinfo=ZoneInfo(tz)).timestamp()

    # 23:30 local -> inside quiet hours (after start)
    assert nt.in_quiet_hours(settings, ts(23, 30), tz) is True
    assert nt.decide("urgent", sender_default, settings, ts(23, 30), tz) == "loud"
    assert nt.decide("high", sender_default, settings, ts(23, 30), tz) == "quiet"
    assert nt.decide("normal", sender_default, settings, ts(23, 30), tz) == "none"
    assert nt.decide("normal", sender_normal, settings, ts(23, 30), tz) == "quiet"

    # 02:15 local -> inside quiet hours (after midnight, before 07:30)
    assert nt.in_quiet_hours(settings, ts(2, 15), tz) is True
    assert nt.decide("high", sender_default, settings, ts(2, 15), tz) == "quiet"

    # 10:00 local -> outside quiet hours
    assert nt.in_quiet_hours(settings, ts(10, 0), tz) is False
    assert nt.decide("high", sender_default, settings, ts(10, 0), tz) == "loud"
    assert nt.decide("normal", sender_normal, settings, ts(10, 0), tz) == "quiet"

    # Muted and never senders never notify
    assert nt.decide("urgent", sender_muted, settings, ts(10, 0), tz) == "none"
    assert nt.decide("urgent", sender_never, settings, ts(10, 0), tz) == "none"


def test_feed_cursor_and_events(owner: TestClient) -> None:
    # since=0 returns cursor only
    f0 = owner.get("/api/v1/feed").json()
    assert f0 == {"seq": 0, "events": []}

    m1 = owner.post("/api/v1/mails", json={"subject": "Urgent alert", "priority": "urgent"}, headers=H).json()["mail"]
    f1 = owner.get("/api/v1/feed?since=0").json()
    assert f1["seq"] >= 1
    assert f1["events"] == []
    cursor = f1["seq"]

    m2 = owner.post("/api/v1/mails", json={"subject": "Normal update", "priority": "normal"}, headers=H).json()["mail"]
    owner.patch(f"/api/v1/mails/{m1['id']}", json={"read": True}, headers=H)

    f2 = owner.get(f"/api/v1/feed?since={cursor}").json()
    assert f2["seq"] > cursor
    assert len(f2["events"]) == 2
    assert f2["events"][0]["type"] == "mail"
    assert f2["events"][0]["mail"]["id"] == m2["id"]
    assert f2["events"][0]["notify"] == "none"
    assert f2["events"][1]["type"] == "changed"
    assert f2["events"][1]["ids"] == [m1["id"]]


def test_sse_stream_delivers_events(owner: TestClient) -> None:
    got: list[str] = []

    def send_after() -> None:
        time.sleep(0.15)
        owner.post("/api/v1/mails", json={"subject": "Live mail", "priority": "high"}, headers=H)
        time.sleep(0.1)
        owner.app.state.bus.close()

    t = threading.Thread(target=send_after, daemon=True)
    t.start()
    with owner.stream("GET", "/api/v1/stream") as resp:
        assert resp.status_code == 200
        for line in resp.iter_lines():
            if line:
                got.append(line)
            if any('"Live mail"' in x for x in got):
                break
    t.join(timeout=2)
    text = "\n".join(got)
    assert "event: counts" in text
    assert "event: mail" in text
    assert "Live mail" in text
