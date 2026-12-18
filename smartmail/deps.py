"""Request dependencies: who is calling, and what their key's scope lets them do."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Request

from .db import Forbidden, Unauthorized

COOKIE = "sms"
CSRF_HEADER = "x-smartmail"


@dataclass(frozen=True)
class Actor:
    """Who did something, for the activity log and the mail's `from`."""

    who: str
    via: str                    # web | api | mcp | watcher | system
    key_id: int | None = None
    key_name: str | None = None
    scope: str = "full"         # the key's scope: send keys may only touch their own mailboxes and threads


@dataclass(frozen=True)
class Ctx:
    user: dict[str, Any]
    token: dict[str, Any]

    @property
    def uid(self) -> int:
        return self.user["id"]

    @property
    def scope(self) -> str:
        return self.token["scope"] if self.token["kind"] == "key" else "full"

    @property
    def actor(self) -> Actor:
        if self.token["kind"] == "key":
            return Actor(self.token["name"] or "API key", "api", self.token["id"], self.token["name"], self.scope)
        return Actor(self.user.get("name") or self.user["email"], "web")


def bearer(request: Request) -> str | None:
    h = request.headers.get("authorization") or ""
    if h.lower().startswith("bearer "):
        return h[7:].strip()
    return request.cookies.get(COOKIE)


def current(request: Request) -> Ctx:
    """The caller, or 401."""
    cached = getattr(request.state, "ctx", None)
    if cached:
        return cached
    got = request.app.state.auth.check(bearer(request))
    if not got:
        raise Unauthorized("Sign in first.")
    request.state.ctx = Ctx(*got)
    return request.state.ctx


def need_full(request: Request) -> Ctx:
    """Changing the mailbox or the account: sessions and full keys."""
    c = current(request)
    if c.scope != "full":
        raise Forbidden(f"This API key is {c.scope}-only.")
    return c


def need_read(request: Request) -> Ctx:
    """Reading the inbox: sessions, full and read keys (not send keys)."""
    c = current(request)
    if c.scope == "send":
        raise Forbidden("A send key can't read the inbox.")
    return c


def need_send(request: Request) -> Ctx:
    """Sending mail and pinging watchers: sessions, full and send keys."""
    c = current(request)
    if c.scope == "read":
        raise Forbidden("This API key is read-only.")
    return c
