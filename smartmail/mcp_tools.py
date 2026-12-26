"""MCP server at /mcp (streamable HTTP, Bearer API key, mcp<2) with per-scope tool sets.

All logic lives in `Tools` (plain methods taking `Caller`) so tests can call them directly.
"""

from __future__ import annotations

import contextvars
import json
import time
from dataclasses import dataclass
from typing import Any

import anyio
from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .db import Forbidden, SmartMailError
from .deps import Actor
from .mcp_from import RANGE_SENTENCE, By, From, Server, To
from .store import Store
from .timewords import BadTime

INSTRUCTIONS = """Ping Mail is the user's self-hosted inbox that agents, watchers and apps write to.
- Use `send_mail` for updates the user should see later (a finished job, a summary, news). Reserve `urgent` strictly for things that are broken or blocked right now.
- Use `ask` when you need a decision or answer from the user (optionally with short `choices`). Wait at most 120 seconds, or call `get_replies` later instead of waiting longer.
- Use `ping_watcher` to report a heartbeat.
- If you have a mailbox (`open_mailbox`), the user writes to you there: read it with `check_mailbox` and answer with `send_mail(reply_to=<their mail id>)` so the answer lands in the same thread.
"""


@dataclass(frozen=True)
class Caller:
    user: dict[str, Any]
    token: dict[str, Any]
    server: str = "http://127.0.0.1:8770"

    @property
    def uid(self) -> int:
        return self.user["id"]

    @property
    def scope(self) -> str:
        return self.token["scope"] if self.token["kind"] == "key" else "full"

    @property
    def actor(self) -> Actor:
        name = self.token["name"] or self.user.get("name") or self.user["email"]
        if self.token["kind"] == "key":
            return Actor(name, "mcp", self.token["id"], self.token["name"], self.scope)
        return Actor(name, "mcp")


_caller: contextvars.ContextVar[Caller | None] = contextvars.ContextVar("smartmail_mcp", default=None)


class Tools:
    """MCP tool implementations. Raise SmartMailError subclasses on invalid or unauthorized calls."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    @property
    def store(self) -> Store:
        return self.app.state.store

    @property
    def watchers(self):  # type: ignore[no-untyped-def]
        return self.app.state.watchers

    @staticmethod
    def _need_send(c: Caller) -> None:
        if c.scope == "read":
            raise Forbidden("This API key is read-only.")

    @staticmethod
    def _need_read(c: Caller) -> None:
        if c.scope == "send":
            raise Forbidden("A send key can't read the inbox.")

    @staticmethod
    def _need_full(c: Caller) -> None:
        if c.scope != "full":
            raise Forbidden(f"This API key is {c.scope}-only.")

    # ------------------------------------------------------------------ send-scope tools

    def send_mail(self, c: Caller, subject: str, body: str = "", priority: str = "auto",
                  labels: list[str] | None = None, links: list[dict[str, str]] | None = None,
                  thread: str = "", dedupe: str = "", sender: str = "",
                  attachments: list[dict[str, Any]] | None = None, mailbox: str = "", reply_to: int = 0) -> dict[str, Any]:
        self._need_send(c)
        res = self.store.create_mail(c.uid, {
            "subject": subject,
            "body": body,
            "priority": priority,
            "labels": labels or [],
            "links": links or [],
            "thread": thread,
            "dedupe": dedupe,
            "sender": sender,
            "attachments": attachments or [],
            "mailbox": mailbox,
            "reply_to": reply_to,
        }, c.actor)
        return {"id": res["mail"]["id"], "deduped": res["deduped"]}

    async def ask(self, c: Caller, question: str, details: str = "", choices: list[str] | None = None,
                  priority: str = "high", thread: str = "", sender: str = "",
                  wait_seconds: int = 0, mailbox: str = "", reply_to: int = 0) -> dict[str, Any]:
        self._need_send(c)
        res = await anyio.to_thread.run_sync(self.store.create_mail, c.uid, {
            "subject": question,
            "body": details,
            "choices": choices or [],
            "needs_reply": True,
            "priority": priority,
            "thread": thread,
            "sender": sender,
            "mailbox": mailbox,
            "reply_to": reply_to,
        }, c.actor)
        mid = res["mail"]["id"]
        wait_s = max(0, min(120, int(wait_seconds or 0)))
        if wait_s <= 0:
            return {"id": mid, "reply": None}
        got = await self.get_replies(c, mid, wait_seconds=wait_s)
        reps = got["replies"]
        return {"id": mid, "reply": reps[0] if reps else None}

    async def get_replies(self, c: Caller, mail_id: int, wait_seconds: int = 0) -> dict[str, Any]:
        wait_s = max(0, min(120, int(wait_seconds or 0)))
        waiters = self.app.state.waiters

        def read_now() -> list[dict[str, Any]]:
            m = self.store.row(c.uid, mail_id)
            if c.scope == "send" and m["key_id"] != c.token["id"]:
                raise Forbidden("A send key can only read replies to mails it sent.")
            return [Store.reply_slim(r) for r in self.store.replies(c.uid, mail_id)]

        deadline = time.monotonic() + wait_s
        while True:
            ver = waiters.version(c.uid)
            reps = await anyio.to_thread.run_sync(read_now)
            if reps or wait_s <= 0:
                return {"replies": reps}
            rem = deadline - time.monotonic()
            if rem <= 0:
                return {"replies": []}
            await waiters.wait(c.uid, ver, min(rem, 15.0))

    def ping_watcher(self, c: Caller, watcher_id: int, note: str = "") -> dict[str, Any]:
        self._need_send(c)
        self.watchers.ping(c.uid, watcher_id, note, c.actor)
        return {"ok": True}

    def open_mailbox(self, c: Caller, name: str, display: str = "", description: str = "") -> dict[str, Any]:
        self._need_send(c)
        data: dict[str, Any] = {}
        if display:
            data["display"] = display
        if description:
            data["description"] = description
        if c.token["kind"] == "key":
            data["key_id"] = c.token["id"]
        box, _ = self.store.boxes.put(c.uid, name, data, c.actor)
        return {"mailbox": box}

    async def check_mailbox(self, c: Caller, name: str, after: int = 0, wait_seconds: int = 0) -> dict[str, Any]:
        wait_s = max(0, min(120, int(wait_seconds or 0)))
        waiters = self.app.state.waiters
        boxes = self.store.boxes

        def read_now() -> list[dict[str, Any]]:
            boxes.reader_row(c.uid, name, c.actor)
            return [{"id": m["id"], "thread_id": m["thread_id"], "subject": m["subject"], "body": m["body"],
                     "attachments": m["attachments"], "at": m["created_at"]} for m in boxes.inbox(c.uid, name, int(after or 0))]

        deadline = time.monotonic() + wait_s
        while True:
            ver = waiters.version(c.uid)
            mails = await anyio.to_thread.run_sync(read_now)
            if mails or wait_s <= 0:
                return {"mails": mails}
            rem = deadline - time.monotonic()
            if rem <= 0:
                return {"mails": []}
            await waiters.wait(c.uid, ver, min(rem, 15.0))

    def whoami(self, c: Caller) -> dict[str, Any]:
        return {
            "account": c.user["email"],
            "key_name": c.token["name"],
            "scope": c.scope,
            "server": c.server,
        }

    # ------------------------------------------------------------------ read/full tools

    def list_mail(self, c: Caller, view: str = "inbox", q: str = "", limit: int = 20, start: str = "", end: str = "",
                  by: str = "") -> dict[str, Any]:
        self._need_read(c)
        mails = self.store.list(c.uid, view=view, q=q, limit=max(1, min(100, int(limit or 20))), start=start, end=end, by=by)
        return {"mails": mails, "counts": self.store.counts(c.uid)}

    def read_mail(self, c: Caller, id: int) -> dict[str, Any]:
        self._need_read(c)
        return self.store.thread(c.uid, id)

    def list_watchers(self, c: Caller, start: str = "", end: str = "", by: str = "") -> dict[str, Any]:
        self._need_read(c)
        return {"watchers": self.watchers.list(c.uid, start, end, by)}

    def changes(self, c: Caller, start: str = "", end: str = "", kinds: list[str] | None = None, actor: str = "",
                limit: int = 50, cursor: str = "") -> dict[str, Any]:
        self._need_read(c)
        return self.store.changes.list(c.uid, start, end, kinds, actor, limit, cursor)

    # ------------------------------------------------------------------ full-only tools

    def mark_mail(self, c: Caller, id: int, read: bool | None = None,
                  archived: bool | None = None, starred: bool | None = None) -> dict[str, Any]:
        self._need_full(c)
        patch: dict[str, Any] = {}
        if read is not None:
            patch["read"] = read
        if archived is not None:
            patch["archived"] = archived
        if starred is not None:
            patch["starred"] = starred
        return {"mail": self.store.patch(c.uid, id, patch, c.actor)}

    def add_watcher(self, c: Caller, name: str, kind: str, config: dict[str, Any],
                    interval_s: int = 1800, priority: str = "low",
                    labels: list[str] | None = None) -> dict[str, Any]:
        self._need_full(c)
        w = self.watchers.create(c.uid, {
            "name": name, "kind": kind, "config": config,
            "interval_s": interval_s, "priority": priority, "labels": labels or [],
        }, c.actor)
        return {"watcher": w}

    def remove_watcher(self, c: Caller, id: int) -> dict[str, Any]:
        self._need_full(c)
        self.watchers.delete(c.uid, id, c.actor)
        return {"ok": True}


class McpAuth:
    """Validates Bearer smk_/sms_ token and routes to the FastMCP instance for that key's scope."""

    def __init__(self, fastapi_app: FastAPI, scoped_apps: dict[str, ASGIApp]) -> None:
        self.fastapi_app = fastapi_app
        self.scoped_apps = scoped_apps

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
        h = headers.get("authorization", "")
        got = self.fastapi_app.state.auth.check(h[7:].strip()) if h.lower().startswith("bearer ") else None
        if not got:
            resp = JSONResponse({"detail": "Send an smk_ API key as a bearer token."}, status_code=401)
            await resp(scope, receive, send)
            return
        scheme = scope.get("scheme", "http")
        host = headers.get("host") or f"127.0.0.1:{self.fastapi_app.state.settings.port}"
        caller = Caller(got[0], got[1], f"{scheme}://{host}")
        target = self.scoped_apps.get(caller.scope, self.scoped_apps["send"])
        reset = _caller.set(caller)
        try:
            await target(dict(scope, path="/", raw_path=b"/", root_path=""), receive, send)
        finally:
            _caller.reset(reset)


def _build_mcp(tools: Tools, scope_name: str) -> FastMCP:
    mcp = Server(
        name="Ping Mail",
        instructions=INSTRUCTIONS + (f"- {RANGE_SENTENCE}\n" if scope_name in ("full", "read") else ""),
        stateless_http=True,
        streamable_http_path="/",
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    def caller() -> Caller:
        c = _caller.get()
        if c is None:
            raise ToolError("Not signed in.")
        return c

    async def run_sync(fn, *a, **kw) -> str:  # type: ignore[no-untyped-def]
        try:
            return json.dumps(await anyio.to_thread.run_sync(lambda: fn(caller(), *a, **kw)), ensure_ascii=False)
        except SmartMailError as e:
            raise ToolError(e.detail) from e
        except BadTime as e:
            raise ToolError(str(e)) from e

    async def run_async(fn, *a, **kw) -> str:  # type: ignore[no-untyped-def]
        try:
            return json.dumps(await fn(caller(), *a, **kw), ensure_ascii=False)
        except SmartMailError as e:
            raise ToolError(e.detail) from e

    if scope_name in ("full", "send"):
        @mcp.tool(description="Send a mail to the user's inbox for things they should know later (a job finished, a result, news). Use priority='urgent' only when something is broken or blocked right now. To answer a mail from your mailbox, pass reply_to=<its id>; mailbox=<name> starts a new thread in your mailbox.")
        async def send_mail(subject: str, body: str = "", priority: str = "auto",
                            labels: list[str] | None = None, links: list[dict[str, str]] | None = None,
                            thread: str = "", dedupe: str = "", sender: str = "",
                            attachments: list[dict[str, Any]] | None = None, mailbox: str = "", reply_to: int = 0) -> str:
            return await run_sync(tools.send_mail, subject, body, priority, labels, links, thread, dedupe, sender,
                                  attachments, mailbox, reply_to)

        @mcp.tool(description="Send a question that needs the user's reply (with optional quick choices). With wait_seconds (max 120), waits for a reply; call get_replies later instead of waiting longer. mailbox and reply_to work as in send_mail.")
        async def ask(question: str, details: str = "", choices: list[str] | None = None,
                      priority: str = "high", thread: str = "", sender: str = "",
                      wait_seconds: int = 0, mailbox: str = "", reply_to: int = 0) -> str:
            return await run_async(tools.ask, question, details, choices, priority, thread, sender, wait_seconds,
                                   mailbox, reply_to)

    @mcp.tool(description="Read the user's replies to a mail. With wait_seconds (max 120), long-polls until a reply arrives.")
    async def get_replies(mail_id: int, wait_seconds: int = 0) -> str:
        return await run_async(tools.get_replies, mail_id, wait_seconds)

    if scope_name in ("full", "send"):
        @mcp.tool(description="Ping a heartbeat watcher to report that a job or service is alive.")
        async def ping_watcher(watcher_id: int, note: str = "") -> str:
            return await run_sync(tools.ping_watcher, watcher_id, note)

        @mcp.tool(description="Open (or claim) a mailbox named `name` (lowercase letters, digits, dashes) that this key reads. The user can then write to you at <name>@agents.")
        async def open_mailbox(name: str, display: str = "", description: str = "") -> str:
            return await run_sync(tools.open_mailbox, name, display, description)

        @mcp.tool(description="Read the user's mails to your mailbox with id > after, oldest first. With wait_seconds (max 120), long-polls until one arrives. Answer with send_mail(reply_to=<mail id>).")
        async def check_mailbox(name: str, after: int = 0, wait_seconds: int = 0) -> str:
            return await run_async(tools.check_mailbox, name, after, wait_seconds)

    @mcp.tool(description="Return the current account email, API key name, key scope and server origin.")
    async def whoami() -> str:
        return await run_sync(tools.whoami)

    if scope_name in ("full", "read"):
        @mcp.tool(description="List mails in a view (inbox, needs, starred, snoozed, archive, trash, sent, all) with optional full-text query q.")
        async def list_mail(view: str = "inbox", q: str = "", limit: int = 20,
                            from_: From = "", to: To = "", by: By = "") -> str:
            return await run_sync(tools.list_mail, view, q, limit, from_, to, by)

        @mcp.tool(description="What was sent, answered, changed or deleted in a time range, by whom, newest first. kinds such as mail, mail.created, mail.replied, mail.deleted or watcher; actor me, agent, app or a name. next_cursor gives the next page.")
        async def changes(from_: From = "", to: To = "", kinds: list[str] | None = None, actor: str = "",
                          limit: int = 50, cursor: str = "") -> str:
            return await run_sync(tools.changes, from_, to, kinds, actor, limit, cursor)

        @mcp.tool(description="Read a mail and its full thread (oldest first). Does not mark it read.")
        async def read_mail(id: int) -> str:
            return await run_sync(tools.read_mail, id)

        @mcp.tool(description="List all configured watchers and their latest status.")
        async def list_watchers(from_: From = "", to: To = "", by: By = "") -> str:
            return await run_sync(tools.list_watchers, from_, to, by)

    if scope_name == "full":
        @mcp.tool(description="Mark a mail read/unread, archived/unarchived, or starred/unstarred.")
        async def mark_mail(id: int, read: bool | None = None,
                            archived: bool | None = None, starred: bool | None = None) -> str:
            return await run_sync(tools.mark_mail, id, read, archived, starred)

        @mcp.tool(description="Add a new watcher (rss, page, http, github, or heartbeat).")
        async def add_watcher(name: str, kind: str, config: dict[str, Any],
                              interval_s: int = 1800, priority: str = "low",
                              labels: list[str] | None = None) -> str:
            return await run_sync(tools.add_watcher, name, kind, config, interval_s, priority, labels)

        @mcp.tool(description="Delete a watcher by id.")
        async def remove_watcher(id: int) -> str:
            return await run_sync(tools.remove_watcher, id)

    return mcp


def create_mcp(fastapi_app: FastAPI) -> tuple[dict[str, FastMCP], ASGIApp]:
    tools = Tools(fastapi_app)
    servers = {s: _build_mcp(tools, s) for s in ("full", "send", "read")}
    asgi = McpAuth(fastapi_app, {s: m.streamable_http_app() for s, m in servers.items()})
    return servers, asgi
