"""Agent mailboxes: named addresses an agent reads, so you can write *to* an agent and get its answer back in the
same thread. This module also decides which threads a `send` key may read and write: its own mailboxes' threads
and the threads it started."""

from __future__ import annotations

import re
from typing import Any

from .db import Conflict, Forbidden, Invalid, NotFound, iso, together
from .deps import Actor

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
INBOX_LIMIT = 100

# A mailbox row plus its live reader: a revoked key no longer reads anything (`reader` is then NULL).
ROWS = ("SELECT b.*, k.id AS reader, k.name AS key_name FROM mailboxes b "
        "LEFT JOIN tokens k ON k.id = b.key_id AND k.kind = 'key' AND k.user_id = b.user_id WHERE b.user_id = ?")


def display_default(name: str) -> str:
    return name.replace("-", " ").title()


class Mailboxes:
    def __init__(self, store: Any) -> None:
        self.store = store
        self.db = store.db

    # ------------------------------------------------------------------ rows and output

    def row(self, uid: int, name: str) -> dict[str, Any]:
        b = self.db.one(ROWS + " AND b.name = ?", (uid, name))
        if not b:
            raise NotFound(f"No mailbox named {name}.")
        return b

    def out(self, b: dict[str, Any]) -> dict[str, Any]:
        uid, name = b["user_id"], b["name"]
        stats = self.db.one(
            "SELECT COUNT(DISTINCT t.id) AS threads, MAX(m.created_at) AS last_at, "
            "SUM(CASE WHEN m.from_kind = 'user' AND m.id > ? THEN 1 ELSE 0 END) AS unread "
            "FROM threads t LEFT JOIN mails m ON m.thread_id = t.id WHERE t.user_id = ? AND t.mailbox = ?",
            (b["read_cursor"], uid, name)) or {}
        return {
            "id": b["id"], "name": name, "display": b["display"] or display_default(name),
            "description": b["description"], "key_id": b["reader"], "key_name": b["key_name"] if b["reader"] else None,
            "created_at": iso(b["created_at"]), "updated_at": iso(b["updated_at"] or b["created_at"]), "last_mail_at": iso(stats.get("last_at")),
            "unread": int(stats.get("unread") or 0), "threads": int(stats.get("threads") or 0),
        }

    def list(self, uid: int, actor: Actor, start: str | None = None, end: str | None = None, by: str = "") -> list[dict[str, Any]]:
        more, args = self.store.within(start, end, by, "b.created_at", "COALESCE(b.updated_at, b.created_at)")
        rows = self.db.q(f"{ROWS}{more} ORDER BY b.name", (uid, *args))
        if actor.scope == "send":
            rows = [b for b in rows if b["reader"] == actor.key_id]
        return [self.out(b) for b in rows]

    def get(self, uid: int, name: str) -> dict[str, Any]:
        return self.out(self.row(uid, name))

    def unread_for_you(self, uid: int) -> dict[str, int]:
        """Per mailbox: agent mails in its threads you haven't read (for `counts.mailboxes`)."""
        rows = self.db.q(
            "SELECT b.name, (SELECT COUNT(*) FROM threads t JOIN mails m ON m.thread_id = t.id "
            "WHERE t.user_id = b.user_id AND t.mailbox = b.name AND m.from_kind != 'user' "
            "AND m.read_at IS NULL AND m.trashed_at IS NULL) AS n FROM mailboxes b WHERE b.user_id = ? ORDER BY b.name",
            (uid,))
        return {r["name"]: int(r["n"] or 0) for r in rows}

    # ------------------------------------------------------------------ permissions

    def may_write(self, uid: int, actor: Actor, thread: dict[str, Any]) -> bool:
        """Sessions, full and read keys pass; a send key only in its mailboxes' threads and threads it started."""
        if actor.scope != "send":
            return True
        if thread["key_id"] is not None and thread["key_id"] == actor.key_id:
            return True
        if not thread["mailbox"]:
            return False
        b = self.db.one(ROWS + " AND b.name = ?", (uid, thread["mailbox"]))
        return bool(b and b["reader"] == actor.key_id)

    def may_read_mail(self, uid: int, actor: Actor, mail: dict[str, Any]) -> bool:
        """For attachments: a send key may open files of mails it sent and of its mailboxes' threads."""
        if actor.scope != "send" or mail["key_id"] == actor.key_id:
            return True
        t = self.db.one("SELECT * FROM threads WHERE id = ?", (mail["thread_id"],))
        if not t or not t["mailbox"]:
            return False
        b = self.db.one(ROWS + " AND b.name = ?", (uid, t["mailbox"]))
        return bool(b and b["reader"] == actor.key_id)

    def reader_row(self, uid: int, name: str, actor: Actor) -> dict[str, Any]:
        """The mailbox if this caller may read its inbox: its reader key, a session or a full key."""
        b = self.row(uid, name)
        if actor.scope == "full" or (actor.key_id is not None and actor.key_id == b["reader"]):
            return b
        raise Forbidden(f"This key doesn't read mailbox {name}.")

    # ------------------------------------------------------------------ agents' mails

    def place(self, uid: int, actor: Actor, thread: str, mailbox: str, reply_to: int, t: float) -> tuple[int, int | None]:
        """The thread a new mail from an agent goes to, after the permission checks (call inside a transaction).
        Returns (thread id, id of your mail it answers or None)."""
        send = actor.scope == "send"
        if reply_to:
            m = self.db.one("SELECT id, thread_id, from_kind FROM mails WHERE id = ? AND user_id = ?", (reply_to, uid))
            if not m:
                raise NotFound("reply_to: no such mail.")
            th = self.db.one("SELECT * FROM threads WHERE id = ?", (m["thread_id"],))
            if not self.may_write(uid, actor, th):
                raise Forbidden("This key can't write to that thread.")
            if mailbox and th["mailbox"] != mailbox:
                raise Conflict(f"That mail isn't in mailbox {mailbox}.")
            return th["id"], m["id"] if m["from_kind"] == "user" else None
        if mailbox:
            b = self.row(uid, mailbox)
            if send and b["reader"] != actor.key_id:
                raise Forbidden(f"This key doesn't read mailbox {mailbox}.")
        th = self.db.one("SELECT * FROM threads WHERE user_id = ? AND key = ?", (uid, thread)) if thread else None
        if th is None:
            tid = self.db.x("INSERT INTO threads(user_id, key, created_at, mailbox, key_id) VALUES(?,?,?,?,?)",
                            (uid, thread or None, t, mailbox or None, actor.key_id)).lastrowid
            return tid, None
        if th["mailbox"] and not self.may_write(uid, actor, th):
            raise Forbidden("This key can't write to that thread.")
        if mailbox and th["mailbox"] != mailbox:
            if th["mailbox"]:
                raise Conflict(f"Thread {thread} belongs to mailbox {th['mailbox']}.")
            if send and th["key_id"] != actor.key_id:
                raise Forbidden("That thread was started by another key.")
            self.db.x("UPDATE threads SET mailbox = ? WHERE id = ?", (mailbox, th["id"]))
        return th["id"], None

    # ------------------------------------------------------------------ changes

    @together
    def put(self, uid: int, name: str, data: dict[str, Any], actor: Actor) -> tuple[dict[str, Any], bool]:
        """Creates or updates a mailbox. Returns (mailbox, created)."""
        if not NAME.match(name or ""):
            raise Invalid("A mailbox name is 1 to 40 lowercase letters, digits or dashes, starting with a letter or digit.")
        sets: dict[str, Any] = {}
        for field, limit in (("display", 60), ("description", 300)):
            if data.get(field) is not None:
                v = " ".join(str(data[field]).split())
                if len(v) > limit:
                    raise Invalid(f"Keep the {field} under {limit} characters.")
                sets[field] = v
        b = self.db.one(ROWS + " AND b.name = ?", (uid, name))
        if actor.scope == "send":
            if data.get("key_id") is not None and data["key_id"] != actor.key_id:
                raise Forbidden("A send key can only make itself the reader.")
            if b and b["reader"] not in (None, actor.key_id):
                raise Conflict(f"Mailbox {name} is read by another key.")
            sets["key_id"] = actor.key_id
        elif "key_id" in data:
            kid = data["key_id"]
            if kid is not None and not self.db.one("SELECT id FROM tokens WHERE id = ? AND user_id = ? AND kind = 'key'", (kid, uid)):
                raise NotFound("No such key.")
            sets["key_id"] = kid
        if b is None:
            bid = self.db.x("INSERT INTO mailboxes(user_id, name, display, description, key_id, created_at) VALUES(?,?,?,?,?,?)",
                            (uid, name, sets.get("display") or display_default(name), sets.get("description", ""),
                             sets.get("key_id"), self.store.now())).lastrowid
            self.store.log(uid, actor, "mailbox.create", None, f"Made mailbox {name}", obj=f"mailbox:{bid}", title=name)
        else:
            old = {"display": b["display"], "description": b["description"], "key_id": b["reader"]}
            sets = {k: v for k, v in sets.items() if old[k] != v}
            if sets:
                self.db.x(f"UPDATE mailboxes SET {', '.join(k + '=?' for k in sets)}, updated_at=? WHERE id = ?",
                          (*sets.values(), self.store.now(), b["id"]))
                self.store.log(uid, actor, "mailbox.update", None, f"Changed mailbox {name}: {', '.join(sets)}",
                               obj=f"mailbox:{b['id']}", title=name, note=f"Changed {', '.join(sets)}".replace("key_id", "its reader"))
        self.store.push_counts(uid)
        return self.get(uid, name), b is None

    @together
    def delete(self, uid: int, name: str, actor: Actor) -> None:
        b = self.row(uid, name)
        self.db.x("DELETE FROM mailboxes WHERE id = ?", (b["id"],))
        self.store.log(uid, actor, "mailbox.delete", None, f"Deleted mailbox {name}", obj=f"mailbox:{b['id']}", title=name)
        self.store.push_counts(uid)

    @together
    def write(self, uid: int, name: str, data: dict[str, Any], actor: Actor, at: float | None = None) -> dict[str, Any]:
        """A mail from you to a mailbox: a new thread of it, or (with thread_id) one of its threads. Never notifies."""
        s = self.store
        self.row(uid, name)
        tid = data.get("thread_id")
        first = None
        if tid is not None:
            th = self.db.one("SELECT * FROM threads WHERE id = ? AND user_id = ?", (tid, uid))
            if not th:
                raise NotFound("No such thread.")
            if th["mailbox"] != name:
                raise Conflict(f"That thread isn't in mailbox {name}.")
            first = self.db.val("SELECT subject FROM mails WHERE thread_id = ? ORDER BY id LIMIT 1", (tid,))
        subject = str(data.get("subject") or "").strip()
        if not subject and first:
            subject = first if first.lower().startswith("re:") else f"Re: {first}"
        subject, body = s.subject_body(subject, data.get("body"))
        files = s._decode_files(data.get("attachments"))
        user = self.db.one("SELECT name, email FROM users WHERE id = ?", (uid,)) or {"name": "", "email": "you"}
        n = at if at is not None else s.now()
        with self.db.tx():
            if tid is None:
                tid = self.db.x("INSERT INTO threads(user_id, created_at, mailbox) VALUES(?,?,?)", (uid, n, name)).lastrowid
            mid = self.db.x(
                "INSERT INTO mails(user_id, thread_id, from_kind, sender_name, subject, body, priority, priority_source, "
                "to_mailbox, created_at, updated_at, read_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (uid, tid, "user", user["name"] or user["email"].split("@")[0], subject, body, "normal", "user",
                 name, n, n, n)).lastrowid
            for fname, ftype, fdata in files:
                s._store_file(uid, mid, fname, ftype, fdata)
        s.log(uid, actor, "mail.to_mailbox", mid, f"To {name}: {subject}", title=subject, note=f"To {name}")
        s.changed(uid, [mid])
        s.poke(uid)
        return s.get(uid, mid)

    def inbox(self, uid: int, name: str, after: int) -> list[dict[str, Any]]:
        """Your mails in this mailbox's threads with id > after, oldest first. Moves the read cursor."""
        b = self.row(uid, name)
        rows = self.db.q(
            "SELECT m.* FROM mails m JOIN threads t ON t.id = m.thread_id WHERE m.user_id = ? AND t.mailbox = ? "
            "AND m.from_kind = 'user' AND m.id > ? ORDER BY m.id LIMIT ?", (uid, name, after or 0, INBOX_LIMIT))
        if rows and rows[-1]["id"] > b["read_cursor"]:
            self.db.x("UPDATE mailboxes SET read_cursor = ? WHERE id = ?", (rows[-1]["id"], b["id"]))
        return self.store.outs(rows)
