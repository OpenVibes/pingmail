"""Times, `changes` and alerts (docs/CHANGES.md), and that nothing an older client reads has changed.

tests/fixtures/v2.sqlite is a made-up inbox saved by 0.3.0, v2-answers.json what 0.3.0 answered for it.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from smartmail.alerts import Notifier
from smartmail.app import create_app
from smartmail.config import Settings
from smartmail.deps import Actor
from smartmail.mcp_tools import Caller, Tools

from .conftest import H, Clock, make_key

FIXTURES = Path(__file__).parent / "fixtures"
OLD = json.loads((FIXTURES / "v2-answers.json").read_text())
ME, BOT = Actor("Owner", "web"), Actor("desk-agent", "mcp", 5, "desk-agent", "send")
DAY = 86400


@pytest.fixture
def old_app(tmp_path: Path):
    (tmp_path / "data").mkdir()
    shutil.copy(FIXTURES / "v2.sqlite", tmp_path / "data" / "smartmail.sqlite")
    return create_app(Settings(data=tmp_path / "data", ai=False, run_background=False), clock=Clock(OLD["now"]))


def as_key(app, uid: int, scope: str, name: str = "k") -> dict[str, str]:
    return {"Authorization": "Bearer " + app.state.auth.issue(uid, "key", name, scope)[0]}


def added(old, new, where="") -> set[str]:
    """Everything old must still be there and equal; gives the names of the fields that came along."""
    if isinstance(old, dict):
        assert isinstance(new, dict) and set(old) <= set(new), where
        return (set(new) - set(old)).union(*(added(old[k], new[k], f"{where}.{k}") for k in old))
    if isinstance(old, list):
        assert isinstance(new, list) and len(old) == len(new), where
        return set().union(*(added(a, b, f"{where}[{i}]") for i, (a, b) in enumerate(zip(old, new))))
    assert old == new, where
    return set()


# ------------------------------------------------------------------ older clients, older databases

def test_every_old_answer_is_still_there(old_app) -> None:
    c, full, read = TestClient(old_app), as_key(old_app, 1, "full"), as_key(old_app, 1, "read")
    for answers, h in ((OLD["rest"], full), (OLD["read"], read)):
        for path, was in answers.items():
            got = c.get("/api/v1" + path, headers=h)
            assert got.status_code == 200, path
            extra = added(was, got.json(), path)
            assert extra <= ({"created_at", "updated_at"} if path in ("/senders", "/watchers", "/mailboxes") else {"deleted_at"}), path
    for path in ("/mails", "/mails?view=all", "/activity", "/activity?limit=4", "/labels", "/settings", "/feed?since=3"):
        assert c.get("/api/v1" + path, headers=full).content == json.dumps(
            OLD["rest"][path], ensure_ascii=False, separators=(",", ":")).encode(), path
    me = Caller(old_app.state.db.one("SELECT * FROM users WHERE id=1"), {"kind": "key", "scope": "full", "name": "k", "id": 9})
    for name, args, was in OLD["mcp"]:
        assert added(was, json.loads(json.dumps(getattr(Tools(old_app), name)(me, **args))), name) <= {"updated_at", "deleted_at"}
    for scope, tools in OLD["tools"].items():
        now = {t.name: set(t.inputSchema["properties"]) for t in asyncio.run(old_app.state.mcp[scope].list_tools())}
        assert set(now) - set(tools) == (set() if scope == "send" else {"changes"})
        assert all(set(args) <= now[name] <= set(args) | {"from", "to", "by"} for name, args in tools.items())


def test_an_old_database_keeps_every_row(old_app, tmp_path: Path) -> None:
    before, after = sqlite3.connect(FIXTURES / "v2.sqlite"), sqlite3.connect(tmp_path / "data" / "smartmail.sqlite")
    for (table,) in before.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'mails_fts_%'").fetchall():
        columns = ", ".join(f'"{r[1]}"' for r in before.execute(f"PRAGMA table_info({table})"))
        rows = f"SELECT {columns} FROM {table} ORDER BY rowid"
        assert before.execute(rows).fetchall() == after.execute(rows).fetchall(), table
    assert after.execute("SELECT version FROM schema_version").fetchone() == (2,)


def test_changes_reads_the_old_log(old_app) -> None:
    rows = old_app.state.store.changes.list(1, limit=200)["changes"]
    by = {r["id"]: r for r in rows}
    assert len(rows) == 27 and 4 not in by                                              # 4 is Kim's
    said = {i: (r["kind"].removeprefix("smartmail."), r["object"], r["title"], r["summary"]) for i, r in by.items()}
    assert said[1] == ("mail.created", "mail:1", "Deploy now?", "From Claude")
    assert said[2] == ("mail.created", "mail:2", "Backup done", "From Backup: nightly")
    assert said[3] == ("mail.updated", "mail:2", "Backup done again", "Came again from Backup: nightly")
    assert said[5] == ("mail.replied", "mail:1", "Deploy now?", "Answered")
    assert said[6] == ("mail.updated", "mail:2", "Backup done again", "Read, starred")
    assert said[7] == ("mail.created", "mail:5", "A mail", "") and said[8] == ("mail.deleted", "mail:5", "A mail", "")
    assert said[9] == ("mail.purged", "", "A mail", "Removed for good")
    assert said[13] == ("mail.restored", "mail:6", "Old report", "")
    assert said[14] == ("mail.updated", "", "2 mails", "Archive")
    assert said[17] == ("mail.created", "mail:8", "Look at the prices", "To trader")
    assert said[16] == ("mailbox.created", "", "trader", "") and said[21] == ("watcher.created", "", "Nightly job", "")
    assert said[20] == ("mailbox.deleted", "", "old", "") and said[25] == ("watcher.deleted", "", "Old feed", "")
    assert said[26] == ("sender.updated", "", "Claude", "") and said[27] == ("settings.updated", "", "Settings", "")
    assert by[1]["actor"] == {"type": "agent", "name": "desk-agent", "via": "api"} and by[5]["actor"]["type"] == "me"
    assert by[1]["at"].endswith("+00:00") and "Very private" not in json.dumps(rows)


# ------------------------------------------------------------------ who may see what

def test_changes_stays_inside_the_account_and_the_scope(old_app) -> None:
    c = TestClient(old_app)
    sam = c.get("/api/v1/changes?limit=200", headers=as_key(old_app, 1, "read")).text
    kim = c.get("/api/v1/changes?limit=200", headers=as_key(old_app, 2, "read")).json()["changes"]
    assert "Kim" not in sam and [r["title"] for r in kim] == ["Kim's secret plan"]
    r = c.get("/api/v1/changes", headers=as_key(old_app, 1, "send"))
    assert r.status_code == 403 and c.get("/api/v1/changes").status_code == 401
    servers = old_app.state.mcp
    assert "`changes`" in servers["read"].instructions and "`changes`" not in servers["send"].instructions


def test_a_removed_mail_is_only_a_mail(owner: TestClient, app, clock: Clock) -> None:
    store = app.state.store
    ids = [store.create_mail(1, {"subject": s, "sender": "Bank"}, BOT)["mail"]["id"] for s in ("Secret one", "Secret two", "Fine")]
    store.reply(1, ids[0], "a secret answer", None, ME)
    for i in ids[:2]:
        store.trash(1, i, ME)
    assert "Secret one" in json.dumps(store.changes.list(1))
    assert "secret answer" not in json.dumps(store.changes.list(1))                     # the answer is in the mail, not here
    store.delete_forever(1, ids[0], ME)
    clock.advance(31 * DAY)
    assert store.purge_trash() == 1
    old = owner.get("/api/v1/activity").json()["activity"]
    assert "purged" not in {a["action"] for a in old} and old[0]["action"] == "deleted"  # the old list knows no new lines
    rows = store.changes.list(1, kinds="mail.purged")["changes"]
    assert [(r["object"], r["title"], r["actor"]["type"]) for r in rows] == [(f"mail:{ids[1]}", "A mail", "app")]   # 31 days: the first is gone
    assert "Secret" not in json.dumps(store.changes.list(1, limit=200)) and "Fine" in json.dumps(store.changes.list(1))
    clock.advance(31 * DAY)
    assert store.changes.list(1, kinds="mail.purged")["changes"] == []
    store.prune()
    assert app.state.db.val("SELECT COUNT(*) FROM activity WHERE quiet=1", (), 0) == 0


def test_a_busy_month_is_kept(app, owner: TestClient, clock: Clock) -> None:
    app.state.db.conn().executemany("INSERT INTO activity(user_id, at, who, action, summary) VALUES(1, ?, 'x', 'settings', '')",
                                    [(clock() - 40 * DAY,)] * 30 + [(clock() - DAY,)] * 2100)
    app.state.store.prune()
    assert app.state.db.val("SELECT COUNT(*) FROM activity") == 2100


# ------------------------------------------------------------------ ranges, filters, pages

def test_ranges_on_every_list(old_app) -> None:
    c = TestClient(old_app)
    c.headers.update(as_key(old_app, 1, "read"))

    def got(path: str, key: str, field: str) -> list:
        r = c.get("/api/v1" + path)
        assert r.status_code == 200, r.text
        return [x[field] for x in r.json()[key]]

    first, folded = (OLD["rest"]["/mails/1"]["mail"]["created_at"], next(
        m["updated_at"] for m in OLD["rest"]["/mails?view=all"]["mails"] if m["id"] == 2))
    assert got(f"/mails?view=all&to={first}", "mails", "id") == [1]
    assert got(f"/mails?view=all&by=updated&from={folded}&to={folded}", "mails", "id") == [2]
    assert got(f"/mails?view=all&from={folded}&to={folded}", "mails", "id") == []
    assert got("/mails?view=all&q=report&from=today", "mails", "subject") == ["New report"]
    assert got("/mails?view=trash&from=yesterday", "mails", "id") == []
    assert got("/senders?from=today", "senders", "name") == got("/senders", "senders", "name")
    assert got("/senders?to=" + first, "senders", "name") == ["Claude"]
    assert got("/watchers?by=updated&from=today", "watchers", "name") == ["Nightly job"]
    assert got("/watchers?to=yesterday", "watchers", "name") == [] == got("/mailboxes?to=yesterday", "mailboxes", "name")
    assert got("/mailboxes?from=today", "mailboxes", "name") == ["trader"]
    assert got("/activity?from=yesterday", "activity", "id") == []
    for path in ("/mails", "/senders", "/watchers", "/mailboxes", "/activity", "/changes"):
        r = c.get(f"/api/v1{path}?from=someday")
        assert r.status_code == 400 and "last 7 days" in r.json()["detail"], path


def test_filters_and_pages(old_app) -> None:
    changes = old_app.state.store.changes.list
    assert [r["id"] for r in changes(1, kinds="mail.deleted,mailbox.deleted")["changes"]] == [20, 15, 12, 8]
    assert {r["actor"]["name"] for r in changes(1, who="agent")["changes"]} == {"desk-agent"}
    assert changes(1, "yesterday")["changes"] == [] and len(changes(1, "last 24 hours")["changes"]) == 27
    seen, cursor = [], None
    while True:
        page = changes(1, kinds=["mail"], limit=3, cursor=cursor)
        seen += [r["id"] for r in page["changes"]]
        if not (cursor := page["next_cursor"]):
            break
    assert seen == [r["id"] for r in changes(1, kinds="smartmail.mail", limit=200)["changes"]] and len(seen) == 17


def test_new_lines_say_more(owner: TestClient, app) -> None:
    key, _ = make_key(owner, "desk", "full")
    agent = {"Authorization": f"Bearer {key}"}
    a, b = (owner.post("/api/v1/mails", json={"subject": s}, headers=agent).json()["mail"]["id"] for s in ("One: two", "Three"))
    owner.post("/api/v1/mails/bulk", json={"ids": [a, b], "action": "trash"}, headers=H)
    owner.post(f"/api/v1/mails/{a}/restore", headers=H)
    owner.post(f"/api/v1/mails/{a}/attachments", files={"file": ("log.txt", b"x")}, headers=H)
    w = owner.post("/api/v1/watchers", json={"name": "Job", "kind": "heartbeat", "config": {"every_s": 86400}}, headers=H).json()["watcher"]
    owner.patch(f"/api/v1/watchers/{w['id']}", json={"priority": "high"}, headers=H)
    owner.delete(f"/api/v1/watchers/{w['id']}", headers=H)
    rows = owner.get("/api/v1/changes").json()["changes"]
    assert [(r["kind"].removeprefix("smartmail."), r["object"], r["title"], r["summary"]) for r in rows[:7]] == [
        ("watcher.deleted", f"watcher:{w['id']}", "Job", ""), ("watcher.updated", f"watcher:{w['id']}", "Job", "Changed priority"),
        ("watcher.created", f"watcher:{w['id']}", "Job", "Watches by heartbeat"),
        ("mail.updated", f"mail:{a}", "One: two", "Added a file"), ("mail.restored", f"mail:{a}", "One: two", "Taken out of the trash"),
        ("mail.deleted", "", "2 mails", "Moved to the trash"), ("mail.created", f"mail:{b}", "Three", "From desk")]
    assert sorted(rows[5]["mails"]) == [a, b] and rows[6]["actor"] == {"type": "agent", "name": "desk", "via": "api"}
    assert "file" not in {x["action"] for x in owner.get("/api/v1/activity").json()["activity"]}


# ------------------------------------------------------------------ alerts

class Desk:
    """Takes alerts as Pingdesk does."""

    def __init__(self) -> None:
        self.got: list[dict] = []
        desk = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a) -> None:
                pass

            def do_POST(self) -> None:  # noqa: N802
                alerts = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["alerts"]
                desk.got += alerts
                body = json.dumps({"accepted": [{"key": a["key"]} for a in alerts], "rejected": []}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def alerting(tmp_path: Path):
    desk = Desk()
    app = create_app(Settings(data=tmp_path / "data", ai=False, run_background=False, registration="open",
                              notify_url=desk.url, notify_key="k"))
    for i, name in enumerate(("owner", "kim")):
        app.state.auth.register(f"{name}@example.com", "correct-horse-1", name)
    yield app, desk
    desk.server.shutdown()


def kinds(app, desk: Desk) -> list[tuple[str, str]]:
    app.state.store.notifier.flush_once()
    out, desk.got[:] = [(a["kind"].removeprefix("smartmail."), a["needs"]) for a in desk.got], []
    return out


def test_only_my_answer_to_an_agent_needs_one(alerting) -> None:
    app, desk = alerting
    s = app.state.store
    ask = s.create_mail(1, {"subject": "Deploy now?", "choices": ["Yes"]}, BOT)["mail"]["id"]
    s.reply(1, ask, None, "Yes", ME)
    s.notifier.flush_once()
    assert desk.got[1]["fetch"] == {"tool": "read_mail", "arguments": {"id": ask}} and desk.got[1]["object"] == f"mail:{ask}"
    assert desk.got[1]["summary"] == "Deploy now?: Answered" and desk.got[1]["actor"]["type"] == "me"
    assert kinds(app, desk) == [("mail.created", "info"), ("mail.replied", "agent")]
    s.reply(1, ask, "from a key", None, BOT)
    down = s.create_mail(1, {"subject": "Down"}, Actor("Uptime", "watcher"))["mail"]["id"]
    s.reply(1, down, "ok", None, ME)
    s.patch(1, ask, {"read": True}, ME)
    s.patch(1, ask, {"read": True, "archived": True}, ME)
    s.trash(1, ask, ME)
    s.delete_forever(1, ask, ME)
    assert kinds(app, desk) == [("mail.replied", "info"), ("mail.created", "info"), ("mail.replied", "info"),
                                ("mail.updated", "info"), ("mail.deleted", "info")]


def test_no_alert_about_pingdesks_mails_or_another_account(alerting) -> None:
    app, desk = alerting
    s = app.state.store
    one = s.create_mail(1, {"subject": "Need a decision", "source": {"app": "pingdesk", "ref": "alert-4"}, "needs_reply": True}, BOT)["mail"]["id"]
    two = s.create_mail(1, {"subject": "Stuck", "dedupe": "pingdesk:stuck:4"}, BOT)["mail"]["id"]
    s.reply(1, one, "Go on", None, ME)
    s.create_mail(1, {"subject": "Going on", "reply_to": one}, Actor("other", "api", 9, "other", "full"))
    s.bulk(1, [one, two], "archive", ME)
    s.trash(1, two, ME)
    kims = s.create_mail(2, {"subject": "Kim's plan"}, BOT)["mail"]["id"]
    s.reply(2, kims, "Yes", None, Actor("kim", "web"))
    assert app.state.db.val("SELECT COUNT(*) FROM notify_outbox") == 0
    assert len(s.changes.list(1)["changes"]) == 6                                       # `changes` still tells


def test_off_means_nothing_written_and_no_change_without_its_alert(app, owner: TestClient) -> None:
    s, db = app.state.store, app.state.db
    s.create_mail(1, {"subject": "One"}, BOT)
    assert db.val("SELECT COUNT(*) FROM notify_outbox") == 0
    s.notifier = Notifier("smartmail", db.path, "http://127.0.0.1:9", "k")
    db.x("CREATE TRIGGER broken BEFORE INSERT ON notify_outbox BEGIN SELECT RAISE(ABORT, 'full'); END")
    with pytest.raises(sqlite3.Error):
        s.create_mail(1, {"subject": "Two"}, BOT)
    assert db.val("SELECT COUNT(*) FROM mails") == 1 == db.val("SELECT COUNT(*) FROM activity")
