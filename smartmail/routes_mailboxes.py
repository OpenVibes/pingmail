"""Agent mailboxes: list, create or claim, delete, write to one, and the reader's inbox (with long poll)."""

from __future__ import annotations

import time
from typing import Any

import anyio
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .deps import current, need_full, need_send
from .routes_mails import From, _opt_int
from .store import Store

router = APIRouter(prefix="/api/v1")


def _store(request: Request) -> Store:
    return request.app.state.store


class MailboxIn(BaseModel):
    display: str | None = None
    description: str | None = None
    key_id: int | None = None


class MailboxMailIn(BaseModel):
    subject: str = ""
    body: str = ""
    thread_id: int | None = None
    attachments: list[dict[str, Any]] | None = None


@router.get("/mailboxes")
def list_mailboxes(request: Request, start: From = None, to: str | None = None, by: str = "") -> dict[str, Any]:
    c = current(request)
    return {"mailboxes": _store(request).boxes.list(c.uid, c.actor, start, to, by)}


@router.put("/mailboxes/{name}")
def put_mailbox(name: str, body: MailboxIn, request: Request) -> Response:
    c = need_send(request)
    box, created = _store(request).boxes.put(c.uid, name, body.model_dump(exclude_unset=True), c.actor)
    return JSONResponse({"mailbox": box}, status_code=201 if created else 200)


@router.delete("/mailboxes/{name}")
def delete_mailbox(name: str, request: Request) -> dict[str, Any]:
    c = need_full(request)
    _store(request).boxes.delete(c.uid, name, c.actor)
    return {"ok": True}


@router.post("/mailboxes/{name}/mails")
def write_to_mailbox(name: str, body: MailboxMailIn, request: Request) -> Response:
    c = need_full(request)
    mail = _store(request).boxes.write(c.uid, name, body.model_dump(), c.actor)
    return JSONResponse({"mail": mail}, status_code=201)


@router.get("/mailboxes/{name}/inbox")
async def mailbox_inbox(name: str, request: Request, after: str = "0", wait: str = "0") -> dict[str, Any]:
    c = current(request)
    boxes = _store(request).boxes
    after_id = _opt_int(after, 0)
    wait_s = max(0, min(120, _opt_int(wait, 0)))

    def read_now() -> list[dict[str, Any]]:
        boxes.reader_row(c.uid, name, c.actor)
        return boxes.inbox(c.uid, name, after_id)

    waiters = request.app.state.waiters
    deadline = time.monotonic() + wait_s
    while True:
        ver = waiters.version(c.uid)
        mails = await anyio.to_thread.run_sync(read_now)
        if mails or wait_s <= 0:
            return {"mails": mails}
        rem = deadline - time.monotonic()
        if rem <= 0 or await request.is_disconnected():
            return {"mails": []}
        await waiters.wait(c.uid, ver, min(rem, 15.0))
