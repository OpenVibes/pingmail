"""Local AI lane (Ollama): one-at-a-time mail triage and daily digest, never blocking sends."""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import datetime, timedelta
from typing import Any, Callable

import anyio
import httpx

from . import notify as nt
from .db import DB, jdump, jload
from .deps import Actor
from .store import PRIORITIES, Store, plain_preview

TRIAGE_PROMPT = """You triage incoming emails for a self-hosted inbox.
Return ONLY valid JSON with these exact keys:
- "summary": one concise sentence, at most 140 characters.
- "labels": list of at most 3 single lowercase words (e.g. ["builds", "backup"]).
- "priority": one of "urgent", "high", "normal", "low".
Use "urgent" only when something is broken or blocked right now; "high" when the user needs to act soon; "normal" for updates; "low" for FYI or digests."""

DIGEST_PROMPT = """You write a concise daily inbox digest in Markdown from a list of unread mails.
Group related items if helpful, keep each bullet short, and highlight anything worth reading first.
Return plain Markdown text (no JSON wrapper)."""

WORD_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,29}$")


def _parse_json_obj(raw: str) -> dict[str, Any] | None:
    s = (raw or "").strip()
    if not s:
        return None
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.S).strip()
    try:
        v = json.loads(s)
        return v if isinstance(v, dict) else None
    except ValueError:
        m = re.search(r"\{.*\}", s, flags=re.S)
        if not m:
            return None
        try:
            v = json.loads(m.group(0))
            return v if isinstance(v, dict) else None
        except ValueError:
            return None


def clean_ai_result(obj: dict[str, Any]) -> dict[str, Any]:
    summary = " ".join(str(obj.get("summary") or "").split())
    if len(summary) > 140:
        summary = summary[:139].rstrip() + "…"
    raw_labels = obj.get("labels")
    labels: list[str] = []
    if isinstance(raw_labels, list):
        for item in raw_labels:
            w = str(item).strip().lower()
            if w and WORD_RE.match(w) and w not in labels:
                labels.append(w)
            if len(labels) >= 3:
                break
    prio = str(obj.get("priority") or "normal").strip().lower()
    if prio not in PRIORITIES:
        prio = "normal"
    return {"summary": summary, "labels": labels, "priority": prio}


class AILane:
    def __init__(self, db: DB, store: Store, *, enabled: bool = True, ollama: str = "http://127.0.0.1:11434",
                 model: str = "qwen2.5:3b", tz: str = "UTC", clock: Callable[[], float] = time.time,
                 client: httpx.AsyncClient | None = None):
        self.db = db
        self.store = store
        self.enabled = enabled
        self.ollama = ollama.rstrip("/")
        self.model = model
        self.tz = tz
        self.clock = clock
        self._external_client = client
        self._client: httpx.AsyncClient | None = client
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[int] | None = None
        self._status: str = "off" if not enabled else "unreachable"
        self._last_probe: float = 0.0

    @property
    def status(self) -> str:
        return "off" if not self.enabled else self._status

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._queue = asyncio.Queue(maxsize=500)

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=60.0)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and self._client is not self._external_client:
            await self._client.aclose()
            self._client = None

    def enqueue(self, mail_id: int) -> None:
        """Non-blocking, thread-safe enqueue called by Store.create_mail."""
        if not self.enabled or self._loop is None or self._loop.is_closed() or self._queue is None:
            return
        try:
            self._loop.call_soon_threadsafe(self._put_nowait, mail_id)
        except RuntimeError:
            pass

    def _put_nowait(self, mail_id: int) -> None:
        if self._queue is None:
            return
        try:
            self._queue.put_nowait(mail_id)
        except asyncio.QueueFull:
            pass

    async def probe(self) -> str:
        if not self.enabled:
            self._status = "off"
            return self._status
        try:
            r = await self._http().get(f"{self.ollama}/api/tags", timeout=2.0)
            self._status = "ready" if r.status_code == 200 else "unreachable"
        except Exception:  # noqa: BLE001
            self._status = "unreachable"
        self._last_probe = time.monotonic()
        return self._status

    async def run_worker(self) -> None:
        if not self.enabled:
            return
        await self.probe()
        if self._queue is None:
            self._queue = asyncio.Queue(maxsize=500)
        while True:
            mail_id = await self._queue.get()
            try:
                await self.process_mail(mail_id)
            except Exception:  # noqa: BLE001 - never crash the lane
                pass

    async def _chat(self, system_prompt: str, user_prompt: str, *, as_json: bool) -> str | None:
        if not self.enabled:
            return None
        payload: dict[str, Any] = {
            "model": self.model,
            "stream": False,
            "keep_alive": "1m",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if as_json:
            payload["format"] = "json"
        try:
            r = await self._http().post(f"{self.ollama}/api/chat", json=payload, timeout=60.0)
            if r.status_code != 200:
                self._status = "unreachable"
                return None
            self._status = "ready"
            data = r.json()
            if isinstance(data, dict):
                msg = data.get("message")
                if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                    return msg["content"]
                if isinstance(data.get("response"), str):
                    return data["response"]
            return None
        except Exception:  # noqa: BLE001
            self._status = "unreachable"
            return None

    async def process_mail(self, mail_id: int) -> dict[str, Any] | None:
        """Triage one mail. Returns the stored ai dict, or None if skipped / Ollama unreachable."""
        if not self.enabled:
            return None
        m = await anyio.to_thread.run_sync(lambda: self.db.one("SELECT * FROM mails WHERE id=?", (mail_id,)))
        if not m or m["trashed_at"] is not None or m["from_kind"] in ("user", "system"):
            return None
        if len(m["body"] or "") <= 280 and m["priority_source"] != "ai":
            return None

        user_msg = (
            f"From: {m['sender_name']} ({m['from_kind']})\n"
            f"Subject: {m['subject']}\n"
            f"Current labels: {jload(m['labels'], [])}\n\n"
            f"{(m['body'] or '')[:6000]}"
        )
        raw = await self._chat(TRIAGE_PROMPT, user_msg, as_json=True)
        if not raw:
            return None
        parsed = _parse_json_obj(raw)
        if not parsed:
            return None
        ai_obj = clean_ai_result(parsed)

        def save() -> dict[str, Any] | None:
            fresh = self.db.one("SELECT * FROM mails WHERE id=?", (mail_id,))
            if not fresh or fresh["trashed_at"] is not None:
                return None
            uid = fresh["user_id"]
            existing_labels = self.store.label_names(uid)
            cur_labels: list[str] = list(jload(fresh["labels"], []))
            for lbl in ai_obj["labels"]:
                if lbl in existing_labels and lbl not in cur_labels:
                    cur_labels.append(lbl)
            new_priority = fresh["priority"]
            if fresh["priority_source"] == "ai":
                new_priority = ai_obj["priority"]
            self.db.x(
                "UPDATE mails SET ai=?, labels=?, priority=? WHERE id=?",
                (jdump(ai_obj), jdump(cur_labels), new_priority, mail_id),
            )
            self.store.changed(uid, [mail_id])
            return ai_obj

        return await anyio.to_thread.run_sync(save)

    # ------------------------------------------------------------------ daily digest

    async def generate_digest_for_user(self, uid: int, *, force: bool = False) -> dict[str, Any] | None:
        """Build yesterday's digest mail if due (or forced). Returns created mail or None."""
        now = self.clock()
        tzinfo = nt.zone(self.tz)
        local_now = datetime.fromtimestamp(now, tzinfo)
        today_str = local_now.strftime("%Y-%m-%d")

        def load_candidates() -> tuple[str, list[dict[str, Any]]] | None:
            st = self.store.settings(uid)
            if not force:
                if not st["digest"]["on"]:
                    return None
                if local_now.hour * 60 + local_now.minute < nt.minutes(st["digest"]["at"]):
                    return None
                if self.store.meta(uid).get("last_digest") == today_str:
                    return None
            today_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
            yday_start = today_start - timedelta(days=1)
            rows = self.db.q(
                "SELECT * FROM mails WHERE user_id=? AND trashed_at IS NULL AND archived=0 "
                "AND read_at IS NULL AND from_kind NOT IN ('user', 'system') "
                "AND priority IN ('normal', 'low') AND created_at>=? AND created_at<? "
                "ORDER BY priority='normal' DESC, created_at DESC LIMIT 100",
                (uid, yday_start.timestamp(), today_start.timestamp()),
            )
            return yday_start.strftime("%Y-%m-%d"), rows

        loaded = await anyio.to_thread.run_sync(load_candidates)
        if loaded is None:
            return None
        yday_str, rows = loaded
        await anyio.to_thread.run_sync(lambda: self.store.set_meta(uid, last_digest=today_str))
        if not rows:
            return None

        lines = []
        for r in rows:
            ai_data = jload(r["ai"])
            summary = (ai_data.get("summary") if isinstance(ai_data, dict) else None) or plain_preview(r["body"], 140)
            lines.append(f"- **{r['sender_name']}** — {r['subject']}" + (f": {summary}" if summary else ""))
        plain_list = f"Unread normal and low-priority mail from {yday_str}:\n\n" + "\n".join(lines)

        body = plain_list
        if self.enabled:
            prompt = f"Date: {yday_str}\nItems ({len(rows)}):\n" + "\n".join(lines)
            llm_body = await self._chat(DIGEST_PROMPT, prompt, as_json=False)
            if llm_body and llm_body.strip():
                body = llm_body.strip()

        res = await anyio.to_thread.run_sync(
            lambda: self.store.create_mail(uid, {
                "subject": f"Daily digest · {yday_str} ({len(rows)} unread)",
                "body": body,
                "priority": "low",
                "sender": "Smart Mail",
                "labels": ["digest"],
                "dedupe": f"digest:{today_str}",
            }, Actor("Smart Mail", "system"), system=True)
        )
        return res["mail"]

    async def run_digests_if_due(self) -> int:
        users = await anyio.to_thread.run_sync(lambda: self.db.q("SELECT id FROM users"))
        sent = 0
        for u in users:
            try:
                if await self.generate_digest_for_user(u["id"]):
                    sent += 1
            except Exception:  # noqa: BLE001
                pass
        return sent
