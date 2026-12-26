"""SQLite storage: one file, WAL mode, a connection per thread, a schema version table, FTS5 for search."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from functools import wraps
from typing import Any, Callable, Iterator

from .alerts import init_outbox

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  password TEXT,
  role TEXT NOT NULL DEFAULT 'member',          -- owner | member
  created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tokens(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                           -- session | key
  name TEXT NOT NULL DEFAULT '',
  prefix TEXT NOT NULL,
  hash TEXT UNIQUE NOT NULL,
  scope TEXT NOT NULL DEFAULT 'full',           -- full | send | read
  created_at REAL NOT NULL, last_used_at REAL, expires_at REAL
);
CREATE INDEX IF NOT EXISTS tokens_user ON tokens(user_id);

CREATE TABLE IF NOT EXISTS threads(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  key TEXT,                                     -- the sender's thread string, NULL for one-off threads
  created_at REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS threads_key ON threads(user_id, key) WHERE key IS NOT NULL;

CREATE TABLE IF NOT EXISTS senders(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'agent',
  emoji TEXT NOT NULL DEFAULT '',
  muted INTEGER NOT NULL DEFAULT 0,
  notify TEXT NOT NULL DEFAULT 'high',
  last_at REAL, count INTEGER NOT NULL DEFAULT 0,
  UNIQUE(user_id, name)
);

CREATE TABLE IF NOT EXISTS mails(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  thread_id INTEGER NOT NULL,
  from_kind TEXT NOT NULL,
  sender_name TEXT NOT NULL,
  sender_id INTEGER,
  key_id INTEGER, key_name TEXT,
  subject TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  priority TEXT NOT NULL DEFAULT 'normal',
  priority_source TEXT NOT NULL DEFAULT 'sender',
  needs_reply INTEGER NOT NULL DEFAULT 0,
  choices TEXT NOT NULL DEFAULT '[]',
  replied INTEGER NOT NULL DEFAULT 0,
  labels TEXT NOT NULL DEFAULT '[]',
  links TEXT NOT NULL DEFAULT '[]',
  source TEXT,
  dedupe TEXT,
  count INTEGER NOT NULL DEFAULT 1,
  ai TEXT,
  reply_to INTEGER,                             -- for your replies: the mail answered
  choice TEXT,                                  -- for your replies: the quick answer picked
  created_at REAL NOT NULL, updated_at REAL NOT NULL,
  read_at REAL, starred INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0,
  snoozed_until REAL, trashed_at REAL
);
CREATE INDEX IF NOT EXISTS mails_user_upd ON mails(user_id, updated_at, id);
CREATE INDEX IF NOT EXISTS mails_thread ON mails(thread_id, id);
CREATE INDEX IF NOT EXISTS mails_reply_to ON mails(reply_to, id);
CREATE INDEX IF NOT EXISTS mails_dedupe ON mails(user_id, dedupe);

CREATE VIRTUAL TABLE IF NOT EXISTS mails_fts USING fts5(subject, body, sender, labels);
CREATE TRIGGER IF NOT EXISTS mails_ai AFTER INSERT ON mails BEGIN
  INSERT INTO mails_fts(rowid, subject, body, sender, labels) VALUES (new.id, new.subject, new.body, new.sender_name, new.labels);
END;
CREATE TRIGGER IF NOT EXISTS mails_ad AFTER DELETE ON mails BEGIN
  DELETE FROM mails_fts WHERE rowid = old.id;
END;
CREATE TRIGGER IF NOT EXISTS mails_au AFTER UPDATE OF subject, body, sender_name, labels ON mails BEGIN
  DELETE FROM mails_fts WHERE rowid = old.id;
  INSERT INTO mails_fts(rowid, subject, body, sender, labels) VALUES (new.id, new.subject, new.body, new.sender_name, new.labels);
END;

CREATE TABLE IF NOT EXISTS attachments(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  mail_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  type TEXT NOT NULL,
  size INTEGER NOT NULL,
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS attachments_mail ON attachments(mail_id);

CREATE TABLE IF NOT EXISTS feed(
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  at REAL NOT NULL,
  type TEXT NOT NULL,
  data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS feed_user ON feed(user_id, seq);

CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  at REAL NOT NULL, who TEXT NOT NULL DEFAULT '', via TEXT NOT NULL DEFAULT 'web',
  action TEXT NOT NULL, mail_id INTEGER, summary TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS activity_user ON activity(user_id, id);

CREATE TABLE IF NOT EXISTS settings(
  user_id INTEGER PRIMARY KEY,
  data TEXT NOT NULL DEFAULT '{}',
  meta TEXT NOT NULL DEFAULT '{}'               -- server bookkeeping, e.g. the last digest date
);

CREATE TABLE IF NOT EXISTS watchers(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  config TEXT NOT NULL DEFAULT '{}',
  interval_s INTEGER NOT NULL DEFAULT 1800,
  priority TEXT NOT NULL DEFAULT 'low',
  labels TEXT NOT NULL DEFAULT '[]',
  enabled INTEGER NOT NULL DEFAULT 1,
  last_run_at REAL, last_ok INTEGER, last_error TEXT NOT NULL DEFAULT '', last_note TEXT NOT NULL DEFAULT '',
  next_run_at REAL, found INTEGER NOT NULL DEFAULT 0,
  fails INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL DEFAULT '{}',              -- seen ids, last text, down/quiet flags, last ping
  created_at REAL NOT NULL
);
"""

# Schema 2 (0.3.0): agent mailboxes. Applied in place to older databases.
MIGRATE_2 = """
CREATE TABLE IF NOT EXISTS mailboxes(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  display TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  key_id INTEGER,                               -- the key that reads it (NULL: only sessions and full keys)
  read_cursor INTEGER NOT NULL DEFAULT 0,       -- highest mail id the reader fetched from its inbox
  created_at REAL NOT NULL,
  UNIQUE(user_id, name)
);
ALTER TABLE threads ADD COLUMN mailbox TEXT;    -- the mailbox name, kept as plain text if the mailbox is deleted
ALTER TABLE threads ADD COLUMN key_id INTEGER;  -- the key that started the thread
ALTER TABLE mails ADD COLUMN to_mailbox TEXT;   -- set on mails you wrote to a mailbox
CREATE INDEX IF NOT EXISTS threads_mailbox ON threads(user_id, mailbox);
UPDATE threads SET key_id = (SELECT m.key_id FROM mails m WHERE m.thread_id = threads.id ORDER BY m.id LIMIT 1);
"""

# Columns that came with 0.4.1: (table, column, type). They may be null, so an older version can still open the file.
ADDED = [
    ("senders", "created_at", "REAL"), ("senders", "updated_at", "REAL"),
    ("watchers", "updated_at", "REAL"), ("mailboxes", "updated_at", "REAL"),
    ("activity", "actor_type", "TEXT"),           # me | agent | app
    ("activity", "object", "TEXT"),               # such as watcher:4; for one mail, mail_id says it
    ("activity", "title", "TEXT"), ("activity", "note", "TEXT"),    # for `changes`: the title then, one short sentence
    ("activity", "mails", "TEXT"),                # the ids, when one line is about several mails
    ("activity", "quiet", "INTEGER"),             # 1: only `changes` shows it, GET /activity stays as it was
]


class SmartMailError(Exception):
    status = 400

    def __init__(self, detail: str = ""):
        super().__init__(detail)
        self.detail = detail


class Invalid(SmartMailError):
    status = 400


class Unauthorized(SmartMailError):
    status = 401


class Forbidden(SmartMailError):
    status = 403


class NotFound(SmartMailError):
    status = 404


class Conflict(SmartMailError):
    status = 409


class TooLarge(SmartMailError):
    status = 413


class TooMany(SmartMailError):
    status = 429


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str | None) -> float | None:
    """ISO 8601 → epoch seconds (naive times are UTC). Empty → None."""
    if s is None or s == "":
        return None
    try:
        d = datetime.fromisoformat(str(s).strip().replace("Z", "+00:00"))
    except ValueError as e:
        raise Invalid("Use an ISO 8601 time such as 2026-12-13T10:00:00Z.") from e
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def jload(v: Any, default: Any = None) -> Any:
    if v is None or v == "":
        return default
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default


def jdump(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._local = threading.local()
        c = sqlite3.connect(self.path, timeout=30)
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        init_outbox(c)
        if c.execute("SELECT version FROM schema_version").fetchone() is None:
            c.execute("INSERT INTO schema_version(version) VALUES(1)")
        c.commit()
        c.isolation_level = None
        c.execute("BEGIN IMMEDIATE")              # two servers starting at once migrate only once
        if c.execute("SELECT version FROM schema_version").fetchone()[0] < 2:
            for stmt in MIGRATE_2.split(";"):
                if stmt.strip():
                    c.execute(stmt)
            c.execute("UPDATE schema_version SET version=2")
        for table, column, kind in ADDED:
            if column not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
        c.execute("COMMIT")
        c.close()

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA busy_timeout=30000")
            self._local.c, self._local.after = c, []
        return c

    def after(self, fn: Callable[[], Any]) -> None:
        """Run `fn` once the open transaction is saved (never, if it fails); at once when there is none."""
        if self.conn().in_transaction:
            self._local.after.append(fn)
        else:
            fn()

    def q(self, sql: str, args: tuple | list | dict = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn().execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple | list | dict = ()) -> dict[str, Any] | None:
        r = self.conn().execute(sql, args).fetchone()
        return dict(r) if r else None

    def val(self, sql: str, args: tuple | list | dict = (), default: Any = None) -> Any:
        r = self.conn().execute(sql, args).fetchone()
        return r[0] if r and r[0] is not None else default

    def x(self, sql: str, args: tuple | list | dict = ()) -> sqlite3.Cursor:
        return self.conn().execute(sql, args)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        c = self.conn()
        if c.in_transaction:
            yield c
            return
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            self._local.after = []
            c.execute("ROLLBACK")
            raise
        done, self._local.after = self._local.after, []
        for fn in done:
            fn()


def together(fn: Callable[..., Any]) -> Callable[..., Any]:
    """The change, its line in the log and its alert are saved in one transaction, or none of them."""
    @wraps(fn)
    def run(self: Any, *a: Any, **kw: Any) -> Any:
        with self.db.tx():
            return fn(self, *a, **kw)
    return run
