"""`changes`: what happened in the inbox, read from the activity log in the words of docs/CHANGES.md.

A mail that was removed for good keeps its line for 30 days, but as "A mail": its subject is what somebody wanted
gone. That goes for every older line about it too.
"""

from __future__ import annotations

from typing import Any, Iterable

from . import notify as nt
from . import timewords
from .db import DB, Invalid, jload
from .deps import Actor

APP = "smartmail"
EVENTS = {
    "sent": "mail.created", "folded": "mail.updated", "mail.to_mailbox": "mail.created", "replied": "mail.replied",
    "changed": "mail.updated", "file": "mail.updated", "trashed": "mail.deleted", "trash": "mail.deleted",
    "restored": "mail.restored", "deleted": "mail.purged", "purged": "mail.purged",
    **{bulk: "mail.updated" for bulk in ("read", "unread", "archive", "unarchive", "star", "unstar")},
    "watcher_add": "watcher.created", "watcher_edit": "watcher.updated", "watcher_del": "watcher.deleted",
    "ping": "watcher.pinged", "mailbox.create": "mailbox.created", "mailbox.update": "mailbox.updated",
    "mailbox.delete": "mailbox.deleted", "sender": "sender.updated", "settings": "settings.updated",
}
# Log lines from before 0.4.1 have the name inside their sentence.
SENTENCES = {"watcher_add": "Added watcher ", "watcher_edit": "Updated watcher ", "watcher_del": "Removed watcher ",
             "ping": "Pinged ", "mailbox.create": "Made mailbox ", "mailbox.update": "Changed mailbox ",
             "mailbox.delete": "Deleted mailbox ", "sender": "Changed sender "}
FOR_GOOD = ("deleted", "purged", "watcher_del", "mailbox.delete")     # what these removed is known for 30 days
KEPT_DAYS = 30
CHUNK = 300
GONE = "A mail"


def actor_type(a: Actor) -> str:
    if a.via in ("watcher", "system"):
        return "app"
    return "agent" if a.key_id is not None else "me"


def describe(r: dict[str, Any], mail: dict[str, Any] | None) -> tuple[str, str, str]:
    """Object, title and summary of a log line. `mail` is the mail it names, None when that is gone."""
    action, said, mid = r["action"], r["summary"], r["mail_id"]
    if EVENTS.get(action, "").startswith("mail."):
        obj = r["object"] or (f"mail:{mid}" if mid else "")
        if action in ("deleted", "purged"):
            return obj, GONE, "Removed for good"
        if mid and not mail:
            return obj, GONE, ""
        if mail and not r["title"]:
            return obj, *_old_mail(action, said, mail)
        if not mid and not r["title"]:                                # "Archive: 2 mails", "Auto-archived 3 old …"
            head, colon, count = said.partition(": ")
            return obj, count if colon else "Several mails", head
        return obj, r["title"], r["note"] or ""
    title = r["title"] or (said.removeprefix(SENTENCES[action]) if action in SENTENCES else "Settings")
    if not r["title"] and action == "watcher_add":
        title = title.rpartition(" (")[0]
    elif not r["title"] and action == "mailbox.update":
        title = title.partition(": ")[0]
    return r["object"] or "", title, r["note"] or ""


def _old_mail(action: str, said: str, mail: dict[str, Any]) -> tuple[str, str]:
    if action in ("sent", "folded"):
        name = mail["sender_name"]
        title = said.removeprefix(name + ": ")
        return title, f"From {name}" if action == "sent" else f"Came again from {name}"
    if action == "mail.to_mailbox":
        box, _, title = said.partition(": ")
        return title, box
    if action == "replied":
        return said.rpartition(" → ")[2], "Answered"
    if action == "changed":
        did, _, title = said.partition(": ")
        return title, did
    return said, {"trashed": "Moved to the trash"}.get(action, "")


def fetch(obj: str) -> dict[str, Any] | None:
    """Ping Mail's own MCP tool that shows more about an object."""
    what, _, i = obj.partition(":")
    if what == "mail" and i:
        return {"tool": "read_mail", "arguments": {"id": int(i)}}
    return {"tool": "list_watchers", "arguments": {}} if what == "watcher" else None


def wanted(kinds: str | Iterable[str] | None) -> list[str]:
    names = kinds.split(",") if isinstance(kinds, str) else kinds or []
    clean = [k.strip().lower().removeprefix(APP + ".") for k in names if k and k.strip()]
    return [f"{APP}.{k}" for k in clean if k != APP]


class Changes:
    def __init__(self, db: DB, tz: str, now: Any) -> None:
        self.db, self.tz, self.now = db, nt.zone(tz), now

    def list(self, uid: int, start: str | None = None, end: str | None = None, kinds: str | Iterable[str] | None = None,
             who: str | None = None, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        where, args = timewords.within(start, end, tz=self.tz, created="at", now=self.now())
        if cursor and not str(cursor).isdigit():
            raise Invalid("That cursor isn't one of ours. Start from the first page.")
        where += ["user_id=?", f"NOT (at<? AND action IN ({','.join('?' * len(FOR_GOOD))}))"]
        args += [uid, self.now() - KEPT_DAYS * 86400, *FOR_GOOD]
        below = int(cursor) if cursor else 1 << 62
        limit, names, who = max(1, min(200, limit)), wanted(kinds), (who or "").strip().lower()
        found: list[dict[str, Any]] = []
        while len(found) <= limit:
            rows = self.db.q(f"SELECT * FROM activity WHERE {' AND '.join(where)} AND id<? ORDER BY id DESC LIMIT ?",
                             (*args, below, CHUNK))
            for c in self._out(rows):
                if names and not any(c["kind"] == k or c["kind"].startswith(k + ".") for k in names):
                    continue
                if who and who not in (c["actor"]["type"], c["actor"]["name"].lower()):
                    continue
                found.append(c)
            if len(rows) < CHUNK:
                break
            below = rows[-1]["id"]
        page = found[:limit]
        return {"changes": page, "next_cursor": str(page[-1]["id"]) if len(found) > limit else None}

    def _out(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ids = list({r["mail_id"] for r in rows if r["mail_id"]})
        mails = {m["id"]: m for m in self.db.q(
            f"SELECT id, sender_name FROM mails WHERE id IN ({','.join('?' * len(ids)) or 'NULL'})", ids)}
        out = []
        for r in rows:
            obj, title, summary = describe(r, mails.get(r["mail_id"]))
            kind = r["actor_type"] or {"web": "me", "watcher": "app", "system": "app"}.get(r["via"], "agent")
            row = {"id": r["id"], "at": timewords.iso(r["at"], self.tz), "kind": f"{APP}.{EVENTS.get(r['action'], r['action'])}",
                   "object": obj, "title": title, "summary": summary,
                   "actor": {"type": kind, "name": r["who"], "via": "system" if kind == "app" else r["via"]}}
            if r["mails"]:
                row["mails"] = jload(r["mails"], [])
            out.append(row)
        return out
