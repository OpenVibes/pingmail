"""Mailboxes: mails, threads, dedupe, attachments, views and counts, replies, labels, senders, settings,
the notification feed and the activity log. Every mailbox belongs to one account (`uid`)."""

from __future__ import annotations

import base64
import binascii
import mimetypes
import os
import re
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable

from . import notify as nt
from . import timewords
from .alerts import Notifier
from .changes import KEPT_DAYS, Changes, actor_type, describe, fetch
from .changes import EVENTS as CHANGE_EVENTS
from .db import DB, Forbidden, Invalid, NotFound, TooLarge, iso, jdump, jload, parse_iso, together
from .deps import Actor
from .mailboxes import Mailboxes

PRIORITIES = nt.PRIORITIES
KINDS = ("agent", "app", "watcher")
VIEWS = ("inbox", "needs", "starred", "snoozed", "archive", "trash", "sent", "all", "mailbox")
BULK = ("read", "unread", "archive", "unarchive", "star", "unstar", "trash")
MAX_SUBJECT = 200
MAX_BODY = 200 * 1024
MAX_FILES = 10
FEED_KEEP = 500
SAFE_TYPES = {"image/png": b"\x89PNG", "image/jpeg": b"\xff\xd8\xff", "image/gif": b"GIF8", "image/webp": b"RIFF",
              "application/pdf": b"%PDF", "text/plain": b""}
SENDERS = ("SELECT * FROM (SELECT s.*, COALESCE(s.created_at, (SELECT MIN(m.created_at) FROM mails m WHERE m.sender_id=s.id)) "
           "AS made, NULLIF(MAX(COALESCE(s.updated_at, 0), COALESCE(s.last_at, 0)), 0) AS touched FROM senders s) ")
UNHEARD = ("read", "unread", "ping", "deleted", "purged")      # never an alert: reading, heartbeats, emptying the trash
MIME = re.compile(r"^[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*$")


def plain_preview(md: str, n: int = 160) -> str:
    s = re.sub(r"```.*?```", " ", md or "", flags=re.S)
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"(^|\s)[#>*\-+]+\s", " ", s)
    s = re.sub(r"[*_`~]+", "", s)
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def safe_name(name: str) -> str:
    """A file name that's safe to show and to put in a Content-Disposition header."""
    name = unicodedata.normalize("NFC", str(name or "")).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '"<>:|?*;').strip(" .")
    if len(name) > 120:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: 110] + dot + ext[:9]) if dot and len(ext) <= 9 else name[:120]
    return name or "file"


def clean_type(declared: str, name: str) -> str:
    t = (declared or "").split(";")[0].strip().lower()
    if not MIME.match(t):
        t = (mimetypes.guess_type(name)[0] or "application/octet-stream").lower()
    return t[:100]


def serve_type(declared: str, head: bytes) -> str | None:
    """The real type to serve for safe files (magic bytes must match), else None (download as octet-stream)."""
    magic = SAFE_TYPES.get(declared)
    if magic is None:
        return None
    if declared == "image/webp" and head[8:12] != b"WEBP":
        return None
    if declared == "text/plain":
        return "text/plain; charset=utf-8"
    return declared if head.startswith(magic) else None


def _str_list(v: Any, what: str, max_items: int, max_len: int) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        v = [x for x in v.split(",")]
    if not isinstance(v, list):
        raise Invalid(f"{what} must be a list.")
    out: list[str] = []
    for x in v:
        s = str(x).strip()
        if not s:
            continue
        if len(s) > max_len:
            raise Invalid(f"Each of {what} may have at most {max_len} characters.")
        if s not in out:
            out.append(s)
    if len(out) > max_items:
        raise Invalid(f"At most {max_items} {what}.")
    return out


def clean_labels(v: Any) -> list[str]:
    return [x.lower() for x in _str_list(v, "labels", 20, 40)]


def clean_choices(v: Any) -> list[str]:
    return _str_list(v, "choices", 6, 40)


def clean_links(v: Any) -> list[dict[str, str]]:
    if not v:
        return []
    if not isinstance(v, list) or len(v) > 10:
        raise Invalid("links must be a list of at most 10 {label, url}.")
    out = []
    for x in v:
        if isinstance(x, str):
            x = {"url": x}
        if not isinstance(x, dict):
            raise Invalid("Each link is {label, url}.")
        url = str(x.get("url") or "").strip()
        if not re.match(r"^https?://[^\s]+$", url, re.I) or len(url) > 2000:
            raise Invalid("Links must be http(s) addresses.")
        out.append({"label": str(x.get("label") or url).strip()[:80], "url": url})
    return out


def clean_source(v: Any) -> dict[str, str] | None:
    if not v:
        return None
    if not isinstance(v, dict):
        raise Invalid("source must be an object such as {\"app\": \"…\", \"ref\": \"…\"}.")
    return {str(k)[:40]: str(val)[:200] for k, val in list(v.items())[:10]}


def clean_priority(v: Any, allow_auto: bool = True) -> str:
    p = (v or "auto") if allow_auto else v
    p = str(p).strip().lower()
    if p in PRIORITIES or (allow_auto and p == "auto"):
        return p
    raise Invalid("priority must be urgent, high, normal, low" + (" or auto." if allow_auto else "."))


class Store:
    def __init__(self, db: DB, data_dir: Path, *, bus: Any = None, waiters: Any = None, tz: str = "UTC",
                 max_attachment_mb: int = 10, trash_days: int = 30, clock: Callable[[], float] = time.time,
                 notifier: Notifier | None = None):
        self.db, self.bus, self.waiters, self.tz = db, bus, waiters, tz
        self.files = Path(data_dir) / "files"
        self.files.mkdir(parents=True, exist_ok=True)
        self.max_file = max_attachment_mb * 1024 * 1024
        self.trash_days = trash_days
        self.clock = clock
        self.zone = nt.zone(tz)
        self.notifier = notifier or Notifier("smartmail", db.path)
        self.changes = Changes(db, tz, clock)
        self.on_new_mail: Callable[[int], None] | None = None   # set by the AI lane
        self.boxes = Mailboxes(self)

    def now(self) -> float:
        return self.clock()

    # ------------------------------------------------------------------ settings

    def settings(self, uid: int) -> dict[str, Any]:
        return nt.merged(jload(self.db.val("SELECT data FROM settings WHERE user_id=?", (uid,)), {}))

    @together
    def patch_settings(self, uid: int, patch: dict[str, Any], actor: Actor | None = None) -> dict[str, Any]:
        new = nt.validate_patch(self.settings(uid), patch)
        self.db.x("INSERT INTO settings(user_id, data) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET data=excluded.data",
                  (uid, jdump(new)))
        if actor:
            self.log(uid, actor, "settings", None, "Changed notification settings", title="Settings",
                     note=f"Changed {', '.join(patch)}" if patch else "")
        return new

    def meta(self, uid: int) -> dict[str, Any]:
        return jload(self.db.val("SELECT meta FROM settings WHERE user_id=?", (uid,)), {})

    def set_meta(self, uid: int, **kw: Any) -> None:
        m = {**self.meta(uid), **kw}
        self.db.x("INSERT INTO settings(user_id, meta) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET meta=excluded.meta",
                  (uid, jdump(m)))

    # ------------------------------------------------------------------ senders

    @staticmethod
    def sender_out(s: dict[str, Any]) -> dict[str, Any]:
        return {"id": s["id"], "name": s["name"], "kind": s["kind"], "emoji": s["emoji"], "muted": bool(s["muted"]),
                "notify": s["notify"], "last_at": iso(s["last_at"]), "count": s["count"],
                "created_at": iso(s["made"]), "updated_at": iso(s["touched"])}

    def _sender(self, uid: int, name: str, kind: str) -> dict[str, Any]:
        s = self.db.one("SELECT * FROM senders WHERE user_id=? AND name=?", (uid, name))
        if s:
            return s
        self.db.x("INSERT INTO senders(user_id, name, kind, notify, created_at) VALUES(?,?,?,?,?)",
                  (uid, name, kind, self.settings(uid)["default_notify"], self.now()))
        return self.db.one("SELECT * FROM senders WHERE user_id=? AND name=?", (uid, name))  # type: ignore[return-value]

    def within(self, start: str | None, end: str | None, by: str | None, created: str = "created_at",
               updated: str = "updated_at") -> tuple[str, list[float]]:
        """A time range as ` AND …` for a query that has its WHERE already."""
        where, args = timewords.within(start, end, by, self.zone, created, updated, self.now())
        return "".join(f" AND {w}" for w in where), args

    def senders(self, uid: int, start: str | None = None, end: str | None = None, by: str = "") -> list[dict[str, Any]]:
        more, args = self.within(start, end, by, "made", "touched")
        return [self.sender_out(s) for s in
                self.db.q(f"{SENDERS} WHERE user_id=?{more} ORDER BY last_at DESC, id DESC", (uid, *args))]

    @together
    def patch_sender(self, uid: int, sid: int, data: dict[str, Any], actor: Actor) -> dict[str, Any]:
        s = self.db.one("SELECT * FROM senders WHERE id=? AND user_id=?", (sid, uid))
        if not s:
            raise NotFound("No such sender.")
        sets: dict[str, Any] = {}
        if data.get("muted") is not None:
            sets["muted"] = 1 if data["muted"] else 0
        if data.get("notify") is not None:
            if data["notify"] not in nt.NOTIFY_LEVELS:
                raise Invalid("notify must be urgent, high, normal, low or never.")
            sets["notify"] = data["notify"]
        if data.get("emoji") is not None:
            e = str(data["emoji"]).strip()
            if len(e) > 16:
                raise Invalid("Use a single emoji.")
            sets["emoji"] = e
        if sets:
            did = f"Changed {', '.join(sets)}"
            sets["updated_at"] = self.now()
            self.db.x(f"UPDATE senders SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), sid))
            self.log(uid, actor, "sender", None, f"Changed sender {s['name']}", obj=f"sender:{sid}", title=s["name"], note=did)
        return self.sender_out(self.db.one(f"{SENDERS} WHERE id=?", (sid,)))  # type: ignore[arg-type]

    # ------------------------------------------------------------------ output

    def _atts(self, ids: list[int]) -> dict[int, list[dict[str, Any]]]:
        out: dict[int, list[dict[str, Any]]] = {i: [] for i in ids}
        if not ids:
            return out
        q = ",".join("?" * len(ids))
        for a in self.db.q(f"SELECT id, mail_id, name, type, size FROM attachments WHERE mail_id IN ({q}) ORDER BY id", ids):
            out[a["mail_id"]].append({"id": a["id"], "name": a["name"], "type": a["type"], "size": a["size"]})
        return out

    def out(self, m: dict[str, Any], atts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        if atts is None:
            atts = self._atts([m["id"]])[m["id"]]
        frm: dict[str, Any] = {"kind": m["from_kind"], "name": m["sender_name"]}
        if m["key_id"] is not None:
            frm.update(key_id=m["key_id"], key_name=m["key_name"])
        mail = {
            "id": m["id"], "thread_id": m["thread_id"], "from": frm,
            "subject": m["subject"], "body": m["body"], "preview": plain_preview(m["body"]),
            "priority": m["priority"], "priority_source": m["priority_source"],
            "needs_reply": bool(m["needs_reply"]), "choices": jload(m["choices"], []), "replied": bool(m["replied"]),
            "labels": jload(m["labels"], []), "links": jload(m["links"], []), "attachments": atts,
            "source": jload(m["source"]), "count": m["count"], "ai": jload(m["ai"]),
            "created_at": iso(m["created_at"]), "updated_at": iso(m["updated_at"]), "read_at": iso(m["read_at"]),
            "starred": bool(m["starred"]), "archived": bool(m["archived"]),
            "snoozed_until": iso(m["snoozed_until"]), "trashed_at": iso(m["trashed_at"]),
        }
        mail["reply_to"] = m["reply_to"]
        if m["reply_to"] is not None and m["from_kind"] == "user":
            mail["choice"] = m["choice"]
        mail["to_mailbox"] = m["to_mailbox"]
        mail["mailbox"] = (m["thread_mailbox"] if "thread_mailbox" in m
                           else self.db.val("SELECT mailbox FROM threads WHERE id=?", (m["thread_id"],)))
        if m["trashed_at"] is not None:
            mail["deleted_at"] = mail["trashed_at"]
        if "thread_count" in m:
            mail["thread_count"] = m["thread_count"]
        return mail

    def outs(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        atts = self._atts([r["id"] for r in rows])
        tids = sorted({r["thread_id"] for r in rows})
        boxes: dict[int, str | None] = {}
        if tids:
            q = ",".join("?" * len(tids))
            boxes = {t["id"]: t["mailbox"] for t in self.db.q(f"SELECT id, mailbox FROM threads WHERE id IN ({q})", tids)}
        return [self.out({**r, "thread_mailbox": boxes.get(r["thread_id"])}, atts[r["id"]]) for r in rows]

    def row(self, uid: int, mid: int) -> dict[str, Any]:
        m = self.db.one("SELECT * FROM mails WHERE id=? AND user_id=?", (mid, uid))
        if not m:
            raise NotFound("No such mail.")
        return m

    def get(self, uid: int, mid: int) -> dict[str, Any]:
        return self.out(self.row(uid, mid))

    def thread(self, uid: int, mid: int) -> dict[str, Any]:
        m = self.row(uid, mid)
        rows = self.db.q("SELECT * FROM mails WHERE thread_id=? AND user_id=? ORDER BY created_at, id", (m["thread_id"], uid))
        return {"mail": self.out(m), "thread": self.outs(rows)}

    # ------------------------------------------------------------------ events

    def emit(self, uid: int, typ: str, payload: dict[str, Any], counts: bool = True) -> None:
        """Feed row (survives restarts, last 500 per account) + live stream event (+ fresh counts)."""
        t = self.now()
        self.db.x("INSERT INTO feed(user_id, at, type, data) VALUES(?,?,?,?)", (uid, t, typ, jdump(payload)))
        self.db.x("DELETE FROM feed WHERE user_id=? AND seq <= (SELECT seq FROM feed WHERE user_id=? "
                  "ORDER BY seq DESC LIMIT 1 OFFSET ?)", (uid, uid, FEED_KEEP))
        if self.bus:
            self.db.after(lambda: self.bus.publish(uid, typ, payload))
            if counts:
                self.push_counts(uid)

    def changed(self, uid: int, ids: list[int]) -> None:
        if ids:
            self.emit(uid, "changed", {"ids": ids})

    def push_counts(self, uid: int) -> None:
        if self.bus:
            self.db.after(lambda: self.bus.publish(uid, "counts", self.counts(uid)))

    def poke(self, uid: int) -> None:
        """Wake whoever waits for an answer, once it is saved."""
        if self.waiters:
            self.db.after(lambda: self.waiters.poke(uid))

    def feed(self, uid: int, since: int = 0) -> dict[str, Any]:
        top = self.db.val("SELECT MAX(seq) FROM feed WHERE user_id=?", (uid,), 0)
        if not since or since <= 0:
            return {"seq": top, "events": []}
        rows = self.db.q("SELECT * FROM feed WHERE user_id=? AND seq>? ORDER BY seq LIMIT ?", (uid, since, FEED_KEEP))
        return {"seq": top, "events": [{"seq": r["seq"], "at": iso(r["at"]), "type": r["type"], **jload(r["data"], {})}
                                       for r in rows]}

    @together
    def log(self, uid: int, actor: Actor, action: str, mail_id: int | None, summary: str, *, obj: str = "",
            title: str = "", note: str = "", mails: list[int] | None = None, quiet: bool = False) -> None:
        """Every change passes here. `summary` is the sentence of GET /activity; `obj`, `title` and `note` are for
        `changes`; `quiet` lines are only for `changes`."""
        row = {"user_id": uid, "at": self.now(), "who": actor.who[:80], "via": actor.via, "action": action,
               "mail_id": mail_id, "summary": summary[:300], "actor_type": actor_type(actor), "object": obj or None,
               "title": title[:200] or None, "note": note[:200] or None, "mails": jdump(mails) if mails else None,
               "quiet": 1 if quiet else None}
        self.db.x(f"INSERT INTO activity({', '.join(row)}) VALUES({', '.join('?' * len(row))})", tuple(row.values()))
        if self.notifier.enabled and action not in UNHEARD and note not in ("Read", "Unread"):
            self._alert(uid, row)

    def _alert(self, uid: int, row: dict[str, Any]) -> None:
        """Tell Pingdesk, about the owner's inbox only, and never about mails that Pingdesk sent or their threads."""
        if self.db.val("SELECT role FROM users WHERE id=?", (uid,)) != "owner":
            return
        ids = jload(row["mails"], []) or ([row["mail_id"]] if row["mail_id"] else [])
        if ids and self._from_pingdesk(ids):
            return
        mail = self.db.one("SELECT id, sender_name, from_kind FROM mails WHERE id=?", (row["mail_id"],)) if row["mail_id"] else None
        obj, title, note = describe(row, mail)
        act = row["action"] == "replied" and row["actor_type"] == "me" and bool(mail) and mail["from_kind"] == "agent"
        kind = row["actor_type"]
        self.notifier.enqueue(self.db.conn(), kind=f"smartmail.{CHANGE_EVENTS.get(row['action'], row['action'])}", object=obj,
                              summary=f"{title}: {note}" if note else title,
                              actor={"type": kind, "name": row["who"], "via": "system" if kind == "app" else row["via"]},
                              needs="agent" if act else "info", priority="normal" if act else "low", fetch=fetch(obj),
                              at=timewords.iso(row["at"], self.zone))
        self.db.after(self.notifier.wake)

    def _from_pingdesk(self, ids: list[int]) -> bool:
        q = ",".join("?" * len(ids))
        return bool(self.db.val(
            f"SELECT 1 FROM mails WHERE thread_id IN (SELECT thread_id FROM mails WHERE id IN ({q})) AND "
            "(dedupe LIKE 'pingdesk:%' OR lower(json_extract(source, '$.app'))='pingdesk') LIMIT 1", ids))

    def activity(self, uid: int, limit: int = 50, start: str | None = None, end: str | None = None) -> list[dict[str, Any]]:
        more, args = self.within(start, end, None, "at")
        rows = self.db.q(f"SELECT * FROM activity WHERE user_id=? AND quiet IS NULL{more} ORDER BY id DESC LIMIT ?",
                         (uid, *args, max(1, min(500, limit))))
        return [{"id": r["id"], "at": iso(r["at"]), "who": r["who"], "via": r["via"], "action": r["action"],
                 "mail_id": r["mail_id"], "summary": r["summary"]} for r in rows]

    # ------------------------------------------------------------------ create

    def _decode_files(self, files: Any) -> list[tuple[str, str, bytes]]:
        if not files:
            return []
        if not isinstance(files, list):
            raise Invalid("attachments must be a list of {name, type, data_base64}.")
        if len(files) > MAX_FILES:
            raise Invalid(f"At most {MAX_FILES} attachments.")
        out = []
        for f in files:
            if not isinstance(f, dict):
                raise Invalid("Each attachment is {name, type, data_base64}.")
            raw = f.get("data_base64") or ""
            if len(raw) > self.max_file * 4 // 3 + 8:
                raise TooLarge(f"Each attachment may be at most {self.max_file // 1048576} MB.")
            try:
                data = base64.b64decode(raw, validate=True)
            except (binascii.Error, ValueError) as e:
                raise Invalid("data_base64 isn't valid base64.") from e
            name = safe_name(f.get("name") or "file")
            out.append((name, clean_type(f.get("type") or "", name), data))
        for _, _, data in out:
            if len(data) > self.max_file:
                raise TooLarge(f"Each attachment may be at most {self.max_file // 1048576} MB.")
        return out

    def _store_file(self, uid: int, mid: int, name: str, typ: str, data: bytes) -> int:
        aid = self.db.x("INSERT INTO attachments(user_id, mail_id, name, type, size, created_at) VALUES(?,?,?,?,?,?)",
                        (uid, mid, name, typ, len(data), self.now())).lastrowid
        tmp = self.files / f".{aid}.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, self.files / str(aid))
        return aid

    @staticmethod
    def subject_body(subject: Any, body: Any) -> tuple[str, str]:
        subject = " ".join(str(subject or "").split())
        if not subject:
            raise Invalid("A mail needs a subject.")
        if len(subject) > MAX_SUBJECT:
            raise Invalid(f"Keep the subject under {MAX_SUBJECT} characters.")
        body = str(body or "")
        if len(body.encode("utf-8")) > MAX_BODY:
            raise TooLarge("The body may be at most 200 KB.")
        return subject, body

    @together
    def create_mail(self, uid: int, data: dict[str, Any], actor: Actor, *, at: float | None = None,
                    system: bool = False) -> dict[str, Any]:
        """Returns {mail, deduped, notify}. `data` uses the field names of POST /mails."""
        subject, body = self.subject_body(data.get("subject"), data.get("body"))
        prio = clean_priority(data.get("priority"))
        labels, links = clean_labels(data.get("labels")), clean_links(data.get("links"))
        choices, source = clean_choices(data.get("choices")), clean_source(data.get("source"))
        thread = str(data.get("thread") or "").strip()
        dedupe = str(data.get("dedupe") or "").strip()
        if len(thread) > 120 or len(dedupe) > 120:
            raise Invalid("thread and dedupe may have at most 120 characters.")
        mailbox = str(data.get("mailbox") or "").strip()
        try:
            reply_to = int(data.get("reply_to") or 0)
        except (TypeError, ValueError) as e:
            raise Invalid("reply_to must be a mail id.") from e
        files = self._decode_files(data.get("attachments"))
        if system:
            kind = "system"
        elif actor.via == "watcher":
            kind = "watcher"
        else:
            kind = data.get("kind") or "agent"
            if kind not in KINDS:
                raise Invalid("kind must be agent, app or watcher.")
        name = " ".join(str(data.get("sender") or actor.key_name or actor.who or "Unknown").split())[:80] or "Unknown"
        needs_reply = bool(data.get("needs_reply")) or bool(choices)
        priority, psrc = ("normal", "ai") if prio == "auto" else (prio, "sender")
        t = at if at is not None else self.now()
        with self.db.tx():
            sender = self._sender(uid, name, kind)
            self.db.x("UPDATE senders SET last_at=?, count=count+1 WHERE id=?", (t, sender["id"]))
            existing, answers = None, None
            if dedupe:
                existing = self.db.one(
                    "SELECT * FROM mails WHERE user_id=? AND dedupe=? AND archived=0 AND trashed_at IS NULL "
                    "AND updated_at>=? ORDER BY id DESC LIMIT 1", (uid, dedupe, t - 86400))
            if existing:
                mid = existing["id"]
                self.db.x("UPDATE mails SET subject=?, body=?, priority=?, priority_source=?, count=count+1, updated_at=?, "
                          "read_at=NULL, links=CASE WHEN ?='[]' THEN links ELSE ? END WHERE id=?",
                          (subject, body, priority, psrc, t, jdump(links), jdump(links), mid))
            else:
                tid, answers = self.boxes.place(uid, actor, thread, mailbox, reply_to, t)
                mid = self.db.x(
                    "INSERT INTO mails(user_id, thread_id, from_kind, sender_name, sender_id, key_id, key_name, subject, body, "
                    "priority, priority_source, needs_reply, choices, labels, links, source, dedupe, created_at, updated_at, "
                    "archived, reply_to) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (uid, tid, kind, name, sender["id"], actor.key_id, actor.key_name, subject, body, priority, psrc,
                     1 if needs_reply else 0, jdump(choices), jdump(labels), jdump(links),
                     jdump(source) if source else None, dedupe or None, t, t, 1 if sender["muted"] else 0,
                     reply_to or None)).lastrowid
                if answers:
                    self.db.x("UPDATE mails SET replied=1 WHERE id=?", (answers,))
            for fname, ftype, fdata in files:
                self._store_file(uid, mid, fname, ftype, fdata)
        mail = self.get(uid, mid)
        decision = nt.decide(priority, sender, self.settings(uid), t, self.tz)
        self.emit(uid, "mail", {"mail": mail, "notify": decision, "new": existing is None})
        if not existing and answers:
            self.changed(uid, [answers])
        self.log(uid, actor, "folded" if existing else "sent", mid,
                 f"{name}: {subject}", title=subject, note=f"Came again from {name}" if existing else f"From {name}")
        if self.on_new_mail and not system and (psrc == "ai" or len(body) > 280):
            self.db.after(lambda: self._ask_model(mid))
        out = {"mail": mail, "deduped": existing is not None, "notify": decision}
        return out

    def _ask_model(self, mid: int) -> None:
        try:
            self.on_new_mail(mid)  # type: ignore[misc]
        except Exception:  # noqa: BLE001 - the model never blocks a send
            pass

    @together
    def add_attachment(self, uid: int, mid: int, name: str, typ: str, data: bytes, actor: Actor,
                       only_key: int | None = None) -> dict[str, Any]:
        m = self.row(uid, mid)
        if only_key is not None and m["key_id"] != only_key:
            raise Forbidden("A send key can only add files to mails it sent.")
        if len(data) > self.max_file:
            raise TooLarge(f"Each attachment may be at most {self.max_file // 1048576} MB.")
        if self.db.val("SELECT COUNT(*) FROM attachments WHERE mail_id=?", (mid,), 0) >= MAX_FILES:
            raise Invalid(f"At most {MAX_FILES} attachments per mail.")
        name = safe_name(name)
        self._store_file(uid, mid, name, clean_type(typ, name), data)
        self.log(uid, actor, "file", mid, "Added a file", title=m["subject"], note="Added a file", quiet=True)
        self.changed(uid, [mid])
        return self.get(uid, mid)

    def attachment(self, uid: int, aid: int) -> tuple[dict[str, Any], Path]:
        a = self.db.one("SELECT * FROM attachments WHERE id=? AND user_id=?", (aid, uid))
        path = self.files / str(aid)
        if not a or not path.is_file():
            raise NotFound("No such attachment.")
        return a, path

    # ------------------------------------------------------------------ views

    def _view_sql(self, view: str, now: float) -> tuple[str, list[Any]]:
        inbox = "m.trashed_at IS NULL AND m.archived=0 AND (m.snoozed_until IS NULL OR m.snoozed_until<=?) AND m.from_kind!='user'"
        if view == "inbox":
            return inbox, [now]
        if view == "needs":
            return f"{inbox} AND ((m.needs_reply=1 AND m.replied=0) OR (m.priority='urgent' AND m.read_at IS NULL))", [now]
        if view == "starred":
            return "m.trashed_at IS NULL AND m.starred=1", []
        if view == "snoozed":
            return "m.trashed_at IS NULL AND m.snoozed_until>?", [now]
        if view == "archive":
            return "m.trashed_at IS NULL AND m.archived=1", []
        if view == "trash":
            return "m.trashed_at IS NOT NULL", []
        if view == "sent":
            return "m.trashed_at IS NULL AND m.from_kind='user'", []
        if view in ("all", "mailbox"):
            return "m.trashed_at IS NULL", []
        raise Invalid("view must be one of " + ", ".join(VIEWS) + ".")

    @staticmethod
    def fts_query(q: str) -> str:
        words = re.findall(r"[\w@.\-]+", q or "", flags=re.UNICODE)
        return " ".join('"' + w.replace('"', "") + '"*' for w in words[:12])

    def list(self, uid: int, view: str = "inbox", q: str = "", label: str = "", sender: str = "", priority: str = "",
             unread: int = 0, limit: int = 50, before: int | None = None, mailbox: str = "",
             start: str | None = None, end: str | None = None, by: str = "") -> list[dict[str, Any]]:
        now = self.now()
        where, args = self._view_sql(view or "inbox", now)
        sql = f"SELECT m.* FROM mails m WHERE m.user_id=? AND {where}"
        args = [uid, *args]
        if view == "mailbox":
            # one row per thread of the mailbox: its latest mail, plus how many mails the thread has
            if not mailbox:
                raise Invalid("view=mailbox needs mailbox=<name>.")
            sql = ("SELECT m.*, (SELECT COUNT(*) FROM mails x WHERE x.thread_id=m.thread_id AND x.trashed_at IS NULL) "
                   "AS thread_count FROM mails m JOIN threads t ON t.id=m.thread_id "
                   f"WHERE m.user_id=? AND t.mailbox=? AND {where} AND m.id=(SELECT x.id FROM mails x "
                   "WHERE x.thread_id=m.thread_id AND x.trashed_at IS NULL ORDER BY x.updated_at DESC, x.id DESC LIMIT 1)")
            args = [uid, mailbox, *args[1:]]
        if q and q.strip():
            fq = self.fts_query(q)
            if not fq:
                return []
            sql += " AND m.id IN (SELECT rowid FROM mails_fts WHERE mails_fts MATCH ?)"
            args.append(fq)
        if label:
            sql += " AND EXISTS (SELECT 1 FROM json_each(m.labels) WHERE value=?)"
            args.append(label.strip().lower())
        if sender:
            sql += " AND m.sender_name=?"
            args.append(sender)
        if priority:
            sql += " AND m.priority=?"
            args.append(clean_priority(priority, allow_auto=False))
        if unread:
            sql += " AND m.read_at IS NULL"
        more, times = self.within(start, end, by, "m.created_at", "m.updated_at")
        sql, args = sql + more, args + times
        if before:
            b = self.db.one("SELECT updated_at FROM mails WHERE id=? AND user_id=?", (before, uid))
            if b:
                sql += " AND (m.updated_at < ? OR (m.updated_at = ? AND m.id < ?))"
                args += [b["updated_at"], b["updated_at"], before]
        sql += " ORDER BY m.updated_at DESC, m.id DESC LIMIT ?"
        args.append(max(1, min(200, int(limit or 50))))
        return self.outs(self.db.q(sql, args))

    def counts(self, uid: int) -> dict[str, Any]:
        now = self.now()
        inbox, _ = self._view_sql("inbox", now)
        needs, _ = self._view_sql("needs", now)
        r = self.db.one(
            f"SELECT SUM(CASE WHEN {inbox} THEN 1 ELSE 0 END) AS inbox, "
            f"SUM(CASE WHEN {inbox} AND m.read_at IS NULL THEN 1 ELSE 0 END) AS unread, "
            f"SUM(CASE WHEN {needs} THEN 1 ELSE 0 END) AS needs, "
            "SUM(CASE WHEN m.trashed_at IS NULL AND m.starred=1 THEN 1 ELSE 0 END) AS starred, "
            "SUM(CASE WHEN m.trashed_at IS NULL AND m.snoozed_until>? THEN 1 ELSE 0 END) AS snoozed "
            "FROM mails m WHERE m.user_id=?", (now, now, now, now, uid)) or {}
        out: dict[str, Any] = {k: int(r.get(k) or 0) for k in ("inbox", "unread", "needs", "starred", "snoozed")}
        out["mailboxes"] = self.boxes.unread_for_you(uid)
        return out

    def labels(self, uid: int) -> list[dict[str, Any]]:
        rows = self.db.q("SELECT j.value AS name, COUNT(*) AS count, SUM(CASE WHEN m.read_at IS NULL THEN 1 ELSE 0 END) AS unread "
                         "FROM mails m, json_each(m.labels) j WHERE m.user_id=? AND m.trashed_at IS NULL "
                         "GROUP BY j.value ORDER BY count DESC, name", (uid,))
        return [{"name": r["name"], "count": r["count"], "unread": r["unread"] or 0} for r in rows]

    def label_names(self, uid: int) -> set[str]:
        return {r["name"] for r in self.labels(uid)}

    # ------------------------------------------------------------------ changes

    @together
    def patch(self, uid: int, mid: int, data: dict[str, Any], actor: Actor) -> dict[str, Any]:
        m = self.row(uid, mid)
        sets: dict[str, Any] = {}
        did = []
        if data.get("read") is not None:
            sets["read_at"] = (m["read_at"] or self.now()) if data["read"] else None
            did.append("read" if data["read"] else "unread")
        if data.get("starred") is not None:
            sets["starred"] = 1 if data["starred"] else 0
            did.append("starred" if data["starred"] else "unstarred")
        if data.get("archived") is not None:
            sets["archived"] = 1 if data["archived"] else 0
            did.append("archived" if data["archived"] else "unarchived")
        if "snoozed_until" in data:
            sets["snoozed_until"] = parse_iso(data["snoozed_until"])
            did.append("snoozed" if sets["snoozed_until"] else "unsnoozed")
        if data.get("priority") is not None:
            sets["priority"] = clean_priority(data["priority"], allow_auto=False)
            sets["priority_source"] = "user"
            did.append(f"priority {sets['priority']}")
        if data.get("labels") is not None:
            sets["labels"] = jdump(clean_labels(data["labels"]))
            did.append("labels")
        if sets:
            self.db.x(f"UPDATE mails SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), mid))
            self.log(uid, actor, "changed", mid, f"{', '.join(did).capitalize()}: {m['subject']}",
                     title=m["subject"], note=", ".join(did).capitalize())
            self.changed(uid, [mid])
        return self.get(uid, mid)

    @together
    def bulk(self, uid: int, ids: list[int], action: str, actor: Actor) -> int:
        if action not in BULK:
            raise Invalid("action must be one of " + ", ".join(BULK) + ".")
        ids = [int(i) for i in ids][:1000]
        if not ids:
            return 0
        n = self.now()
        sql = {"read": "read_at=COALESCE(read_at, ?)", "unread": "read_at=NULL", "archive": "archived=1",
               "unarchive": "archived=0", "star": "starred=1", "unstar": "starred=0", "trash": "trashed_at=COALESCE(trashed_at, ?)"}[action]
        q = ",".join("?" * len(ids))
        args = ([n] if "?" in sql else []) + [uid, *ids]
        mine = [r["id"] for r in self.db.q(f"SELECT id FROM mails WHERE user_id=? AND id IN ({q})", [uid, *ids])]
        changed = self.db.x(f"UPDATE mails SET {sql} WHERE user_id=? AND id IN ({q})", args).rowcount
        if changed:
            self.log(uid, actor, action, None, f"{action.capitalize()}: {changed} mail{'s' if changed != 1 else ''}",
                     title=f"{changed} mail{'s' if changed != 1 else ''}", mails=mine,
                     note={"trash": "Moved to the trash"}.get(action, action.capitalize()))
            self.changed(uid, mine)
        return changed

    @together
    def trash(self, uid: int, mid: int, actor: Actor) -> None:
        m = self.row(uid, mid)
        if m["trashed_at"] is None:
            self.db.x("UPDATE mails SET trashed_at=? WHERE id=?", (self.now(), mid))
            self.log(uid, actor, "trashed", mid, m["subject"], title=m["subject"], note="Moved to the trash")
            self.changed(uid, [mid])

    @together
    def restore(self, uid: int, mid: int, actor: Actor) -> dict[str, Any]:
        m = self.row(uid, mid)
        if m["trashed_at"] is not None:
            self.db.x("UPDATE mails SET trashed_at=NULL WHERE id=?", (mid,))
            self.log(uid, actor, "restored", mid, m["subject"], title=m["subject"], note="Taken out of the trash")
            self.changed(uid, [mid])
        return self.get(uid, mid)

    def _purge(self, ids: list[int]) -> None:
        if not ids:
            return
        q = ",".join("?" * len(ids))
        for a in self.db.q(f"SELECT id FROM attachments WHERE mail_id IN ({q})", ids):
            (self.files / str(a["id"])).unlink(missing_ok=True)
        with self.db.tx():
            self.db.x(f"DELETE FROM attachments WHERE mail_id IN ({q})", ids)
            self.db.x(f"DELETE FROM mails WHERE id IN ({q})", ids)

    @together
    def delete_forever(self, uid: int, mid: int, actor: Actor) -> None:
        m = self.row(uid, mid)
        if m["trashed_at"] is None:
            raise Invalid("Move it to the trash first.")
        self._purge([mid])
        self.log(uid, actor, "deleted", None, m["subject"], obj=f"mail:{mid}")
        self.changed(uid, [mid])

    # ------------------------------------------------------------------ replies

    @together
    def reply(self, uid: int, mid: int, text: str | None, choice: str | None, actor: Actor) -> dict[str, Any]:
        m = self.row(uid, mid)
        text = (text or "").strip()
        choice = (choice or "").strip() or None
        if not text and not choice:
            raise Invalid("Write a reply or pick a choice.")
        if len(text.encode("utf-8")) > MAX_BODY:
            raise TooLarge("The reply may be at most 200 KB.")
        choices = jload(m["choices"], [])
        if choice and choice not in choices:
            raise Invalid("That isn't one of the mail's choices.")
        user = self.db.one("SELECT name, email FROM users WHERE id=?", (uid,)) or {"name": "", "email": "you"}
        n = self.now()
        subject = m["subject"] if m["subject"].lower().startswith("re:") else f"Re: {m['subject']}"
        with self.db.tx():
            rid = self.db.x(
                "INSERT INTO mails(user_id, thread_id, from_kind, sender_name, subject, body, priority, priority_source, "
                "reply_to, choice, created_at, updated_at, read_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (uid, m["thread_id"], "user", user["name"] or user["email"].split("@")[0], subject[:MAX_SUBJECT],
                 text or choice, "normal", "user", mid, choice, n, n, n)).lastrowid
            self.db.x("UPDATE mails SET replied=1, read_at=COALESCE(read_at, ?) WHERE id=?", (n, mid))
        self.log(uid, actor, "replied", mid, f"{choice or text[:120]} → {m['subject']}", title=m["subject"],
                 note="Answered")
        self.changed(uid, [mid, rid])
        self.poke(uid)
        return self.get(uid, rid)

    def replies(self, uid: int, mid: int, after: int = 0) -> list[dict[str, Any]]:
        self.row(uid, mid)
        return self.outs(self.db.q("SELECT * FROM mails WHERE user_id=? AND reply_to=? AND from_kind='user' AND id>? ORDER BY id",
                                   (uid, mid, after or 0)))

    @staticmethod
    def reply_slim(r: dict[str, Any]) -> dict[str, Any]:
        return {"id": r["id"], "text": "" if r.get("choice") and r["body"] == r["choice"] else r["body"],
                "choice": r.get("choice"), "at": r["created_at"]}

    # ------------------------------------------------------------------ housekeeping

    @together
    def purge_trash(self) -> int:
        rows = self.db.q("SELECT id, user_id FROM mails WHERE trashed_at IS NOT NULL AND trashed_at < ?",
                         (self.now() - self.trash_days * 86400,))
        self._purge([r["id"] for r in rows])
        for r in rows:
            self.log(r["user_id"], Actor("Ping Mail", "system"), "purged", None, "", obj=f"mail:{r['id']}", quiet=True)
        return len(rows)

    @together
    def auto_archive(self) -> int:
        """Read low-priority mail older than each account's `auto_archive_low_days` moves to Archive."""
        total = 0
        for u in self.db.q("SELECT id FROM users"):
            days = self.settings(u["id"])["auto_archive_low_days"]
            if not days:
                continue
            ids = [r["id"] for r in self.db.q(
                "SELECT id FROM mails WHERE user_id=? AND priority='low' AND archived=0 AND trashed_at IS NULL "
                "AND from_kind!='user' AND read_at IS NOT NULL AND starred=0 AND updated_at < ?",
                (u["id"], self.now() - days * 86400))]
            if ids:
                q = ",".join("?" * len(ids))
                self.db.x(f"UPDATE mails SET archived=1 WHERE id IN ({q})", ids)
                self.log(u["id"], Actor("Ping Mail", "system"), "archive", None, f"Auto-archived {len(ids)} old low-priority mail",
                         title=f"{len(ids)} mail{'s' if len(ids) != 1 else ''}", note="Archived, old and low priority", mails=ids)
                self.changed(u["id"], ids)
                total += len(ids)
        return total

    def wake_snoozed(self, since: float) -> int:
        """Tells clients about mails whose snooze ended since `since` (they're back in the Inbox)."""
        n = 0
        for r in self.db.q("SELECT user_id, GROUP_CONCAT(id) AS ids FROM mails WHERE snoozed_until > ? AND snoozed_until <= ? "
                           "AND trashed_at IS NULL GROUP BY user_id", (since, self.now())):
            ids = [int(i) for i in r["ids"].split(",")]
            self.changed(r["user_id"], ids)
            n += len(ids)
        return n

    def prune(self) -> None:
        """The log keeps 2,000 lines per account, and everything from the last 30 days."""
        old = self.now() - KEPT_DAYS * 86400
        self.db.x("DELETE FROM activity WHERE quiet=1 AND at<?", (old,))
        for u in self.db.q("SELECT id FROM users"):
            self.db.x("DELETE FROM activity WHERE user_id=? AND at<? AND id <= (SELECT id FROM activity WHERE user_id=? "
                      "ORDER BY id DESC LIMIT 1 OFFSET 2000)", (u["id"], old, u["id"]))
