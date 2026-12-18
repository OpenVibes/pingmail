"""Agent mailboxes (0.3.0): routes, send-key permissions, the inbox long poll, reply_to, views, counts, feed."""
from __future__ import annotations

import asyncio
import base64
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from smartmail.db import Conflict, Forbidden
from smartmail.mcp_tools import Caller, Tools

from .conftest import H, make_key


def bearer(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def feed_since(owner: TestClient, seq: int) -> list[dict]:
    return owner.get(f"/api/v1/feed?since={seq}").json()["events"]


def top_seq(owner: TestClient) -> int:
    return owner.get("/api/v1/feed").json()["seq"] or 0


def write(owner: TestClient, name: str, **kw) -> dict:
    r = owner.post(f"/api/v1/mailboxes/{name}/mails", json={"subject": "Hi", **kw}, headers=H)
    assert r.status_code == 201, r.text
    return r.json()["mail"]


def test_send_key_creates_and_owns_its_mailbox(owner: TestClient) -> None:
    trader, trader_key = make_key(owner, "pingbuddy")
    other, _ = make_key(owner, "other-agent")
    reader, _ = make_key(owner, "phone", "read")

    r = owner.put("/api/v1/mailboxes/trader", json={"display": "Trader", "description": "Swing trades"}, headers=bearer(trader))
    assert r.status_code == 201, r.text
    box = r.json()["mailbox"]
    assert box["key_id"] == trader_key["id"] and box["key_name"] == "pingbuddy"
    assert box["display"] == "Trader" and box["unread"] == 0 and box["threads"] == 0 and box["last_mail_at"] is None

    again = owner.put("/api/v1/mailboxes/trader", json={"description": "Swing trades on NSE"}, headers=bearer(trader))
    assert again.status_code == 200 and again.json()["mailbox"]["description"] == "Swing trades on NSE"

    # another send key can't take it over, can't see it, can't read its inbox
    assert owner.put("/api/v1/mailboxes/trader", json={}, headers=bearer(other)).status_code == 409
    assert owner.get("/api/v1/mailboxes", headers=bearer(other)).json()["mailboxes"] == []
    assert owner.get("/api/v1/mailboxes/trader/inbox", headers=bearer(other)).status_code == 403
    assert [b["name"] for b in owner.get("/api/v1/mailboxes", headers=bearer(trader)).json()["mailboxes"]] == ["trader"]

    # a send key can only name itself as reader, can't delete, can't write as you
    assert owner.put("/api/v1/mailboxes/mine", json={"key_id": trader_key["id"] + 99}, headers=bearer(other)).status_code == 403
    assert owner.delete("/api/v1/mailboxes/trader", headers=bearer(trader)).status_code == 403
    assert owner.post("/api/v1/mailboxes/trader/mails", json={"subject": "x"}, headers=bearer(trader)).status_code == 403
    # read keys see every mailbox but can't change one; bad names are refused
    assert len(owner.get("/api/v1/mailboxes", headers=bearer(reader)).json()["mailboxes"]) == 1
    assert owner.put("/api/v1/mailboxes/x", json={}, headers=bearer(reader)).status_code == 403
    for bad in ("Trader", "-x", "a_b", "x" * 41):
        assert owner.put(f"/api/v1/mailboxes/{bad}", json={}, headers=H).status_code == 400, bad
    assert owner.get("/api/v1/mailboxes/nope/inbox", headers=bearer(trader)).status_code == 404


def test_session_sets_reader_and_deletes(owner: TestClient) -> None:
    tok, key = make_key(owner, "pingbuddy")
    r = owner.put("/api/v1/mailboxes/server-fixer", json={}, headers=H)
    assert r.status_code == 201
    box = r.json()["mailbox"]
    assert box["key_id"] is None and box["display"] == "Server Fixer"
    # nobody reads it: the send key can't, until you give it to the key
    assert owner.get("/api/v1/mailboxes/server-fixer/inbox", headers=bearer(tok)).status_code == 403
    assert owner.put("/api/v1/mailboxes/server-fixer", json={"key_id": 999}, headers=H).status_code == 404
    box = owner.put("/api/v1/mailboxes/server-fixer", json={"key_id": key["id"]}, headers=H).json()["mailbox"]
    assert box["key_id"] == key["id"]
    assert owner.get("/api/v1/mailboxes/server-fixer/inbox", headers=bearer(tok)).status_code == 200
    # a read key reads the inbox only when it is the reader
    rtok, rkey = make_key(owner, "phone", "read")
    assert owner.get("/api/v1/mailboxes/server-fixer/inbox", headers=bearer(rtok)).status_code == 403
    owner.put("/api/v1/mailboxes/notes", json={"key_id": rkey["id"]}, headers=H)
    assert owner.get("/api/v1/mailboxes/notes/inbox", headers=bearer(rtok)).status_code == 200

    m = write(owner, "server-fixer", subject="Disk full?")
    # a revoked key reads nothing; the mailbox falls back to "no reader"
    owner.delete(f"/api/v1/keys/{key['id']}", headers=H)
    boxes = {b["name"]: b for b in owner.get("/api/v1/mailboxes", headers=H).json()["mailboxes"]}
    assert boxes["server-fixer"]["key_id"] is None and boxes["notes"]["key_id"] == rkey["id"]

    assert owner.delete("/api/v1/mailboxes/server-fixer", headers=H).json() == {"ok": True}
    assert [b["name"] for b in owner.get("/api/v1/mailboxes", headers=H).json()["mailboxes"]] == ["notes"]
    kept = owner.get(f"/api/v1/mails/{m['id']}").json()["mail"]
    assert kept["mailbox"] == "server-fixer" and kept["to_mailbox"] == "server-fixer"
    acts = [a["action"] for a in owner.get("/api/v1/activity").json()["activity"]]
    assert {"mailbox.create", "mailbox.update", "mailbox.delete", "mail.to_mailbox"} <= set(acts)


def test_write_inbox_reply_to_round_trip(owner: TestClient) -> None:
    tok, key = make_key(owner, "pingbuddy")
    sh = bearer(tok)
    owner.put("/api/v1/mailboxes/trader", json={}, headers=sh)
    owner.post("/api/v1/mails", json={"subject": "Earlier mail, so the feed has a cursor"}, headers=sh)

    seq = top_seq(owner)
    mine = write(owner, "trader", subject="Watch INFY", body="Buy under **1500**.")
    assert mine["from"]["kind"] == "user" and mine["to_mailbox"] == "trader" and mine["mailbox"] == "trader"
    assert mine["reply_to"] is None and mine["read_at"] is not None
    # your mail to a mailbox never notifies: a `changed` event only, no `mail` event
    events = feed_since(owner, seq)
    assert [e["type"] for e in events] == ["changed"] and events[0]["ids"] == [mine["id"]]
    assert owner.get("/api/v1/mailboxes", headers=sh).json()["mailboxes"][0]["unread"] == 1
    # not in the inbox, but in Sent
    assert all(m["id"] != mine["id"] for m in owner.get("/api/v1/mails?view=inbox").json()["mails"])
    assert any(m["id"] == mine["id"] for m in owner.get("/api/v1/mails?view=sent").json()["mails"])

    got = owner.get("/api/v1/mailboxes/trader/inbox?after=0", headers=sh).json()["mails"]
    assert [m["id"] for m in got] == [mine["id"]] and got[0]["body"] == "Buy under **1500**."
    assert owner.get("/api/v1/mailboxes", headers=sh).json()["mailboxes"][0]["unread"] == 0
    assert owner.get(f"/api/v1/mailboxes/trader/inbox?after={mine['id']}", headers=sh).json()["mails"] == []

    seq = top_seq(owner)
    r = owner.post("/api/v1/mails", json={"subject": "Re: Watch INFY", "body": "Watching.", "reply_to": mine["id"],
                                          "priority": "high"}, headers=sh)
    assert r.status_code == 201, r.text
    ans = r.json()["mail"]
    assert ans["thread_id"] == mine["thread_id"] and ans["mailbox"] == "trader" and ans["reply_to"] == mine["id"]
    assert ans["to_mailbox"] is None and ans["from"]["key_id"] == key["id"]
    # the agent's answer is a normal mail event and notifies by the usual rules
    ev = [e for e in feed_since(owner, seq) if e["type"] == "mail"]
    assert len(ev) == 1 and ev[0]["notify"] == "loud"
    assert owner.get(f"/api/v1/mails/{mine['id']}").json()["mail"]["replied"] is True
    counts = owner.get("/api/v1/mails").json()["counts"]
    assert counts["mailboxes"] == {"trader": 1}

    # your normal reply to the agent's answer reaches the mailbox inbox
    rep = owner.post(f"/api/v1/mails/{ans['id']}/reply", json={"text": "Also TCS."}, headers=H).json()["reply"]
    assert rep["mailbox"] == "trader"
    assert [m["id"] for m in owner.get(f"/api/v1/mailboxes/trader/inbox?after={mine['id']}", headers=sh).json()["mails"]] == [rep["id"]]
    # the agent's reply_to mail doesn't show up as one of *your* replies
    assert owner.get(f"/api/v1/mails/{mine['id']}/replies").json()["replies"] == []

    # one row per thread in the mailbox view, with the thread's size; reading the answer clears the count
    rows = owner.get("/api/v1/mails?view=mailbox&mailbox=trader").json()["mails"]
    assert len(rows) == 1 and rows[0]["id"] == rep["id"] and rows[0]["thread_count"] == 3
    owner.patch(f"/api/v1/mails/{ans['id']}", json={"read": True}, headers=H)
    assert owner.get("/api/v1/mails").json()["counts"]["mailboxes"] == {"trader": 0}
    assert owner.get("/api/v1/mails?view=mailbox").status_code == 400


def test_thread_id_and_attachments(owner: TestClient) -> None:
    tok, _ = make_key(owner, "pingbuddy")
    other, _ = make_key(owner, "other")
    owner.put("/api/v1/mailboxes/recipes", json={}, headers=bearer(tok))
    owner.put("/api/v1/mailboxes/garden", json={}, headers=H)
    pdf = base64.b64encode(b"%PDF-1.4 tiny").decode()
    first = write(owner, "recipes", subject="Dal recipe", attachments=[{"name": "dal.pdf", "type": "application/pdf", "data_base64": pdf}])
    # continue the thread; the subject defaults to Re: the first one
    nxt = write(owner, "recipes", subject="", thread_id=first["thread_id"], body="Less salt.")
    assert nxt["thread_id"] == first["thread_id"] and nxt["subject"] == "Re: Dal recipe"
    # a thread of another mailbox, or an unknown one, is refused
    assert owner.post("/api/v1/mailboxes/garden/mails", json={"subject": "x", "thread_id": first["thread_id"]}, headers=H).status_code == 409
    assert owner.post("/api/v1/mailboxes/garden/mails", json={"subject": "x", "thread_id": 9999}, headers=H).status_code == 404
    assert owner.post("/api/v1/mailboxes/nope/mails", json={"subject": "x"}, headers=H).status_code == 404

    att = first["attachments"][0]
    assert owner.get(f"/api/v1/attachments/{att['id']}", headers=bearer(tok)).content == b"%PDF-1.4 tiny"
    assert owner.get(f"/api/v1/attachments/{att['id']}", headers=bearer(other)).status_code == 403


def test_reply_to_refused_outside_the_keys_threads(owner: TestClient) -> None:
    a, _ = make_key(owner, "agent-a")
    b, _ = make_key(owner, "agent-b")
    owner.put("/api/v1/mailboxes/alpha", json={}, headers=bearer(a))
    in_alpha = write(owner, "alpha", subject="For A only")
    a_own = owner.post("/api/v1/mails", json={"subject": "A's report", "thread": "a-report"}, headers=bearer(a)).json()["mail"]
    plain = owner.post("/api/v1/mails", json={"subject": "Script mail"}, headers=H).json()["mail"]

    for target in (in_alpha, a_own, plain):
        r = owner.post("/api/v1/mails", json={"subject": "Sneak", "reply_to": target["id"]}, headers=bearer(b))
        assert r.status_code == 403, target["subject"]
    assert owner.post("/api/v1/mails", json={"subject": "x", "reply_to": 9999}, headers=bearer(b)).status_code == 404
    # B can't start a thread in A's mailbox, or post into it by its thread string
    assert owner.post("/api/v1/mails", json={"subject": "x", "mailbox": "alpha"}, headers=bearer(b)).status_code == 403
    owner.post("/api/v1/mails", json={"subject": "Daily", "mailbox": "alpha", "thread": "alpha-daily"}, headers=bearer(a))
    assert owner.post("/api/v1/mails", json={"subject": "x", "thread": "alpha-daily"}, headers=bearer(b)).status_code == 403

    # A may answer into its own thread and its mailbox thread; a full session may answer anywhere
    assert owner.post("/api/v1/mails", json={"subject": "More", "reply_to": a_own["id"]}, headers=bearer(a)).status_code == 201
    assert owner.post("/api/v1/mails", json={"subject": "Ok", "reply_to": in_alpha["id"]}, headers=bearer(a)).status_code == 201
    assert owner.post("/api/v1/mails", json={"subject": "Me", "reply_to": plain["id"]}, headers=H).status_code == 201
    # reply_to and a different mailbox don't mix
    owner.put("/api/v1/mailboxes/beta", json={}, headers=H)
    assert owner.post("/api/v1/mails", json={"subject": "x", "reply_to": in_alpha["id"], "mailbox": "beta"}, headers=H).status_code == 409


def test_mailbox_field_on_send(owner: TestClient) -> None:
    tok, _ = make_key(owner, "pingbuddy")
    sh = bearer(tok)
    owner.put("/api/v1/mailboxes/trader", json={}, headers=sh)
    owner.put("/api/v1/mailboxes/garden", json={}, headers=H)
    m = owner.post("/api/v1/mails", json={"subject": "Morning report", "mailbox": "trader"}, headers=sh).json()["mail"]
    assert m["mailbox"] == "trader"
    assert owner.post("/api/v1/mails", json={"subject": "x", "mailbox": "nope"}, headers=sh).status_code == 404
    # a thread string the key started joins the mailbox; one of another mailbox is a conflict
    t1 = owner.post("/api/v1/mails", json={"subject": "Plan", "thread": "plan"}, headers=sh).json()["mail"]
    t2 = owner.post("/api/v1/mails", json={"subject": "Plan 2", "thread": "plan", "mailbox": "trader"}, headers=sh).json()["mail"]
    assert t2["thread_id"] == t1["thread_id"] and t2["mailbox"] == "trader"
    assert owner.get(f"/api/v1/mails/{t1['id']}").json()["mail"]["mailbox"] == "trader"
    assert owner.post("/api/v1/mails", json={"subject": "x", "thread": "plan", "mailbox": "garden"}, headers=H).status_code == 409
    # a thread started by someone else can't be pulled into the key's mailbox
    owner.post("/api/v1/mails", json={"subject": "Yours", "thread": "yours"}, headers=H)
    assert owner.post("/api/v1/mails", json={"subject": "x", "thread": "yours", "mailbox": "trader"}, headers=sh).status_code == 403


def test_old_style_sends_are_unchanged(owner: TestClient) -> None:
    tok, key = make_key(owner, "claude-pc")
    sh = bearer(tok)
    a = owner.post("/api/v1/mails", json={"subject": "Deploy?", "thread": "deploy", "choices": ["Yes", "No"]}, headers=sh).json()["mail"]
    b = owner.post("/api/v1/mails", json={"subject": "Other key, same thread", "thread": "deploy"}, headers=H).json()["mail"]
    assert a["thread_id"] == b["thread_id"]
    for m in (a, b):
        assert m["mailbox"] is None and m["to_mailbox"] is None and m["reply_to"] is None
    plain = owner.post("/api/v1/send?subject=Backup%20done&priority=low", content=b"12 GB", headers=sh).json()
    assert plain["deduped"] is False
    rep = owner.post(f"/api/v1/mails/{a['id']}/reply", json={"choice": "Yes"}, headers=H).json()["reply"]
    assert rep["reply_to"] == a["id"] and rep["choice"] == "Yes" and rep["mailbox"] is None
    got = owner.get(f"/api/v1/mails/{a['id']}/replies", headers=sh).json()["replies"]
    assert [r["id"] for r in got] == [rep["id"]]
    assert owner.get(f"/api/v1/mails/{b['id']}/replies", headers=sh).status_code == 403
    assert owner.get("/api/v1/mails", headers=sh).status_code == 403
    assert owner.get("/api/v1/mails").json()["counts"]["mailboxes"] == {}


def test_inbox_long_poll(owner: TestClient) -> None:
    tok, _ = make_key(owner, "pingbuddy")
    sh = bearer(tok)
    owner.put("/api/v1/mailboxes/trader", json={}, headers=sh)

    async def run() -> tuple[float, list[dict]]:
        app = owner.app
        app.state.waiters.bind(asyncio.get_running_loop())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as ac:
            async def write_soon() -> None:
                await asyncio.sleep(0.15)
                await asyncio.to_thread(write, owner, "trader", subject="Wake up")

            t0 = time.monotonic()
            task = asyncio.create_task(write_soon())
            resp = await ac.get("/api/v1/mailboxes/trader/inbox?after=0&wait=5", headers=sh)
            await task
            return time.monotonic() - t0, resp.json()["mails"]

    elapsed, mails = asyncio.run(run())
    assert elapsed < 2.0, elapsed
    assert [m["subject"] for m in mails] == ["Wake up"]


def test_mcp_open_check_and_answer(owner: TestClient) -> None:
    app = owner.app
    u = app.state.auth.find_user("owner@example.com")
    _, t_a = app.state.auth.issue(u["id"], "key", "pingbuddy", "send")
    _, t_b = app.state.auth.issue(u["id"], "key", "other", "send")
    a, b, tools = Caller(u, t_a), Caller(u, t_b), Tools(app)

    box = tools.open_mailbox(a, "trader", display="Trader")["mailbox"]
    assert box["key_name"] == "pingbuddy"
    with pytest.raises(Conflict):
        tools.open_mailbox(b, "trader")
    with pytest.raises(Forbidden):
        asyncio.run(tools.check_mailbox(b, "trader"))

    mine = write(owner, "trader", subject="Check RELIANCE", body="Levels?")
    got = asyncio.run(tools.check_mailbox(a, "trader"))["mails"]
    assert got == [{"id": mine["id"], "thread_id": mine["thread_id"], "subject": "Check RELIANCE", "body": "Levels?",
                    "attachments": [], "at": mine["created_at"]}]
    assert asyncio.run(tools.check_mailbox(a, "trader", after=mine["id"]))["mails"] == []

    sent = tools.send_mail(a, subject="Re: Check RELIANCE", body="Support 2400.", reply_to=mine["id"])
    ans = owner.get(f"/api/v1/mails/{sent['id']}").json()
    assert ans["mail"]["mailbox"] == "trader" and [m["id"] for m in ans["thread"]] == [mine["id"], sent["id"]]
    with pytest.raises(Forbidden):
        tools.send_mail(b, subject="Sneak", reply_to=mine["id"])
    asked = asyncio.run(tools.ask(a, question="Buy now?", choices=["Yes", "No"], mailbox="trader"))
    assert owner.get(f"/api/v1/mails/{asked['id']}").json()["mail"]["mailbox"] == "trader"
    acts = owner.get("/api/v1/activity").json()["activity"]
    assert any(x["action"] == "mailbox.create" and x["via"] == "mcp" and x["who"] == "pingbuddy" for x in acts)
