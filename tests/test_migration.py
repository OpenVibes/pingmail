"""A database made by Ping Mail 0.2.0 (tests/fixtures/v1.sqlite) upgrades in place to the 0.3.0 schema."""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from smartmail.app import create_app
from smartmail.auth import _h
from smartmail.config import Settings
from smartmail.db import DB

from .conftest import EMAIL, H, PASSWORD

FIXTURE = Path(__file__).parent / "fixtures" / "v1.sqlite"
OLD_KEY = "smk_old-agent-key-for-the-migration-test"


def test_v1_database_upgrades_in_place(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    db_file = data / "smartmail.sqlite"
    shutil.copy(FIXTURE, db_file)
    with sqlite3.connect(db_file) as c:
        assert c.execute("SELECT version FROM schema_version").fetchone()[0] == 1
        assert "mailbox" not in {r[1] for r in c.execute("PRAGMA table_info(threads)")}
        c.execute("UPDATE tokens SET hash=? WHERE kind='key' AND name='old-agent'", (_h(OLD_KEY),))

    app = create_app(Settings(data=data, ai=False, run_background=False))
    with TestClient(app) as cl:
        assert cl.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
        mails = cl.get("/api/v1/mails?view=all").json()["mails"]
        assert sorted(m["subject"] for m in mails) == ["Backup ok", "Deploy now?", "Deployed", "Re: Deploy now?"]
        assert all(m["mailbox"] is None and m["to_mailbox"] is None for m in mails)
        reply = next(m for m in mails if m["from"]["kind"] == "user")
        assert reply["reply_to"] is not None and reply["choice"] == "Yes"

        # the old send key keeps working, and may answer in the thread it started before the upgrade
        ok = {"Authorization": f"Bearer {OLD_KEY}"}
        first = next(m for m in mails if m["subject"] == "Deploy now?")
        assert [r["choice"] for r in cl.get(f"/api/v1/mails/{first['id']}/replies", headers=ok).json()["replies"]] == ["Yes"]
        r = cl.post("/api/v1/mails", json={"subject": "Follow-up", "reply_to": reply["id"]}, headers=ok)
        assert r.status_code == 201 and r.json()["mail"]["thread_id"] == first["thread_id"]
        assert cl.put("/api/v1/mailboxes/old-agent", json={}, headers=ok).status_code == 201
        assert cl.post("/api/v1/mailboxes/old-agent/mails", json={"subject": "Hello"}, headers=H).status_code == 201

    with sqlite3.connect(db_file) as c:
        assert c.execute("SELECT version FROM schema_version").fetchone()[0] == 2
    DB(db_file)   # opening an upgraded database again changes nothing
    with sqlite3.connect(db_file) as c:
        assert c.execute("SELECT version FROM schema_version").fetchone()[0] == 2
        assert c.execute("SELECT COUNT(*) FROM mailboxes").fetchone()[0] == 1
