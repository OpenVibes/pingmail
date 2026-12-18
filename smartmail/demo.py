"""`smartmail demo`: a throwaway server on 127.0.0.1 with realistic made-up mail and watchers."""

from __future__ import annotations

import asyncio
import base64
import os
import shutil
import signal
import struct
import sys
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any

import anyio

from .app import create_app
from .config import Settings
from .db import jdump
from .deps import Actor

EMAIL, PASSWORD = "demo@example.com", "demo-password-1"


def make_png(w: int = 96, h: int = 64) -> bytes:
    """Create a small valid RGB PNG image (a simple warm gradient chart) using stdlib only."""
    rows = []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            # Clean chart-like bar/background graphic
            in_bar = (14 <= x <= 26 and y >= 26) or (34 <= x <= 46 and y >= 16) or (54 <= x <= 66 and y >= 34) or (74 <= x <= 86 and y >= 12)
            if in_bar and y < h - 8:
                row.extend((52, 120, 246))
            elif y == h - 8 and 8 <= x <= w - 8:
                row.extend((180, 188, 200))
            else:
                row.extend((246, 248, 252))
        rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"".join(rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


TICK_POOL = [
    ("Claude · notes-app", "agent", "normal", ["builds"], "Unit tests passed after refactor",
     "Ran the full suite (`pytest -q`): **84 passed** in 3.2s. Ready for review whenever you are."),
    ("Nightly backup", "app", "low", ["backups"], "Incremental snapshot uploaded",
     "Uploaded 412 MB of changed blocks to offsite storage in 18s. All checksums verified."),
    ("Release watcher", "watcher", "low", ["releases"], "caddyserver/caddy v2.10.1",
     "Bugfix release addressing HTTP/3 connection reuse and TLS handshake timeouts."),
    ("Codex · video-job", "agent", "high", ["media"], "Transcode queue reached 100%",
     "All 4 clips finished encoding to H.265. Total size dropped from 6.4 GB to 1.9 GB."),
    ("Uptime", "watcher", "normal", ["uptime"], "Latency spike cleared on media box",
     "Response time returned to 24 ms after a brief 1.9 s spike during disk scrub."),
]


async def tick_loop(app: Any, every_s: int) -> None:
    """Adds a fresh demo mail every `every_s` seconds so live SSE and feed updates can be seen."""
    i = 0
    while True:
        await asyncio.sleep(every_s)
        try:
            u = await anyio.to_thread.run_sync(lambda: app.state.auth.find_user(EMAIL))
            if not u:
                continue
            sender, kind, prio, labels, subj, body = TICK_POOL[i % len(TICK_POOL)]
            i += 1
            actor = Actor(sender, "watcher" if kind == "watcher" else "api")
            await anyio.to_thread.run_sync(
                app.state.store.create_mail,
                u["id"],
                {"subject": f"{subj} (#{i})", "body": body, "priority": prio, "sender": sender,
                 "kind": kind, "labels": labels},
                actor,
            )
        except Exception:  # noqa: BLE001
            pass


def seed(app: Any) -> str:
    """Populate the demo account with ~30 mails, threads, replies, choices, dedupe, attachments and 4 watchers."""
    auth = app.state.auth
    store = app.state.store
    watchers = app.state.watchers
    db = app.state.db

    user = auth.register(EMAIL, PASSWORD, "Demo User")
    uid = user["id"]
    demo_key, key_row = auth.issue(uid, "key", "claude-pc", "send")
    auth.issue(uid, "key", "phone-reader", "read")
    agent_actor = Actor("claude-pc", "api", key_row["id"], key_row["name"])
    app_actor = Actor("server-cron", "api")
    watcher_actor = Actor("Watcher", "watcher")
    web_actor = Actor("Demo User", "web")

    now = time.time()
    H = 3600.0
    D = 86400.0

    def send(hours_ago: float, actor: Actor, **kw: Any) -> dict[str, Any]:
        res = store.create_mail(uid, kw, actor, at=now - hours_ago * H)
        return res["mail"]

    # 1. Urgent needs-reply with choices
    m_delete = send(
        0.2, agent_actor,
        sender="Claude · notes-app", kind="agent", priority="urgent",
        subject="Need your OK to delete 3 old release builds",
        body=(
            "Disk usage on `/srv/builds` just crossed **92%**.\n\n"
            "I can remove three superseded builds from last month to reclaim **2.4 GB**:\n"
            "- `notes-app-0.8.1.tar.gz` (820 MB)\n"
            "- `notes-app-0.8.2.tar.gz` (790 MB)\n"
            "- `notes-app-0.8.3.tar.gz` (810 MB)\n\n"
            "Waiting on your answer before touching anything."
        ),
        needs_reply=True, choices=["Delete them", "Keep them", "Keep latest only"],
        labels=["builds", "agents"],
        links=[{"label": "Inspect build directory", "url": "http://100.64.0.1:8780/app/"}],
        source={"app": "claude-code", "ref": "session-4091"},
    )
    db.x("UPDATE mails SET ai=? WHERE id=?", (
        jdump({"summary": "Asks to delete 3 old release builds to free 2.4 GB on /srv/builds.",
               "labels": ["builds"], "priority": "high"}), m_delete["id"],
    ))

    # 2. High needs-reply (open-ended question)
    send(
        0.6, agent_actor,
        sender="Codex · video-job", kind="agent", priority="high",
        subject="Which audio track should I keep for family-trip-2026.mkv?",
        body=(
            "The source recording has two audio streams:\n"
            "1. **Track 0**: Stereo AAC 192 kbps (camera mic)\n"
            "2. **Track 1**: Mono WAV 48 kHz (external lavalier)\n\n"
            "Should I keep Track 1 only, or mux both tracks into the final export?"
        ),
        needs_reply=True, labels=["media", "agents"],
        source={"app": "codex", "ref": "job-882"},
    )

    # 3. High needs-reply (third waiting question)
    send(
        1.1, agent_actor,
        sender="Claude · notes-app", kind="agent", priority="high",
        subject="Deploy v0.9.0 to production now or wait until morning?",
        body="All 128 integration tests passed and staging looks healthy. Ready to roll out whenever you say go.",
        needs_reply=True, choices=["Deploy now", "Wait until morning"],
        labels=["builds", "agents"],
    )

    # 4. Urgent deduped mail with count=6
    for k in range(6):
        send(
            0.35 + (5 - k) * 0.12, watcher_actor,
            sender="Uptime", kind="watcher", priority="urgent",
            subject="Media server is down",
            body=(
                f"Health check failed **{k + 1} times** against `http://100.64.0.1:8096/health`.\n\n"
                "Last error: `Connection refused (errno 111)`."
            ),
            dedupe="demo-uptime-media",
            labels=["uptime"],
            links=[{"label": "Open media server", "url": "http://100.64.0.1:8096/"}],
        )

    # 5. Mail with PNG + text log attachments
    png_b64 = base64.b64encode(make_png()).decode("ascii")
    log_text = (
        "[02:14:01] Starting nightly transcode job #441\n"
        "[02:14:03] Probing 4 input files (total 6.42 GB)\n"
        "[02:18:47] Encoded clip_01.mp4 -> 420 MB (4.1x realtime)\n"
        "[02:23:12] Encoded clip_02.mp4 -> 510 MB (3.9x realtime)\n"
        "[02:27:55] Encoded clip_03.mp4 -> 480 MB (4.2x realtime)\n"
        "[02:31:19] Encoded clip_04.mp4 -> 490 MB (4.0x realtime)\n"
        "[02:31:20] Done. Checksums written to manifest.sha256.\n"
    )
    log_b64 = base64.b64encode(log_text.encode("utf-8")).decode("ascii")
    m_att = send(
        1.8, agent_actor,
        sender="Codex · video-job", kind="agent", priority="normal",
        subject="Batch transcode finished with throughput chart",
        body=(
            "Finished encoding 4 clips from the weekend folder.\n\n"
            "- Input size: **6.42 GB**\n"
            "- Output size: **1.90 GB** (70% smaller)\n"
            "- Average speed: **4.05x realtime**\n\n"
            "Attached the throughput bar chart and the full run log."
        ),
        labels=["media", "agents"],
        attachments=[
            {"name": "throughput.png", "type": "image/png", "data_base64": png_b64},
            {"name": "transcode.log", "type": "text/plain", "data_base64": log_b64},
        ],
    )
    db.x("UPDATE mails SET ai=? WHERE id=?", (
        jdump({"summary": "Transcoded 4 clips from 6.42 GB down to 1.90 GB at 4.05x realtime.",
               "labels": ["media"], "priority": "normal"}), m_att["id"],
    ))

    # 6. Thread 1 with reply
    m_t1_a = send(
        5.5, agent_actor,
        sender="Claude · notes-app", kind="agent", priority="high",
        thread="notes-sqlite-fts",
        subject="Switch notes search to SQLite FTS5?",
        body="Current `LIKE` search takes ~420 ms on 12k notes. Switching to FTS5 with triggers brings it under 5 ms. Proceed?",
        needs_reply=True, choices=["Yes, migrate to FTS5", "Keep LIKE for now"],
        labels=["builds", "agents"],
    )
    store.reply(uid, m_t1_a["id"], "Sounds great, go ahead and add a migration test too.", "Yes, migrate to FTS5", web_actor)
    send(
        3.2, agent_actor,
        sender="Claude · notes-app", kind="agent", priority="normal",
        thread="notes-sqlite-fts",
        subject="Re: Switch notes search to SQLite FTS5?",
        body="Done! Added the `notes_fts` virtual table, sync triggers, and 6 migration tests. Median search is now **3.4 ms**.",
        labels=["builds", "agents"],
    )

    # 7. Thread 2 with reply
    m_t2_a = send(
        9.0, app_actor,
        sender="Nightly backup", kind="app", priority="high",
        thread="backup-retention",
        subject="Backup bucket reached 80% quota",
        body="Remote bucket `offsite-backups` is at 160 GB / 200 GB. Should retention trim monthly snapshots older than 6 months?",
        needs_reply=True, labels=["backups"],
    )
    store.reply(uid, m_t2_a["id"], "Yes, keep 6 monthly snapshots and prune older ones.", None, web_actor)
    send(
        7.5, app_actor,
        sender="Nightly backup", kind="app", priority="low",
        thread="backup-retention",
        subject="Re: Backup bucket reached 80% quota",
        body="Pruned 4 snapshots older than 6 months. Bucket usage is now **118 GB / 200 GB (59%)**.",
        labels=["backups"],
    )

    # 8..22. Additional inbox mails across priorities, senders, labels (some read, some starred)
    inbox_items = [
        (2.4, watcher_actor, "Release watcher", "watcher", "normal", ["releases"],
         "fastapi/fastapi 0.116.0", "Released with improved lifespan error reporting and faster response validation.",
         [{"label": "View release", "url": "https://github.com/fastapi/fastapi/releases"}], False, True),
        (3.8, watcher_actor, "Hacker News: self-hosted", "watcher", "low", ["news"],
         "Show HN: Lightweight SQLite-backed home server dashboard",
         "Single-binary status monitor with zero external dependencies and WAL-mode history.",
         [{"label": "Open thread", "url": "https://example.com/hn/1"}], False, False),
        (4.5, app_actor, "Nightly backup", "app", "low", ["backups"],
         "Nightly backup complete · 12.4 GB",
         "Encrypted snapshot of `/data` and `/srv/notes` finished in 2m 14s. Verification passed.",
         [], True, False),
        (6.0, agent_actor, "Gemini · research", "agent", "normal", ["agents", "news"],
         "Summary of 4 local LLM quantization benchmarks",
         "Compared Q4_K_M vs Q5_K_M on a 3B model for JSON triage: Q4_K_M runs 28% faster with 99.1% schema validity and uses 2.1 GB RAM.",
         [], False, True),
        (8.2, watcher_actor, "Release watcher", "watcher", "low", ["releases"],
         "tailscale/tailscale v1.82.0", "Includes lower idle CPU usage on Linux hosts and updated MagicDNS caching.",
         [{"label": "View release", "url": "https://github.com/tailscale/tailscale/releases"}], True, False),
        (10.5, watcher_actor, "Uptime", "watcher", "normal", ["uptime"],
         "Home Wiki is back", "http://100.64.0.1:8085/ answered HTTP 200 after 4 minutes of downtime.",
         [{"label": "Open", "url": "http://100.64.0.1:8085/"}], True, False),
        (12.0, app_actor, "Home server", "app", "high", ["uptime"],
         "SMART self-test warning on /dev/sdb",
         "Drive `/dev/sdb` logged **2 reallocated sectors** during the weekly short SMART test. Worth keeping an eye on.",
         [], False, True),
        (14.0, watcher_actor, "Hacker News: self-hosted", "watcher", "low", ["news"],
         "Running WireGuard + Tailscale side by side on a home lab",
         "Notes on split DNS, firewall rules, and keeping internal services off the LAN.",
         [{"label": "Open", "url": "https://example.com/hn/2"}], True, False),
        (16.5, agent_actor, "Claude · notes-app", "agent", "normal", ["builds"],
         "CI build #214 green on main",
         "Lint, typecheck, and 128 tests passed in 41s. Artifact published to local registry.",
         [], True, False),
        (19.0, app_actor, "Ping Mail", "system", "low", ["digest"],
         "Daily digest · yesterday (5 unread)",
         "Yesterday's unread updates:\n\n- **Nightly backup**: Snapshot completed cleanly (12.1 GB).\n- **Release watcher**: 2 minor releases (sqlite-vec, uvicorn).\n- **Hacker News: self-hosted**: 2 homelab articles matched your filter.",
         [], False, False),
        (22.0, watcher_actor, "Release watcher", "watcher", "low", ["releases"],
         "encode/uvicorn 0.34.0", "Adds graceful shutdown timeout improvements and Python 3.13 tweaks.",
         [{"label": "View release", "url": "https://github.com/encode/uvicorn/releases"}], True, False),
        (25.0, app_actor, "Home server", "app", "normal", ["uptime"],
         "Weekly Docker image prune freed 4.8 GB",
         "Removed 11 dangling layers and 3 unused build cache volumes.",
         [], True, False),
        (28.0, agent_actor, "Codex · video-job", "agent", "low", ["media"],
         "Subtitle sync completed for 3 episodes",
         "Aligned `.srt` files using audio energy peaks (average offset -140 ms).",
         [], True, False),
        (31.0, watcher_actor, "Hacker News: self-hosted", "watcher", "low", ["news"],
         "Why we replaced Redis with SQLite for small queues",
         "Benchmarks showing sub-millisecond writes with WAL mode and zero extra containers to maintain.",
         [{"label": "Open", "url": "https://example.com/hn/3"}], False, False),
    ]
    for hrs, act, snd, knd, pr, lbls, subj, body, lnks, is_read, is_star in inbox_items:
        m = store.create_mail(
            uid,
            {"subject": subj, "body": body, "priority": pr, "sender": snd, "kind": knd if knd != "system" else "app",
             "labels": lbls, "links": lnks},
            act, at=now - hrs * H, system=(knd == "system"),
        )["mail"]
        if is_read or is_star:
            store.patch(uid, m["id"], {"read": is_read, "starred": is_star}, web_actor)

    # 23. Snoozed mail (future snoozed_until)
    m_snoozed = send(
        4.0, agent_actor,
        sender="Gemini · research", kind="agent", priority="normal",
        subject="Quarterly server upgrade notes & RAM prices",
        body="Compiled current ECC DDR5 prices and low-power mini-PC options for Q1. Snoozed for weekend reading.",
        labels=["news"],
    )
    store.patch(uid, m_snoozed["id"], {"snoozed_until": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + 18 * H))}, web_actor)

    # 24..27. Archived mails (4)
    archived_items = [
        (36.0, app_actor, "Nightly backup", "app", "low", ["backups"], "Backup verified · 2 days ago", "All 142,810 files verified OK."),
        (48.0, agent_actor, "Claude · notes-app", "agent", "normal", ["builds"], "Merged PR #87: keyboard shortcuts", "Added j/k navigation and e to archive."),
        (60.0, watcher_actor, "Uptime", "watcher", "normal", ["uptime"], "Router reboot completed", "Internet link restored after firmware update."),
        (72.0, watcher_actor, "Release watcher", "watcher", "low", ["releases"], "astral-sh/uv 0.6.4", "Faster lockfile resolution on Linux."),
    ]
    for hrs, act, snd, knd, pr, lbls, subj, body in archived_items:
        m = send(hrs, act, sender=snd, kind=knd, priority=pr, labels=lbls, subject=subj, body=body)
        store.patch(uid, m["id"], {"read": True, "archived": True}, web_actor)

    # 28. Trashed mail (1)
    m_trash = send(
        15.0, watcher_actor,
        sender="Hacker News: self-hosted", kind="watcher", priority="low",
        subject="Old test alert (safe to delete)",
        body="This was a test message from setting up the RSS filter.",
        labels=["news"],
    )
    store.trash(uid, m_trash["id"], web_actor)

    seed_mailboxes(store, auth, uid, now, web_actor)

    # Four watchers (rss, http, github, heartbeat) with realistic state
    w1 = watchers.create(uid, {
        "name": "Hacker News: self-hosted", "kind": "rss",
        "config": {"url": "https://example.com/hn.xml", "match": "self-hosted|homelab|sqlite"},
        "interval_s": 1800, "priority": "low", "labels": ["news"],
    }, web_actor)
    w2 = watchers.create(uid, {
        "name": "Uptime · Media server", "kind": "http",
        "config": {"url": "http://100.64.0.1:8096/health", "expect": "200-399"},
        "interval_s": 300, "priority": "urgent", "labels": ["uptime"],
    }, web_actor)
    w3 = watchers.create(uid, {
        "name": "Release watcher · FastAPI", "kind": "github",
        "config": {"repo": "fastapi/fastapi"},
        "interval_s": 3600, "priority": "low", "labels": ["releases"],
    }, web_actor)
    w4 = watchers.create(uid, {
        "name": "Nightly backup heartbeat", "kind": "heartbeat",
        "config": {"every_s": 86400, "grace_s": 3600},
        "interval_s": 1800, "priority": "high", "labels": ["backups"],
    }, web_actor)

    db.x("UPDATE watchers SET last_run_at=?, last_ok=1, found=14, next_run_at=? WHERE id=?", (now - 600, now + 1200, w1["id"]))
    db.x("UPDATE watchers SET last_run_at=?, last_ok=0, last_error='Connection refused', fails=6, found=1, next_run_at=? WHERE id=?",
         (now - 90, now + 210, w2["id"]))
    db.x("UPDATE watchers SET last_run_at=?, last_ok=1, found=5, next_run_at=? WHERE id=?", (now - 1400, now + 2200, w3["id"]))
    db.x("UPDATE watchers SET last_run_at=?, last_ok=1, last_note='12.4 GB uploaded in 2m14s', found=0, next_run_at=? WHERE id=?",
         (now - 4.5 * H, now + 19.5 * H, w4["id"]))

    # Give senders nice emojis
    emojis = {
        "Claude · notes-app": "🤖",
        "Codex · video-job": "🎬",
        "Gemini · research": "✨",
        "Nightly backup": "💾",
        "Release watcher": "📦",
        "Uptime": "📡",
        "Hacker News: self-hosted": "📰",
        "Home server": "🖥️",
        "Ping Mail": "📬",
        "Garden Helper": "🌱",
        "Recipe Box": "🍲",
    }
    for sname, em in emojis.items():
        db.x("UPDATE senders SET emoji=? WHERE user_id=? AND name=?", (em, uid, sname))

    # Refresh counts in DB cleanly
    _ = D
    return demo_key


def seed_mailboxes(store: Any, auth: Any, uid: int, now: float, you: Actor) -> None:
    """Two agent mailboxes read by a made-up "pingbuddy" key, each with a thread you started and the agent answered."""
    _, key = auth.issue(uid, "key", "pingbuddy", "send")
    agent = Actor("pingbuddy", "api", key["id"], key["name"], "send")
    boxes = store.boxes
    boxes.put(uid, "garden", {"display": "Garden Helper", "description": "Balcony plants and the herb box"}, agent)
    boxes.put(uid, "recipes", {"display": "Recipe Box", "description": "Weeknight dinners from what's in the pantry"}, agent)

    def answer(hours_ago: float, sender: str, to: dict[str, Any], body: str) -> dict[str, Any]:
        return store.create_mail(uid, {"subject": f"Re: {to['subject']}", "body": body, "sender": sender,
                                       "priority": "normal", "reply_to": to["id"]}, agent, at=now - hours_ago * 3600)["mail"]

    tomato = boxes.write(uid, "garden", {
        "subject": "Tomato leaves turning yellow",
        "body": "The lower leaves on the balcony tomatoes are going yellow from the edges. I water every morning and "
                "the pots get about 5 hours of sun. What should I change?",
    }, you, at=now - 26 * 3600)
    boxes.inbox(uid, "garden", 0)
    m = answer(25.5, "Garden Helper", tomato,
               "Yellowing that starts at the **bottom** with daily watering usually means the roots stay too wet.\n\n"
               "1. Water only when the top 2 cm of soil is dry (about every 2–3 days now).\n"
               "2. Pull off the yellow leaves so the plant stops feeding them.\n"
               "3. Give a half-strength tomato feed once a week from the first flowers.\n\n"
               "If new leaves at the top turn yellow too, send me a photo.")
    store.patch(uid, m["id"], {"read": True}, you)
    boxes.write(uid, "garden", {"subject": "", "thread_id": tomato["thread_id"],
                                "body": "Thanks! Skipping water until the weekend."}, you, at=now - 25 * 3600)
    boxes.inbox(uid, "garden", 0)
    boxes.write(uid, "garden", {
        "subject": "When should I plant garlic?",
        "body": "I have a spare 40 cm planter. Is it too late in the year for garlic?",
    }, you, at=now - 0.5 * 3600)

    pantry = "red lentils\nbasmati rice\nonions\ntomatoes (tin)\ncoconut milk\nspinach (frozen)\ncumin, turmeric, chilli\n"
    dinner = boxes.write(uid, "recipes", {
        "subject": "Dinner for four from the pantry?",
        "body": "Friends are coming at 7. Something warm, no meat, under an hour. My pantry list is attached.",
        "attachments": [{"name": "pantry.txt", "type": "text/plain",
                         "data_base64": base64.b64encode(pantry.encode("utf-8")).decode("ascii")}],
    }, you, at=now - 2.2 * 3600)
    boxes.inbox(uid, "recipes", 0)
    answer(1.9, "Recipe Box", dinner,
           "**Coconut dal with spinach** fits everything you have, takes 40 minutes and serves four.\n\n"
           "- Fry 2 onions with cumin, turmeric and chilli.\n"
           "- Add 300 g red lentils, the tin of tomatoes and 900 ml water; simmer 20 min.\n"
           "- Stir in the coconut milk and the spinach for the last 5 min.\n\n"
           "Start the rice when the lentils go in. Want a quick dessert too?")


def run_demo(port: int = 8771) -> int:
    import uvicorn

    tick_raw = os.environ.get("SMARTMAIL_DEMO_TICK", "45")
    try:
        tick_s = max(0, int(tick_raw))
    except ValueError:
        tick_s = 45

    data = Path(tempfile.mkdtemp(prefix="smartmail-demo-"))
    try:
        settings = Settings(
            data=data,
            bind="127.0.0.1",
            port=port,
            registration="closed",
            ai=False,
            demo=True,
            demo_tick=tick_s,
            run_background=True,
        )
        app = create_app(settings)
        demo_key = seed(app)
        print(
            f"Ping Mail demo on http://127.0.0.1:{port}/app/  (landing: http://127.0.0.1:{port}/)\n"
            f"Sign in with {EMAIL} / {PASSWORD}\n"
            f"Demo send key: {demo_key}\n"
            f"Live demo tick: {tick_s}s (set SMARTMAIL_DEMO_TICK=0 to disable). Ctrl+C to stop.",
            flush=True,
        )
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
        return 0
    finally:
        shutil.rmtree(data, ignore_errors=True)
