from __future__ import annotations

import base64

from fastapi.testclient import TestClient

from smartmail.db import iso
from smartmail.demo import make_png

from .conftest import Clock, H, make_key


def test_create_plain_send_threads_and_dedupe(owner: TestClient, clock: Clock) -> None:
    send_tok, _ = make_key(owner, "cron", "send")
    sh = {"Authorization": f"Bearer {send_tok}"}

    # Plain send text/plain
    r = owner.post(
        "/api/v1/send?subject=Backup%20done&priority=low&sender=Nightly%20backup&labels=backups,daily",
        content=b"Backup finished, 12 GB",
        headers={**sh, "Content-Type": "text/plain"},
    )
    assert r.status_code == 200
    assert r.json()["deduped"] is False
    mid_plain = r.json()["id"]

    # Plain send form-urlencoded
    r_form = owner.post(
        "/api/v1/send?subject=Form%20job&dedupe=job-1",
        content=b"body=First+run+output",
        headers={**sh, "Content-Type": "application/x-www-form-urlencoded"},
    )
    assert r_form.status_code == 200
    assert r_form.json()["deduped"] is False

    # Dedupe folds within 24h, bumps count and clears read_at
    mid_form = r_form.json()["id"]
    owner.patch(f"/api/v1/mails/{mid_form}", json={"read": True}, headers=H)
    assert owner.get(f"/api/v1/mails/{mid_form}").json()["mail"]["read_at"] is not None

    r_fold = owner.post(
        "/api/v1/mails",
        json={"subject": "Form job (retry)", "body": "Second run", "priority": "high", "dedupe": "job-1"},
        headers=sh,
    )
    assert r_fold.status_code == 200
    d_fold = r_fold.json()
    assert d_fold["deduped"] is True
    assert d_fold["mail"]["id"] == mid_form
    assert d_fold["mail"]["count"] == 2
    assert d_fold["mail"]["read_at"] is None
    assert d_fold["mail"]["priority"] == "high"

    # After 24h, same dedupe key creates a new mail
    clock.advance(86401)
    r_new = owner.post("/api/v1/mails", json={"subject": "Next day job", "dedupe": "job-1"}, headers=sh)
    assert r_new.status_code == 201
    assert r_new.json()["mail"]["id"] != mid_form

    # Threads: same thread key shares thread_id; GET does not mark read
    t1 = owner.post("/api/v1/mails", json={"subject": "Deploy start", "thread": "deploy-9"}, headers=sh).json()["mail"]
    t2 = owner.post("/api/v1/mails", json={"subject": "Deploy done", "thread": "deploy-9"}, headers=sh).json()["mail"]
    assert t1["thread_id"] == t2["thread_id"]
    got = owner.get(f"/api/v1/mails/{t2['id']}").json()
    assert got["mail"]["read_at"] is None
    assert [m["id"] for m in got["thread"]] == [t1["id"], t2["id"]]
    assert owner.get(f"/api/v1/mails/{mid_plain}").json()["mail"]["labels"] == ["backups", "daily"]


def test_views_counts_fts_bulk_and_trash(owner: TestClient, clock: Clock) -> None:
    m_urg = owner.post("/api/v1/mails", json={"subject": "Disk full on media", "body": "Partition /srv is at 99%", "priority": "urgent", "labels": ["ops"]}, headers=H).json()["mail"]
    m_need = owner.post("/api/v1/mails", json={"subject": "Approve release?", "body": "Version 1.2 ready", "priority": "normal", "needs_reply": True, "labels": ["builds"]}, headers=H).json()["mail"]
    m_low = owner.post("/api/v1/mails", json={"subject": "Weekly digest note", "body": "Everything nominal", "priority": "low", "labels": ["ops"]}, headers=H).json()["mail"]
    m_snz = owner.post("/api/v1/mails", json={"subject": "Read later", "body": "Article link", "priority": "low"}, headers=H).json()["mail"]

    # Snooze one into the future, star one
    owner.patch(f"/api/v1/mails/{m_snz['id']}", json={"snoozed_until": iso(clock() + 7200)}, headers=H)
    owner.patch(f"/api/v1/mails/{m_low['id']}", json={"starred": True}, headers=H)

    inbox = owner.get("/api/v1/mails?view=inbox").json()
    assert inbox["counts"] == {"inbox": 3, "unread": 3, "needs": 2, "starred": 1, "snoozed": 1, "mailboxes": {}}
    assert {m["id"] for m in inbox["mails"]} == {m_urg["id"], m_need["id"], m_low["id"]}

    needs = owner.get("/api/v1/mails?view=needs").json()
    assert {m["id"] for m in needs["mails"]} == {m_urg["id"], m_need["id"]}

    snoozed = owner.get("/api/v1/mails?view=snoozed").json()
    assert [m["id"] for m in snoozed["mails"]] == [m_snz["id"]]

    # FTS5 search
    found = owner.get("/api/v1/mails?view=all&q=partition").json()["mails"]
    assert [m["id"] for m in found] == [m_urg["id"]]

    # Filter by label & priority
    ops = owner.get("/api/v1/mails?view=inbox&label=ops&priority=urgent").json()["mails"]
    assert [m["id"] for m in ops] == [m_urg["id"]]

    # Labels endpoint
    lbls = {x["name"]: x for x in owner.get("/api/v1/labels").json()["labels"]}
    assert lbls["ops"]["count"] == 2
    assert lbls["ops"]["unread"] == 2

    # Bulk read & archive
    b = owner.post("/api/v1/mails/bulk", json={"ids": [m_urg["id"], m_low["id"]], "action": "read"}, headers=H)
    assert b.status_code == 200 and b.json()["changed"] == 2
    # Urgent is now read -> drops out of `needs`
    assert [m["id"] for m in owner.get("/api/v1/mails?view=needs").json()["mails"]] == [m_need["id"]]

    owner.post("/api/v1/mails/bulk", json={"ids": [m_low["id"]], "action": "archive"}, headers=H)
    assert [m["id"] for m in owner.get("/api/v1/mails?view=archive").json()["mails"]] == [m_low["id"]]

    # Trash, restore, delete forever (refused unless in trash first)
    assert owner.delete(f"/api/v1/mails/{m_urg['id']}?forever=1", headers=H).status_code == 400
    assert owner.delete(f"/api/v1/mails/{m_urg['id']}", headers=H).status_code == 200
    assert [m["id"] for m in owner.get("/api/v1/mails?view=trash").json()["mails"]] == [m_urg["id"]]
    restored = owner.post(f"/api/v1/mails/{m_urg['id']}/restore", headers=H)
    assert restored.status_code == 200 and restored.json()["mail"]["trashed_at"] is None

    owner.delete(f"/api/v1/mails/{m_urg['id']}", headers=H)
    assert owner.delete(f"/api/v1/mails/{m_urg['id']}?forever=1", headers=H).status_code == 200
    assert owner.get(f"/api/v1/mails/{m_urg['id']}").status_code == 404


def test_attachments_base64_multipart_and_limits(owner: TestClient) -> None:
    png_bytes = make_png(16, 16)
    html_bytes = b"<html><script>alert(1)</script></html>"
    r = owner.post("/api/v1/mails", json={
        "subject": "With files",
        "attachments": [
            {"name": "../../evil/pic.png", "type": "image/png", "data_base64": base64.b64encode(png_bytes).decode()},
            {"name": "page.html", "type": "text/html", "data_base64": base64.b64encode(html_bytes).decode()},
            {"name": "spoof.png", "type": "image/png", "data_base64": base64.b64encode(b"not a png").decode()},
        ],
    }, headers=H)
    assert r.status_code == 201
    mail = r.json()["mail"]
    atts = mail["attachments"]
    assert len(atts) == 3
    # Sanitized filename, stored on disk by id only
    assert atts[0]["name"] == "pic.png"
    files_dir = owner.app.state.store.files
    assert (files_dir / str(atts[0]["id"])).is_file()
    assert not (files_dir / "pic.png").exists()

    # Valid PNG served with real type + nosniff
    r_png = owner.get(f"/api/v1/attachments/{atts[0]['id']}")
    assert r_png.status_code == 200
    assert r_png.headers["content-type"] == "image/png"
    assert r_png.headers["x-content-type-options"] == "nosniff"
    assert r_png.content == png_bytes

    # HTML served as octet-stream attachment
    r_html = owner.get(f"/api/v1/attachments/{atts[1]['id']}")
    assert r_html.status_code == 200
    assert r_html.headers["content-type"] == "application/octet-stream"
    assert "attachment" in r_html.headers["content-disposition"]

    # Spoofed PNG (bad magic bytes) served as octet-stream attachment
    r_spoof = owner.get(f"/api/v1/attachments/{atts[2]['id']}")
    assert r_spoof.headers["content-type"] == "application/octet-stream"
    assert "attachment" in r_spoof.headers["content-disposition"]

    # Multipart upload
    r_up = owner.post(
        f"/api/v1/mails/{mail['id']}/attachments",
        files={"file": ("run.log", b"line1\nline2\n", "text/plain")},
        headers=H,
    )
    assert r_up.status_code == 200
    assert len(r_up.json()["mail"]["attachments"]) == 4

    # Enforce size limit (shrink max_file on store for fast test)
    owner.app.state.store.max_file = 100
    r_big = owner.post(
        f"/api/v1/mails/{mail['id']}/attachments",
        files={"file": ("big.txt", b"x" * 150, "text/plain")},
        headers=H,
    )
    assert r_big.status_code == 413


def test_senders_settings_and_auto_archive(owner: TestClient, clock: Clock) -> None:
    # Settings GET/PATCH
    s0 = owner.get("/api/v1/settings").json()
    assert s0["default_notify"] == "high"
    assert s0["auto_archive_low_days"] == 7

    s1 = owner.patch("/api/v1/settings", json={"quiet_hours": {"on": True, "from": "22:30", "to": "07:00"}, "auto_archive_low_days": 3}, headers=H).json()
    assert s1["quiet_hours"] == {"on": True, "from": "22:30", "to": "07:00"}
    assert s1["auto_archive_low_days"] == 3

    # Muted sender goes straight to archive
    owner.post("/api/v1/mails", json={"subject": "First", "sender": "NoisyBot", "priority": "low"}, headers=H)
    senders = owner.get("/api/v1/senders").json()["senders"]
    noisy = next(x for x in senders if x["name"] == "NoisyBot")
    ps = owner.patch(f"/api/v1/senders/{noisy['id']}", json={"muted": True, "emoji": "🔇"}, headers=H).json()["sender"]
    assert ps["muted"] is True and ps["emoji"] == "🔇"

    m_muted = owner.post("/api/v1/mails", json={"subject": "Second", "sender": "NoisyBot"}, headers=H).json()["mail"]
    assert m_muted["archived"] is True

    # Auto-archive read low-priority mail older than 3 days
    m_old = owner.post("/api/v1/mails", json={"subject": "Old FYI", "sender": "QuietBot", "priority": "low"}, headers=H).json()["mail"]
    owner.patch(f"/api/v1/mails/{m_old['id']}", json={"read": True}, headers=H)
    clock.advance(4 * 86400)
    archived_n = owner.app.state.store.auto_archive()
    assert archived_n == 1
    assert owner.get(f"/api/v1/mails/{m_old['id']}").json()["mail"]["archived"] is True
