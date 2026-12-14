from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from smartmail.app import create_app
from smartmail.config import Settings

from .conftest import EMAIL, H, PASSWORD, make_key


def test_health_and_csp(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    d = r.json()
    assert d["app"] == "smartmail"
    assert d["ok"] is True
    assert d["ai"] == "off"

    html = client.get("/app/")
    assert html.status_code == 200
    assert "default-src 'self'" in html.headers.get("content-security-policy", "")
    assert html.headers.get("x-content-type-options") == "nosniff"


def test_owner_first_and_registration_closes(client: TestClient) -> None:
    st = client.get("/api/v1/auth/state").json()
    assert st == {"needs_owner": True, "registration_open": True}

    # Short password rejected
    bad = client.post("/api/v1/auth/register", json={"email": EMAIL, "password": "short", "name": "Owner"})
    assert bad.status_code == 400

    # First user becomes owner
    r = client.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD, "name": "Owner"})
    assert r.status_code == 200
    d = r.json()
    assert d["token"].startswith("sms_")
    assert d["user"]["role"] == "owner"
    assert client.cookies.get("sms") == d["token"]

    st2 = client.get("/api/v1/auth/state").json()
    assert st2 == {"needs_owner": False, "registration_open": False}

    # Registration is now closed
    r2 = client.post("/api/v1/auth/register", json={"email": "other@example.com", "password": PASSWORD, "name": "Other"})
    assert r2.status_code == 403


def test_open_registration_separate_mailboxes(tmp_path: Path) -> None:
    app = create_app(Settings(data=tmp_path / "d", registration="open", ai=False, run_background=False))
    with TestClient(app) as c1:
        c2 = TestClient(app)
        r1 = c1.post("/api/v1/auth/register", json={"email": "a@example.com", "password": PASSWORD, "name": "A"})
        r2 = c2.post("/api/v1/auth/register", json={"email": "b@example.com", "password": PASSWORD, "name": "B"})
        assert r1.json()["user"]["role"] == "owner"
        assert r2.json()["user"]["role"] == "member"
        c1.post("/api/v1/mails", json={"subject": "Only for A"}, headers=H)
        assert len(c1.get("/api/v1/mails").json()["mails"]) == 1
        assert len(c2.get("/api/v1/mails").json()["mails"]) == 0


def test_csrf_guard_and_login_rate_limit(owner: TestClient) -> None:
    # Cookie-authenticated write without X-SmartMail: 1 -> 403
    r = owner.patch("/api/v1/auth/me", json={"name": "Nope"})
    assert r.status_code == 403

    # With X-SmartMail: 1 -> 200
    r = owner.patch("/api/v1/auth/me", json={"name": "Renamed"}, headers=H)
    assert r.status_code == 200
    assert r.json()["user"]["name"] == "Renamed"

    # 5 failed logins -> 6th returns 429
    anon = TestClient(owner.app)
    for _ in range(5):
        bad = anon.post("/api/v1/auth/login", json={"email": EMAIL, "password": "wrong-password-1"})
        assert bad.status_code == 401
    throttled = anon.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert throttled.status_code == 429


def test_key_scopes_and_permissions(owner: TestClient) -> None:
    send_tok, _ = make_key(owner, "claude-pc", "send")
    send_tok2, _ = make_key(owner, "other-agent", "send")
    read_tok, _ = make_key(owner, "reader", "read")
    full_tok, _ = make_key(owner, "admin-cli", "full")

    assert send_tok.startswith("smk_")
    assert len(owner.get("/api/v1/keys").json()["keys"]) == 4

    anon = TestClient(owner.app)
    sh = {"Authorization": f"Bearer {send_tok}"}
    sh2 = {"Authorization": f"Bearer {send_tok2}"}
    rh = {"Authorization": f"Bearer {read_tok}"}
    fh = {"Authorization": f"Bearer {full_tok}"}

    # send key CAN send mails (no CSRF header needed with Bearer)
    m1 = anon.post("/api/v1/mails", json={"subject": "Question from agent", "needs_reply": True}, headers=sh)
    assert m1.status_code == 201
    mid1 = m1.json()["mail"]["id"]

    # send key CANNOT list inbox or read mail or read keys
    assert anon.get("/api/v1/mails", headers=sh).status_code == 403
    assert anon.get(f"/api/v1/mails/{mid1}", headers=sh).status_code == 403
    assert anon.get("/api/v1/keys", headers=sh).status_code == 403
    assert anon.patch(f"/api/v1/mails/{mid1}", json={"read": True}, headers=sh).status_code == 403

    # Owner replies -> send key CAN read replies to its own mail
    owner.post(f"/api/v1/mails/{mid1}/reply", json={"text": "Go ahead"}, headers=H)
    reps = anon.get(f"/api/v1/mails/{mid1}/replies", headers=sh)
    assert reps.status_code == 200
    assert len(reps.json()["replies"]) == 1

    # A different send key CANNOT read replies to m1
    assert anon.get(f"/api/v1/mails/{mid1}/replies", headers=sh2).status_code == 403

    # send key CAN ping a heartbeat watcher
    w = owner.post("/api/v1/watchers", json={"name": "HB", "kind": "heartbeat", "config": {"every_s": 60}}, headers=H).json()["watcher"]
    assert anon.post(f"/api/v1/watchers/{w['id']}/ping", json={"note": "alive"}, headers=sh).status_code == 200

    # read key CAN read inbox & replies, CANNOT write anything
    assert anon.get("/api/v1/mails", headers=rh).status_code == 200
    assert anon.get(f"/api/v1/mails/{mid1}/replies", headers=rh).status_code == 200
    assert anon.post("/api/v1/mails", json={"subject": "Blocked"}, headers=rh).status_code == 403
    assert anon.patch(f"/api/v1/mails/{mid1}", json={"starred": True}, headers=rh).status_code == 403
    assert anon.delete(f"/api/v1/mails/{mid1}", headers=rh).status_code == 403

    # full key can do everything
    assert anon.patch(f"/api/v1/mails/{mid1}", json={"starred": True}, headers=fh).status_code == 200
    assert anon.get("/api/v1/mails", headers=fh).status_code == 200


def test_password_change_and_logout_all(owner: TestClient) -> None:
    full_tok, key_info = make_key(owner, "cli", "full")
    second = TestClient(owner.app)
    login_r = second.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD, "device": "Android · S23"})
    assert login_r.status_code == 200
    second_tok = login_r.json()["token"]

    # Change password -> voids other sessions (second), keeps current (owner)
    r = owner.post("/api/v1/auth/password", json={"current": PASSWORD, "new": "new-secure-password-2"}, headers=H)
    assert r.status_code == 200
    assert owner.get("/api/v1/auth/me").status_code == 200
    assert second.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {second_tok}"}).status_code == 401

    # API key still works until logout-all
    assert second.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {full_tok}"}).status_code == 200

    # logout-all voids sessions AND keys
    lo = owner.post("/api/v1/auth/logout-all", headers=H)
    assert lo.status_code == 200
    assert owner.get("/api/v1/auth/me").status_code == 401
    assert second.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {full_tok}"}).status_code == 401
    _ = key_info
