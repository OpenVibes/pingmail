"""Mails, plain send, replies (with long poll), attachments, labels, senders, settings, activity, feed and stream."""

from __future__ import annotations

import time
from typing import Annotated, Any
from urllib.parse import parse_qs, quote

import anyio
from fastapi import APIRouter, File, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from . import bus as bus_mod
from .db import Forbidden, Invalid, TooLarge
from .deps import current, need_full, need_read, need_send
from .store import MAX_BODY, Store, serve_type

router = APIRouter(prefix="/api/v1")

From = Annotated[str | None, Query(alias="from")]        # `from`, `to` and `by`: docs/CHANGES.md


def _store(request: Request) -> Store:
    return request.app.state.store


def _opt_int(value: str | None, default: int = 0) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError as e:
        raise Invalid("Expected a whole number.") from e


def _opt_bool(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes")


class MailIn(BaseModel):
    subject: str
    body: str = ""
    priority: str | None = None
    sender: str | None = None
    kind: str | None = None
    labels: list[str] | str | None = None
    links: list[Any] | None = None
    thread: str | None = None
    dedupe: str | None = None
    needs_reply: bool = False
    choices: list[str] | None = None
    source: dict[str, Any] | None = None
    attachments: list[dict[str, Any]] | None = None
    mailbox: str | None = None
    reply_to: int | None = None


class MailPatch(BaseModel):
    read: bool | None = None
    starred: bool | None = None
    archived: bool | None = None
    snoozed_until: str | None = None
    priority: str | None = None
    labels: list[str] | None = None


class BulkIn(BaseModel):
    ids: list[int]
    action: str


class ReplyIn(BaseModel):
    text: str | None = None
    choice: str | None = None


class SenderPatch(BaseModel):
    muted: bool | None = None
    notify: str | None = None
    emoji: str | None = None


# ------------------------------------------------------------------ mails

@router.get("/mails")
def list_mails(request: Request, view: str = "inbox", q: str = "", label: str = "", sender: str = "",
               priority: str = "", unread: str = "0", limit: str = "50", before: str = "",
               mailbox: str = "", start: From = None, to: str | None = None, by: str = "") -> dict[str, Any]:
    c = need_read(request)
    s = _store(request)
    bef = _opt_int(before, 0) or None
    mails = s.list(c.uid, view=view, q=q, label=label, sender=sender, priority=priority,
                   unread=1 if _opt_bool(unread) else 0, limit=_opt_int(limit, 50), before=bef, mailbox=mailbox,
                   start=start, end=to, by=by)
    return {"mails": mails, "counts": s.counts(c.uid)}


@router.post("/mails")
def create_mail(body: MailIn, request: Request) -> Response:
    c = need_send(request)
    res = _store(request).create_mail(c.uid, body.model_dump(), c.actor)
    if res["deduped"]:
        return JSONResponse({"mail": res["mail"], "deduped": True}, status_code=200)
    return JSONResponse({"mail": res["mail"]}, status_code=201)


@router.post("/send")
async def plain_send(request: Request, subject: str = "", priority: str = "", sender: str = "",
                     thread: str = "", dedupe: str = "", labels: str = "", kind: str = "") -> dict[str, Any]:
    c = need_send(request)
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise TooLarge("The body may be at most 200 KB.")
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    text = raw.decode("utf-8", errors="replace")
    if ctype == "application/x-www-form-urlencoded":
        form = parse_qs(text, keep_blank_values=True)
        body_text = (form.get("body") or [""])[0]
        subject = subject or (form.get("subject") or [""])[0]
        priority = priority or (form.get("priority") or [""])[0]
        sender = sender or (form.get("sender") or [""])[0]
        thread = thread or (form.get("thread") or [""])[0]
        dedupe = dedupe or (form.get("dedupe") or [""])[0]
        labels = labels or (form.get("labels") or [""])[0]
        kind = kind or (form.get("kind") or [""])[0]
    else:
        body_text = text
    data: dict[str, Any] = {
        "subject": subject,
        "body": body_text,
        "priority": priority or None,
        "sender": sender or None,
        "thread": thread or None,
        "dedupe": dedupe or None,
        "labels": labels or None,
        "kind": kind or None,
    }
    res = await anyio.to_thread.run_sync(_store(request).create_mail, c.uid, data, c.actor)
    return {"id": res["mail"]["id"], "deduped": res["deduped"]}


@router.post("/mails/bulk")
def bulk(body: BulkIn, request: Request) -> dict[str, Any]:
    c = need_full(request)
    n = _store(request).bulk(c.uid, body.ids, body.action, c.actor)
    return {"ok": True, "changed": n}


@router.get("/mails/{mail_id}")
def get_mail(mail_id: int, request: Request) -> dict[str, Any]:
    c = need_read(request)
    return _store(request).thread(c.uid, mail_id)


@router.patch("/mails/{mail_id}")
def patch_mail(mail_id: int, body: MailPatch, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return {"mail": _store(request).patch(c.uid, mail_id, body.model_dump(exclude_unset=True), c.actor)}


@router.delete("/mails/{mail_id}")
def delete_mail(mail_id: int, request: Request, forever: str = "0") -> dict[str, Any]:
    c = need_full(request)
    if _opt_bool(forever):
        _store(request).delete_forever(c.uid, mail_id, c.actor)
    else:
        _store(request).trash(c.uid, mail_id, c.actor)
    return {"ok": True}


@router.post("/mails/{mail_id}/restore")
def restore_mail(mail_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return {"mail": _store(request).restore(c.uid, mail_id, c.actor)}


# ------------------------------------------------------------------ replies

@router.post("/mails/{mail_id}/reply")
def reply_mail(mail_id: int, body: ReplyIn, request: Request) -> dict[str, Any]:
    c = need_full(request)
    rep = _store(request).reply(c.uid, mail_id, body.text, body.choice, c.actor)
    return {"reply": rep}


@router.get("/mails/{mail_id}/replies")
async def get_replies(mail_id: int, request: Request, wait: str = "0", after: str = "0") -> dict[str, Any]:
    c = current(request)
    s = _store(request)
    after_id = _opt_int(after, 0)
    wait_s = max(0, min(120, _opt_int(wait, 0)))

    def check_and_read() -> list[dict[str, Any]]:
        m = s.row(c.uid, mail_id)
        if c.scope == "send" and m["key_id"] != c.token["id"]:
            raise Forbidden("A send key can only read replies to mails it sent.")
        return s.replies(c.uid, mail_id, after_id)

    waiters = request.app.state.waiters
    deadline = time.monotonic() + wait_s
    while True:
        ver = waiters.version(c.uid)
        reps = await anyio.to_thread.run_sync(check_and_read)
        if reps or wait_s <= 0:
            return {"replies": reps}
        rem = deadline - time.monotonic()
        if rem <= 0:
            return {"replies": []}
        if await request.is_disconnected():
            return {"replies": []}
        await waiters.wait(c.uid, ver, min(rem, 15.0))


# ------------------------------------------------------------------ attachments

@router.post("/mails/{mail_id}/attachments")
async def upload_attachment(mail_id: int, request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    c = need_send(request)
    s = _store(request)
    data = await file.read(s.max_file + 1)
    if len(data) > s.max_file:
        raise TooLarge(f"Each attachment may be at most {s.max_file // 1048576} MB.")
    only_key = c.token["id"] if c.scope == "send" else None
    mail = await anyio.to_thread.run_sync(
        s.add_attachment, c.uid, mail_id, file.filename or "file", file.content_type or "", data, c.actor, only_key)
    return {"mail": mail}


@router.get("/attachments/{att_id}")
def get_attachment(att_id: int, request: Request, download: str = "0") -> Response:
    c = current(request)
    s = _store(request)
    a, path = s.attachment(c.uid, att_id)
    if c.scope == "send" and not s.boxes.may_read_mail(c.uid, c.actor, s.row(c.uid, a["mail_id"])):
        raise Forbidden("A send key can only open files of its own mails and its mailboxes' threads.")
    with path.open("rb") as f:
        head = f.read(16)
    safe = serve_type(a["type"], head)
    disp = "attachment" if (_opt_bool(download) or safe is None) else "inline"
    fname = a["name"].replace('"', "'")
    headers = {
        "Content-Disposition": f"{disp}; filename=\"{fname}\"; filename*=UTF-8''{quote(a['name'])}",
        "X-Content-Type-Options": "nosniff",
    }
    return FileResponse(path, media_type=safe or "application/octet-stream", headers=headers)


# ------------------------------------------------------------------ labels, senders, settings, activity

@router.get("/labels")
def labels(request: Request) -> dict[str, Any]:
    c = need_read(request)
    return {"labels": _store(request).labels(c.uid)}


@router.get("/senders")
def senders(request: Request, start: From = None, to: str | None = None, by: str = "") -> dict[str, Any]:
    c = need_read(request)
    return {"senders": _store(request).senders(c.uid, start, to, by)}


@router.patch("/senders/{sender_id}")
def patch_sender(sender_id: int, body: SenderPatch, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return {"sender": _store(request).patch_sender(c.uid, sender_id, body.model_dump(exclude_unset=True), c.actor)}


@router.get("/settings")
def get_settings(request: Request) -> dict[str, Any]:
    c = need_read(request)
    return _store(request).settings(c.uid)


@router.patch("/settings")
def patch_settings(body: dict[str, Any], request: Request) -> dict[str, Any]:
    c = need_full(request)
    return _store(request).patch_settings(c.uid, body, c.actor)


@router.get("/changes")
def changes(request: Request, start: From = None, to: str | None = None, kinds: str | None = None,
            actor: str | None = None, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
    """What was sent, changed or deleted, by whom, newest first. `kinds` are separated by commas."""
    c = need_read(request)
    return _store(request).changes.list(c.uid, start, to, kinds, actor, limit, cursor)


@router.get("/activity")
def activity(request: Request, limit: str = "50", start: From = None, to: str | None = None) -> dict[str, Any]:
    c = need_read(request)
    return {"activity": _store(request).activity(c.uid, _opt_int(limit, 50), start, to)}


# ------------------------------------------------------------------ live updates

@router.get("/feed")
def feed(request: Request, since: str = "0") -> dict[str, Any]:
    c = need_read(request)
    return _store(request).feed(c.uid, _opt_int(since, 0))


@router.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    c = need_read(request)
    hello = await anyio.to_thread.run_sync(_store(request).counts, c.uid)
    gen = bus_mod.stream(request.app.state.bus, c.uid, ping_every=20.0, hello=hello)
    return StreamingResponse(gen, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
