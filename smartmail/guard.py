"""Turns bad write requests away before their bodies are read.

It checks that the caller is signed in, applies the CSRF rule (a request authenticated by cookie that changes
something must send `X-SmartMail: 1`), refuses writes with read-only keys, and caps body sizes.
"""

from __future__ import annotations

import re

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .deps import COOKIE, CSRF_HEADER

MB = 1 << 20
OPEN = ("/api/v1/auth/login", "/api/v1/auth/register")
WRITES = ("POST", "PUT", "PATCH", "DELETE")
UPLOAD = re.compile(r"^/api/v1/mails/\d+/attachments$")
TO_MAILBOX = re.compile(r"^/api/v1/mailboxes/[^/]+/mails$")


class Guard:
    def __init__(self, app: ASGIApp, fastapi_app) -> None:  # type: ignore[no-untyped-def]
        self.app, self.fastapi_app = app, fastapi_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in WRITES and scope["path"].startswith("/api/v1/"):
            no = self.refuse(Request(scope))
            if no:
                await no(scope, receive, send)
                return
        await self.app(scope, receive, send)

    def cap(self, path: str) -> int:
        att = self.fastapi_app.state.settings.max_attachment_mb * MB
        if path == "/api/v1/mails" or TO_MAILBOX.match(path):
            return 10 * att * 4 // 3 + MB          # ten base64 attachments plus the mail
        if UPLOAD.match(path):
            return att + 64 * 1024
        return MB

    def refuse(self, r: Request) -> JSONResponse | None:
        def say(status: int, detail: str) -> JSONResponse:
            # the body was never read, so the connection can't be reused
            return JSONResponse({"detail": detail}, status_code=status, headers={"Connection": "close"})

        path = r.url.path
        h = r.headers.get("authorization", "")
        bearer = h[7:].strip() if h.lower().startswith("bearer ") else None
        if path not in OPEN:
            got = self.fastapi_app.state.auth.check(bearer or r.cookies.get(COOKIE))
            if not got:
                return say(401, "Sign in first.")
            if bearer is None and r.headers.get(CSRF_HEADER) != "1":
                return say(403, "Missing the X-SmartMail: 1 header.")
            if got[1]["kind"] == "key" and got[1]["scope"] == "read":
                return say(403, "This API key is read-only.")
        cap = self.cap(path)
        length = r.headers.get("content-length")
        if length is None and r.headers.get("transfer-encoding"):
            return say(411, "Send a Content-Length.")
        if length is not None and (not length.isdigit() or int(length) > cap):
            return say(413, f"That's larger than {max(1, cap // MB)} MB.")
        return None
