from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from smartmail.app import create_app
from smartmail.config import Settings
from smartmail.watchers import FetchResult

from .conftest import EMAIL, H, PASSWORD, Clock, make_key


def _make_app(tmp_path: Path, clock: Clock, responses: dict[str, list[FetchResult | Exception]]):
    async def fake_fetch(url: str, headers: dict[str, str]) -> FetchResult:
        q = responses[url]
        item = q.pop(0) if len(q) > 1 else q[0]
        if isinstance(item, Exception):
            raise item
        return item

    return create_app(Settings(data=tmp_path / "d", ai=False, run_background=False), fetcher=fake_fetch, clock=clock)


def test_rss_watcher_first_run_match_and_xxe_refusal(tmp_path: Path, clock: Clock) -> None:
    rss1 = """<?xml version="1.0"?><rss version="2.0"><channel><title>Feed</title>
    <item><guid>1</guid><title>Old self-hosted post</title><link>https://example.com/1</link><description>Old item</description></item>
    </channel></rss>"""
    rss2 = """<?xml version="1.0"?><rss version="2.0"><channel><title>Feed</title>
    <item><guid>1</guid><title>Old self-hosted post</title><link>https://example.com/1</link><description>Old item</description></item>
    <item><guid>2</guid><title>New self-hosted inbox</title><link>https://example.com/2</link><description>Great tool</description></item>
    <item><guid>3</guid><title>Unrelated sports</title><link>https://example.com/3</link><description>Scores</description></item>
    </channel></rss>"""
    xxe = """<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "bad">]><rss><channel></channel></rss>"""

    url = "https://example.com/feed.xml"
    app = _make_app(tmp_path, clock, {url: [
        FetchResult(200, rss1.encode()),
        FetchResult(200, rss2.encode()),
        FetchResult(200, xxe.encode()),
    ]})
    with TestClient(app) as c:
        c.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD, "name": "Owner"})
        w = c.post("/api/v1/watchers", json={
            "name": "HN", "kind": "rss", "config": {"url": url, "match": "self-hosted"}, "labels": ["news"],
        }, headers=H).json()["watcher"]

        # First run records only, 0 mails
        r1 = c.post(f"/api/v1/watchers/{w['id']}/run", headers=H).json()
        assert r1["mails"] == 0
        assert r1["watcher"]["last_ok"] is True

        # Second run mails only the matching unseen item
        r2 = c.post(f"/api/v1/watchers/{w['id']}/run", headers=H).json()
        assert r2["mails"] == 1
        mails = c.get("/api/v1/mails").json()["mails"]
        assert len(mails) == 1
        assert mails[0]["subject"] == "New self-hosted inbox"
        assert mails[0]["from"]["kind"] == "watcher"

        # DOCTYPE/ENTITY XML is refused
        r3 = c.post(f"/api/v1/watchers/{w['id']}/run", headers=H).json()
        assert r3["mails"] == 0
        assert r3["watcher"]["last_ok"] is False
        assert "DOCTYPE" in r3["watcher"]["last_error"]


def test_http_watcher_down_after_two_failures_then_back(tmp_path: Path, clock: Clock) -> None:
    url = "http://100.64.0.1:8096/health"
    app = _make_app(tmp_path, clock, {url: [
        FetchResult(503, b"err"),
        FetchResult(503, b"err"),
        FetchResult(503, b"err"),
        FetchResult(200, b"ok"),
    ]})
    with TestClient(app) as c:
        c.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD, "name": "Owner"})
        w = c.post("/api/v1/watchers", json={
            "name": "Media", "kind": "http", "config": {"url": url, "expect": "200-399"}, "priority": "urgent",
        }, headers=H).json()["watcher"]

        # 1st failure: no mail yet
        r1 = c.post(f"/api/v1/watchers/{w['id']}/run", headers=H).json()
        assert r1["mails"] == 0 and r1["watcher"]["last_ok"] is False

        # 2nd failure: "Media is down"
        r2 = c.post(f"/api/v1/watchers/{w['id']}/run", headers=H).json()
        assert r2["mails"] == 1
        assert c.get("/api/v1/mails").json()["mails"][0]["subject"] == "Media is down"

        # 3rd failure: already down, no duplicate alert
        r3 = c.post(f"/api/v1/watchers/{w['id']}/run", headers=H).json()
        assert r3["mails"] == 0

        # Recovery: "Media is back" (deduped onto same watcher http key)
        r4 = c.post(f"/api/v1/watchers/{w['id']}/run", headers=H).json()
        assert r4["mails"] == 1 and r4["watcher"]["last_ok"] is True
        mails = c.get("/api/v1/mails").json()["mails"]
        assert mails[0]["subject"] == "Media is back"
        assert mails[0]["count"] == 2


def test_page_diff_and_github_watchers(tmp_path: Path, clock: Clock) -> None:
    page_url = "https://example.com/changelog"
    gh_url = "https://api.github.com/repos/org/tool/releases"
    html1 = "<html><body><h1>Title</h1><script>var x=1;</script><h2>Changelog</h2><p>v1.0 initial</p></body></html>"
    html2 = "<html><body><h1>Title</h1><h2>Changelog</h2><p>v1.1 added dark mode</p><p>v1.0 initial</p></body></html>"
    rel1 = json.dumps([{"id": 10, "tag_name": "v1.0", "name": "v1.0", "body": "Initial", "html_url": "https://github.com/org/tool/releases/v1.0"}])
    rel2 = json.dumps([
        {"id": 11, "tag_name": "v1.1", "name": "Dark mode", "body": "Added dark mode", "html_url": "https://github.com/org/tool/releases/v1.1"},
        {"id": 10, "tag_name": "v1.0", "name": "v1.0", "body": "Initial", "html_url": "https://github.com/org/tool/releases/v1.0"},
    ])
    app = _make_app(tmp_path, clock, {
        page_url: [FetchResult(200, html1.encode()), FetchResult(200, html2.encode())],
        gh_url: [FetchResult(200, rel1.encode()), FetchResult(200, rel2.encode())],
    })
    with TestClient(app) as c:
        c.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD, "name": "Owner"})
        wp = c.post("/api/v1/watchers", json={
            "name": "Changelog", "kind": "page", "config": {"url": page_url, "selector_text": "Changelog"},
        }, headers=H).json()["watcher"]
        wg = c.post("/api/v1/watchers", json={
            "name": "Tool releases", "kind": "github", "config": {"repo": "org/tool"},
        }, headers=H).json()["watcher"]

        assert c.post(f"/api/v1/watchers/{wp['id']}/run", headers=H).json()["mails"] == 0
        assert c.post(f"/api/v1/watchers/{wp['id']}/run", headers=H).json()["mails"] == 1
        diff_mail = c.get("/api/v1/mails").json()["mails"][0]
        assert diff_mail["subject"] == "Changelog changed"
        assert "+v1.1 added dark mode" in diff_mail["body"]

        assert c.post(f"/api/v1/watchers/{wg['id']}/run", headers=H).json()["mails"] == 0
        assert c.post(f"/api/v1/watchers/{wg['id']}/run", headers=H).json()["mails"] == 1
        gh_mail = c.get("/api/v1/mails").json()["mails"][0]
        assert "v1.1" in gh_mail["subject"]
        assert gh_mail["links"][0]["url"] == "https://github.com/org/tool/releases/v1.1"


def test_heartbeat_watcher_quiet_then_back(tmp_path: Path, clock: Clock) -> None:
    app = _make_app(tmp_path, clock, {})
    with TestClient(app) as c:
        c.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD, "name": "Owner"})
        send_tok, _ = make_key(c, "backup-script", "send")
        sh = {"Authorization": f"Bearer {send_tok}"}

        w = c.post("/api/v1/watchers", json={
            "name": "Backup", "kind": "heartbeat", "config": {"every_s": 300, "grace_s": 60}, "priority": "high",
        }, headers=H).json()["watcher"]

        # Still within every_s + grace_s -> ok
        clock.advance(200)
        assert c.post(f"/api/v1/watchers/{w['id']}/run", headers=H).json()["mails"] == 0

        # Past 360s -> went quiet once
        clock.advance(200)
        r_q = c.post(f"/api/v1/watchers/{w['id']}/run", headers=H).json()
        assert r_q["mails"] == 1 and r_q["watcher"]["last_ok"] is False
        assert c.get("/api/v1/mails").json()["mails"][0]["subject"] == "Backup went quiet"

        # Running again while still quiet does not re-mail
        assert c.post(f"/api/v1/watchers/{w['id']}/run", headers=H).json()["mails"] == 0

        # Ping with send key -> "Backup is back" + note recorded
        p = c.post(f"/api/v1/watchers/{w['id']}/ping", json={"note": "Uploaded 12 GB"}, headers=sh)
        assert p.status_code == 200
        mails = c.get("/api/v1/mails").json()["mails"]
        assert mails[0]["subject"] == "Backup is back"
        assert "Uploaded 12 GB" in mails[0]["body"]
        ws = c.get("/api/v1/watchers").json()["watchers"]
        assert ws[0]["last_ok"] is True
        assert ws[0]["last_note"] == "Uploaded 12 GB"


def test_atom_feed_watcher_and_watcher_crud(tmp_path: Path, clock: Clock) -> None:
    atom1 = """<?xml version="1.0" encoding="utf-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom"><title>Blog</title>
      <entry><id>tag:1</id><title>First</title><link href="https://example.com/a1"/><summary>One</summary></entry>
    </feed>"""
    atom2 = """<?xml version="1.0" encoding="utf-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom"><title>Blog</title>
      <entry><id>tag:2</id><title>Second</title><link href="https://example.com/a2"/><summary>Two</summary></entry>
      <entry><id>tag:1</id><title>First</title><link href="https://example.com/a1"/><summary>One</summary></entry>
    </feed>"""
    url = "https://example.com/atom.xml"
    app = _make_app(tmp_path, clock, {url: [FetchResult(200, atom1.encode()), FetchResult(200, atom2.encode())]})
    with TestClient(app) as c:
        c.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD, "name": "Owner"})
        w = c.post("/api/v1/watchers", json={"name": "Atom", "kind": "rss", "config": {"url": url}}, headers=H).json()["watcher"]
        assert c.post(f"/api/v1/watchers/{w['id']}/run", headers=H).json()["mails"] == 0
        assert c.post(f"/api/v1/watchers/{w['id']}/run", headers=H).json()["mails"] == 1
        assert c.get("/api/v1/mails").json()["mails"][0]["subject"] == "Second"

        patched = c.patch(f"/api/v1/watchers/{w['id']}", json={"enabled": False, "priority": "normal"}, headers=H).json()["watcher"]
        assert patched["enabled"] is False and patched["priority"] == "normal"
        assert c.delete(f"/api/v1/watchers/{w['id']}", headers=H).status_code == 200
        assert c.get("/api/v1/watchers").json()["watchers"] == []

