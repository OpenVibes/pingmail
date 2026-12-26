"""Watchers: scheduled checks (rss, page, http, github, heartbeat) that mail you what they find."""

from __future__ import annotations

import asyncio
import difflib
import hashlib
import json
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Awaitable, Callable

import anyio
import httpx

from .db import DB, Invalid, NotFound, iso, jdump, jload, together
from .deps import Actor
from .store import Store, clean_labels, clean_priority

KINDS = ("rss", "page", "http", "github", "heartbeat")
USER_AGENT = "SmartMail/0.1"
FETCH_TIMEOUT = 15.0
MAX_BYTES = 2 * 1024 * 1024
RUN_TIMEOUT = 30.0
MIN_INTERVAL = 60
MAX_INTERVAL = 86400
URL_RE = re.compile(r"^https?://[^\s]+$", re.I)
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
XML_FORBIDDEN = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", re.I)


@dataclass
class FetchResult:
    status: int
    body: bytes
    content_type: str = ""

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


Fetcher = Callable[[str, dict[str, str]], Awaitable[FetchResult]]


class _TextExtractor(HTMLParser):
    """Strips HTML down to clean readable lines, ignoring scripts and styles."""

    SKIP = {"script", "style", "noscript", "svg", "template"}
    BLOCKS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
              "section", "article", "header", "footer", "blockquote", "pre", "dt", "dd"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self.SKIP:
            self._skip += 1
        elif t in self.BLOCKS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.SKIP and self._skip > 0:
            self._skip -= 1
        elif t in self.BLOCKS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._parts.append(data)

    def text(self) -> str:
        lines = []
        for raw in "".join(self._parts).splitlines():
            line = " ".join(raw.split())
            if line:
                lines.append(line)
        return "\n".join(lines)


def html_to_text(raw: str) -> str:
    p = _TextExtractor()
    p.feed(raw or "")
    p.close()
    return p.text()


def parse_feed(raw: str) -> list[dict[str, str]]:
    """Parse RSS 2.0 or Atom XML safely using stdlib ElementTree (refuses DOCTYPE/ENTITY)."""
    if XML_FORBIDDEN.search(raw or ""):
        raise ValueError("Feed XML contains forbidden DOCTYPE or ENTITY declarations.")
    try:
        root = ET.fromstring(raw.strip())
    except ET.ParseError as e:
        raise ValueError(f"Could not parse feed XML: {e}") from e

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower()

    def child_text(el: ET.Element, *names: str) -> str:
        want = set(names)
        for ch in el:
            if local(ch.tag) in want and ch.text:
                return ch.text.strip()
        return ""

    items: list[dict[str, str]] = []
    root_tag = local(root.tag)

    if root_tag == "feed":
        # Atom
        for el in root:
            if local(el.tag) != "entry":
                continue
            title = child_text(el, "title")
            link = ""
            for ch in el:
                if local(ch.tag) == "link":
                    href = (ch.attrib.get("href") or "").strip()
                    rel = (ch.attrib.get("rel") or "alternate").lower()
                    if href and (not link or rel == "alternate"):
                        link = href
            eid = child_text(el, "id") or link or title
            summary = child_text(el, "summary", "content")
            if eid:
                items.append({
                    "id": eid,
                    "title": html_to_text(title) or "(untitled)",
                    "link": link,
                    "summary": html_to_text(summary)[:2000],
                })
    else:
        # RSS 2.0 (or RDF/RSS 1.0)
        channels = [ch for ch in root if local(ch.tag) == "channel"]
        parents = channels if channels else [root]
        for parent in parents:
            for el in parent:
                if local(el.tag) != "item":
                    continue
                title = child_text(el, "title")
                link = child_text(el, "link")
                eid = child_text(el, "guid") or link or title
                summary = child_text(el, "description", "encoded", "summary")
                if eid:
                    items.append({
                        "id": eid,
                        "title": html_to_text(title) or "(untitled)",
                        "link": link,
                        "summary": html_to_text(summary)[:2000],
                    })
    return items


def status_matches(status: int, expect: str) -> bool:
    spec = (expect or "200-399").strip()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo_s, hi_s = part.split("-", 1)
            if lo_s.strip().isdigit() and hi_s.strip().isdigit():
                if int(lo_s) <= status <= int(hi_s):
                    return True
        elif part.isdigit() and status == int(part):
            return True
    return False


def validate_config(kind: str, config: Any) -> dict[str, Any]:
    if kind not in KINDS:
        raise Invalid("kind must be one of " + ", ".join(KINDS) + ".")
    if not isinstance(config, dict):
        raise Invalid("config must be an object.")
    if kind == "rss":
        url = str(config.get("url") or "").strip()
        if not URL_RE.match(url):
            raise Invalid("rss watcher requires an http(s) url.")
        out: dict[str, Any] = {"url": url}
        match = str(config.get("match") or "").strip()
        if match:
            try:
                re.compile(match, re.I)
            except re.error as e:
                raise Invalid(f"Invalid match regex: {e}") from e
            out["match"] = match
        return out
    if kind == "page":
        url = str(config.get("url") or "").strip()
        if not URL_RE.match(url):
            raise Invalid("page watcher requires an http(s) url.")
        out = {"url": url}
        sel = str(config.get("selector_text") or "").strip()
        if sel:
            out["selector_text"] = sel[:200]
        return out
    if kind == "http":
        url = str(config.get("url") or "").strip()
        if not URL_RE.match(url):
            raise Invalid("http watcher requires an http(s) url.")
        expect = str(config.get("expect") or "200-399").strip()
        if not re.match(r"^\d{3}(-\d{3})?(,\s*\d{3}(-\d{3})?)*$", expect):
            raise Invalid("expect must be a status code or range like 200-399.")
        return {"url": url, "expect": expect}
    if kind == "github":
        repo = str(config.get("repo") or "").strip()
        if not REPO_RE.match(repo):
            raise Invalid("github watcher requires repo as owner/name.")
        return {"repo": repo}
    # heartbeat
    every = config.get("every_s")
    if isinstance(every, bool) or not isinstance(every, int) or not 1 <= every <= 30 * 86400:
        raise Invalid("heartbeat watcher requires every_s (whole seconds).")
    grace = config.get("grace_s", 0)
    if grace is None:
        grace = 0
    if isinstance(grace, bool) or not isinstance(grace, int) or not 0 <= grace <= 7 * 86400:
        raise Invalid("grace_s must be a whole number of seconds.")
    return {"every_s": every, "grace_s": grace}


def _short_hash(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


class Watchers:
    def __init__(self, db: DB, store: Store, *, demo: bool = False,
                 fetcher: Fetcher | None = None, clock: Callable[[], float] = time.time):
        self.db = db
        self.store = store
        self.demo = demo
        self.clock = clock
        self._fetcher = fetcher
        self._client: httpx.AsyncClient | None = None
        self._running: set[int] = set()
        self._tasks: set[asyncio.Task[Any]] = set()

    def now(self) -> float:
        return self.clock()

    async def aclose(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _fetch(self, url: str, headers: dict[str, str] | None = None) -> FetchResult:
        hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
        if self._fetcher is not None:
            return await self._fetcher(url, hdrs)
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=FETCH_TIMEOUT, follow_redirects=True)
        async with self._client.stream("GET", url, headers=hdrs) as resp:
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > MAX_BYTES:
                    raise ValueError("Response exceeded the 2 MB limit.")
                chunks.append(chunk)
            return FetchResult(resp.status_code, b"".join(chunks), resp.headers.get("content-type", ""))

    # ------------------------------------------------------------------ CRUD

    @staticmethod
    def out(w: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": w["id"],
            "name": w["name"],
            "kind": w["kind"],
            "config": jload(w["config"], {}),
            "interval_s": w["interval_s"],
            "priority": w["priority"],
            "labels": jload(w["labels"], []),
            "enabled": bool(w["enabled"]),
            "last_run_at": iso(w["last_run_at"]),
            "last_ok": None if w["last_ok"] is None else bool(w["last_ok"]),
            "last_error": w["last_error"] or "",
            "last_note": w["last_note"] or "",
            "next_run_at": iso(w["next_run_at"]),
            "found": w["found"],
            "created_at": iso(w["created_at"]),
            "updated_at": iso(w["updated_at"] or w["created_at"]),
        }

    def row(self, uid: int, wid: int) -> dict[str, Any]:
        w = self.db.one("SELECT * FROM watchers WHERE id=? AND user_id=?", (wid, uid))
        if not w:
            raise NotFound("No such watcher.")
        return w

    def list(self, uid: int, start: str | None = None, end: str | None = None, by: str = "") -> list[dict[str, Any]]:
        more, args = self.store.within(start, end, by, updated="COALESCE(updated_at, created_at)")
        return [self.out(w) for w in self.db.q(f"SELECT * FROM watchers WHERE user_id=?{more} ORDER BY id", (uid, *args))]

    @together
    def create(self, uid: int, data: dict[str, Any], actor: Actor) -> dict[str, Any]:
        name = " ".join(str(data.get("name") or "").split())[:100]
        if not name:
            raise Invalid("A watcher needs a name.")
        kind = str(data.get("kind") or "").strip().lower()
        config = validate_config(kind, data.get("config"))
        interval_s = data.get("interval_s", 1800)
        if isinstance(interval_s, bool) or not isinstance(interval_s, int) or not MIN_INTERVAL <= interval_s <= MAX_INTERVAL:
            raise Invalid(f"interval_s must be between {MIN_INTERVAL} and {MAX_INTERVAL} seconds.")
        priority = clean_priority(data.get("priority") or "low", allow_auto=False)
        labels = clean_labels(data.get("labels"))
        enabled = 1 if data.get("enabled", True) else 0
        t = self.now()
        state: dict[str, Any] = {}
        next_run: float | None = t + interval_s if enabled else None
        if kind == "heartbeat":
            state["last_ping"] = t
            if enabled:
                next_run = min(t + interval_s, t + config["every_s"] + config["grace_s"] + 1)
        wid = self.db.x(
            "INSERT INTO watchers(user_id, name, kind, config, interval_s, priority, labels, enabled, "
            "next_run_at, state, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (uid, name, kind, jdump(config), interval_s, priority, jdump(labels), enabled, next_run, jdump(state), t),
        ).lastrowid
        self.store.log(uid, actor, "watcher_add", None, f"Added watcher {name} ({kind})", obj=f"watcher:{wid}",
                       title=name, note=f"Watches by {kind}")
        return self.out(self.row(uid, wid))

    @together
    def update(self, uid: int, wid: int, data: dict[str, Any], actor: Actor) -> dict[str, Any]:
        w = self.row(uid, wid)
        kind = str(data.get("kind") or w["kind"]).strip().lower()
        sets: dict[str, Any] = {}
        if "name" in data and data["name"] is not None:
            name = " ".join(str(data["name"]).split())[:100]
            if not name:
                raise Invalid("A watcher needs a name.")
            sets["name"] = name
        if "kind" in data and data["kind"] is not None:
            if kind not in KINDS:
                raise Invalid("kind must be one of " + ", ".join(KINDS) + ".")
            sets["kind"] = kind
        if "config" in data and data["config"] is not None:
            sets["config"] = jdump(validate_config(kind, data["config"]))
        elif "kind" in data and kind != w["kind"]:
            sets["config"] = jdump(validate_config(kind, jload(w["config"], {})))
        if "interval_s" in data and data["interval_s"] is not None:
            iv = data["interval_s"]
            if isinstance(iv, bool) or not isinstance(iv, int) or not MIN_INTERVAL <= iv <= MAX_INTERVAL:
                raise Invalid(f"interval_s must be between {MIN_INTERVAL} and {MAX_INTERVAL} seconds.")
            sets["interval_s"] = iv
        if "priority" in data and data["priority"] is not None:
            sets["priority"] = clean_priority(data["priority"], allow_auto=False)
        if "labels" in data and data["labels"] is not None:
            sets["labels"] = jdump(clean_labels(data["labels"]))
        if "enabled" in data and data["enabled"] is not None:
            sets["enabled"] = 1 if data["enabled"] else 0
            if sets["enabled"] and not w["enabled"]:
                sets["next_run_at"] = self.now()
            elif not sets["enabled"]:
                sets["next_run_at"] = None
        if sets:
            did = "Changed " + ", ".join(k for k in sets if k != "next_run_at")
            sets["updated_at"] = self.now()
            self.db.x(f"UPDATE watchers SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), wid))
            name = sets.get("name", w["name"])
            self.store.log(uid, actor, "watcher_edit", None, f"Updated watcher {name}", obj=f"watcher:{wid}", title=name, note=did)
        return self.out(self.row(uid, wid))

    @together
    def delete(self, uid: int, wid: int, actor: Actor) -> None:
        w = self.row(uid, wid)
        self.db.x("DELETE FROM watchers WHERE id=? AND user_id=?", (wid, uid))
        self.store.log(uid, actor, "watcher_del", None, f"Removed watcher {w['name']}", obj=f"watcher:{wid}", title=w["name"])

    @together
    def ping(self, uid: int, wid: int, note: str, actor: Actor) -> dict[str, Any]:
        w = self.row(uid, wid)
        if w["kind"] != "heartbeat":
            raise Invalid("Only heartbeat watchers accept pings.")
        t = self.now()
        note = (note or "").strip()[:200]
        state = jload(w["state"], {})
        was_quiet = bool(state.get("quiet"))
        state["last_ping"] = t
        state["quiet"] = False
        cfg = jload(w["config"], {})
        next_run = min(t + w["interval_s"], t + cfg.get("every_s", 3600) + cfg.get("grace_s", 0) + 1) if w["enabled"] else None
        found = w["found"]
        if was_quiet:
            body = f"{w['name']} sent a heartbeat again."
            if note:
                body += f"\n\nNote: {note}"
            self.store.create_mail(uid, {
                "subject": f"{w['name']} is back",
                "body": body,
                "priority": w["priority"],
                "sender": w["name"],
                "kind": "watcher",
                "labels": jload(w["labels"], []),
                "dedupe": f"watcher:{wid}:heartbeat",
            }, Actor(w["name"], "watcher"))
            found += 1
        self.db.x(
            "UPDATE watchers SET last_run_at=?, last_ok=1, last_error='', last_note=?, next_run_at=?, "
            "found=?, fails=0, state=? WHERE id=?",
            (t, note, next_run, found, jdump(state), wid),
        )
        self.store.log(uid, actor, "ping", None, f"Pinged {w['name']}" + (f": {note}" if note else ""),
                       obj=f"watcher:{wid}", title=w["name"], note=note)
        return self.out(self.row(uid, wid))

    # ------------------------------------------------------------------ execution

    async def run_now(self, uid: int, wid: int) -> dict[str, Any]:
        w = await anyio.to_thread.run_sync(self.row, uid, wid)
        if self.demo:
            return {"watcher": self.out(w), "mails": 0}
        mails = await self._run_one(w)
        fresh = await anyio.to_thread.run_sync(self.row, uid, wid)
        return {"watcher": self.out(fresh), "mails": mails}

    async def run_scheduler(self) -> None:
        while True:
            try:
                if not self.demo:
                    due = await anyio.to_thread.run_sync(self._due_watchers)
                    for w in due:
                        wid = w["id"]
                        if wid in self._running:
                            continue
                        self._running.add(wid)
                        task = asyncio.create_task(self._run_guarded(w))
                        self._tasks.add(task)
                        task.add_done_callback(self._tasks.discard)
            except Exception:  # noqa: BLE001 - scheduler stays alive
                pass
            await asyncio.sleep(5)

    def _due_watchers(self) -> list[dict[str, Any]]:
        t = self.now()
        return self.db.q(
            "SELECT * FROM watchers WHERE enabled=1 AND (next_run_at IS NULL OR next_run_at<=?) ORDER BY id",
            (t,),
        )

    async def _run_guarded(self, w: dict[str, Any]) -> None:
        wid = w["id"]
        try:
            await asyncio.wait_for(self._run_one(w), timeout=RUN_TIMEOUT)
        except asyncio.TimeoutError:
            await anyio.to_thread.run_sync(self._record_error, w, "Timed out.")
        except Exception as e:  # noqa: BLE001
            await anyio.to_thread.run_sync(self._record_error, w, str(e) or type(e).__name__)
        finally:
            self._running.discard(wid)

    def _record_error(self, w: dict[str, Any], err: str) -> None:
        t = self.now()
        self.db.x(
            "UPDATE watchers SET last_run_at=?, last_ok=0, last_error=?, next_run_at=? WHERE id=?",
            (t, err[:300], t + w["interval_s"] if w["enabled"] else None, w["id"]),
        )

    async def _run_one(self, w: dict[str, Any]) -> int:
        kind = w["kind"]
        cfg = jload(w["config"], {})
        state = jload(w["state"], {})
        if kind == "rss":
            return await self._run_rss(w, cfg, state)
        if kind == "page":
            return await self._run_page(w, cfg, state)
        if kind == "http":
            return await self._run_http(w, cfg, state)
        if kind == "github":
            return await self._run_github(w, cfg, state)
        if kind == "heartbeat":
            return await anyio.to_thread.run_sync(self._run_heartbeat, w, cfg, state)
        return 0

    def _send_mail(self, w: dict[str, Any], subject: str, body: str, dedupe: str,
                   links: list[dict[str, str]] | None = None) -> None:
        self.store.create_mail(w["user_id"], {
            "subject": subject[:200],
            "body": body,
            "priority": w["priority"],
            "sender": w["name"],
            "kind": "watcher",
            "labels": jload(w["labels"], []),
            "links": links or [],
            "dedupe": dedupe,
        }, Actor(w["name"], "watcher"))

    def _finish(self, w: dict[str, Any], *, ok: bool, error: str, state: dict[str, Any],
                fails: int = 0, added: int = 0, next_run: float | None = None) -> int:
        t = self.now()
        nxt = next_run if next_run is not None else (t + w["interval_s"] if w["enabled"] else None)
        self.db.x(
            "UPDATE watchers SET last_run_at=?, last_ok=?, last_error=?, next_run_at=?, "
            "found=found+?, fails=?, state=? WHERE id=?",
            (t, 1 if ok else 0, error[:300], nxt, added, fails, jdump(state), w["id"]),
        )
        return added

    async def _run_rss(self, w: dict[str, Any], cfg: dict[str, Any], state: dict[str, Any]) -> int:
        try:
            res = await self._fetch(cfg["url"])
            if res.status >= 400:
                raise ValueError(f"HTTP {res.status}")
            items = parse_feed(res.text)
        except Exception as e:  # noqa: BLE001
            return await anyio.to_thread.run_sync(
                lambda: self._finish(w, ok=False, error=str(e) or type(e).__name__, state=state, fails=w["fails"] + 1)
            )

        def apply() -> int:
            seen: list[str] = list(state.get("seen") or [])
            seen_set = set(seen)
            if not state.get("initialized"):
                for it in items:
                    if it["id"] not in seen_set:
                        seen.append(it["id"])
                        seen_set.add(it["id"])
                state["seen"] = seen[-500:]
                state["initialized"] = True
                return self._finish(w, ok=True, error="", state=state, fails=0, added=0)
            pat = re.compile(cfg["match"], re.I) if cfg.get("match") else None
            added = 0
            for it in items:
                if it["id"] in seen_set:
                    continue
                seen.append(it["id"])
                seen_set.add(it["id"])
                if pat and not pat.search(f"{it['title']}\n{it['summary']}"):
                    continue
                links = [{"label": "Open", "url": it["link"]}] if URL_RE.match(it["link"]) else []
                body = it["summary"] or it["link"] or it["title"]
                self._send_mail(w, it["title"], body, f"watcher:{w['id']}:{_short_hash(it['id'])}", links)
                added += 1
            state["seen"] = seen[-500:]
            return self._finish(w, ok=True, error="", state=state, fails=0, added=added)

        return await anyio.to_thread.run_sync(apply)

    async def _run_page(self, w: dict[str, Any], cfg: dict[str, Any], state: dict[str, Any]) -> int:
        try:
            res = await self._fetch(cfg["url"])
            if res.status >= 400:
                raise ValueError(f"HTTP {res.status}")
            text = html_to_text(res.text)
            sel = cfg.get("selector_text") or ""
            if sel:
                lines = text.splitlines()
                idx = next((i for i, ln in enumerate(lines) if sel.lower() in ln.lower()), None)
                text = "\n".join(lines[idx:]) if idx is not None else ""
            text = text[:100_000]
        except Exception as e:  # noqa: BLE001
            return await anyio.to_thread.run_sync(
                lambda: self._finish(w, ok=False, error=str(e) or type(e).__name__, state=state, fails=w["fails"] + 1)
            )

        def apply() -> int:
            if "last_text" not in state:
                state["last_text"] = text
                return self._finish(w, ok=True, error="", state=state, fails=0, added=0)
            prev = state["last_text"]
            if text == prev:
                return self._finish(w, ok=True, error="", state=state, fails=0, added=0)
            diff_lines = list(difflib.unified_diff(
                prev.splitlines(), text.splitlines(), fromfile="before", tofile="after", lineterm="", n=2
            ))
            snippet = "\n".join(diff_lines[:80])
            if len(diff_lines) > 80:
                snippet += f"\n... ({len(diff_lines) - 80} more lines)"
            body = f"Page changed: {cfg['url']}\n\n```diff\n{snippet}\n```"
            self._send_mail(w, f"{w['name']} changed", body, f"watcher:{w['id']}:page",
                            [{"label": "Open page", "url": cfg["url"]}])
            state["last_text"] = text
            return self._finish(w, ok=True, error="", state=state, fails=0, added=1)

        return await anyio.to_thread.run_sync(apply)

    async def _run_http(self, w: dict[str, Any], cfg: dict[str, Any], state: dict[str, Any]) -> int:
        expect = cfg.get("expect") or "200-399"
        err = ""
        status = 0
        try:
            res = await self._fetch(cfg["url"])
            status = res.status
            if not status_matches(status, expect):
                err = f"Got HTTP {status} (expected {expect})"
        except Exception as e:  # noqa: BLE001
            err = str(e) or type(e).__name__

        def apply() -> int:
            links = [{"label": "Open", "url": cfg["url"]}]
            if err:
                fails = w["fails"] + 1
                added = 0
                if fails >= 2 and not state.get("down"):
                    state["down"] = True
                    self._send_mail(
                        w, f"{w['name']} is down",
                        f"Check failed {fails} times in a row for {cfg['url']}.\n\nError: {err}",
                        f"watcher:{w['id']}:http", links,
                    )
                    added = 1
                return self._finish(w, ok=False, error=err, state=state, fails=fails, added=added)
            added = 0
            if state.get("down"):
                state["down"] = False
                self._send_mail(
                    w, f"{w['name']} is back",
                    f"{cfg['url']} answered HTTP {status}.",
                    f"watcher:{w['id']}:http", links,
                )
                added = 1
            return self._finish(w, ok=True, error="", state=state, fails=0, added=added)

        return await anyio.to_thread.run_sync(apply)

    async def _run_github(self, w: dict[str, Any], cfg: dict[str, Any], state: dict[str, Any]) -> int:
        repo = cfg["repo"]
        url = f"https://api.github.com/repos/{repo}/releases"
        try:
            res = await self._fetch(url, {"Accept": "application/vnd.github+json"})
            if res.status >= 400:
                raise ValueError(f"GitHub API returned HTTP {res.status}")
            releases = json.loads(res.text)
            if not isinstance(releases, list):
                raise ValueError("Unexpected GitHub API response.")
        except Exception as e:  # noqa: BLE001
            return await anyio.to_thread.run_sync(
                lambda: self._finish(w, ok=False, error=str(e) or type(e).__name__, state=state, fails=w["fails"] + 1)
            )

        def apply() -> int:
            seen: list[str] = list(state.get("seen") or [])
            seen_set = set(seen)
            published = [r for r in releases if isinstance(r, dict) and not r.get("draft")]
            if not state.get("initialized"):
                for r in published:
                    rid = str(r.get("id") or r.get("tag_name") or "")
                    if rid and rid not in seen_set:
                        seen.append(rid)
                        seen_set.add(rid)
                state["seen"] = seen[-200:]
                state["initialized"] = True
                return self._finish(w, ok=True, error="", state=state, fails=0, added=0)
            added = 0
            for r in published:
                rid = str(r.get("id") or r.get("tag_name") or "")
                if not rid or rid in seen_set:
                    continue
                seen.append(rid)
                seen_set.add(rid)
                tag = str(r.get("tag_name") or "").strip()
                title = str(r.get("name") or "").strip()
                subject = f"{repo} {tag}" if not title or title == tag else f"{repo}: {title} ({tag})" if tag and tag not in title else f"{repo}: {title}"
                html_url = str(r.get("html_url") or "")
                links = [{"label": "View release", "url": html_url}] if URL_RE.match(html_url) else []
                body = str(r.get("body") or f"New release {tag} on {repo}.").strip()[:8000]
                self._send_mail(w, subject, body, f"watcher:{w['id']}:{rid}", links)
                added += 1
            state["seen"] = seen[-200:]
            return self._finish(w, ok=True, error="", state=state, fails=0, added=added)

        return await anyio.to_thread.run_sync(apply)

    def _run_heartbeat(self, w: dict[str, Any], cfg: dict[str, Any], state: dict[str, Any]) -> int:
        t = self.now()
        last_ping = float(state.get("last_ping") or w["created_at"])
        every_s = int(cfg.get("every_s") or 3600)
        grace_s = int(cfg.get("grace_s") or 0)
        limit = every_s + grace_s
        age = t - last_ping
        if age > limit:
            added = 0
            if not state.get("quiet"):
                state["quiet"] = True
                self._send_mail(
                    w, f"{w['name']} went quiet",
                    f"No heartbeat ping from {w['name']} for {int(age)} seconds (expected every {every_s}s + {grace_s}s grace).",
                    f"watcher:{w['id']}:heartbeat",
                )
                added = 1
            return self._finish(
                w, ok=False, error=f"No ping for {int(age)}s", state=state,
                fails=w["fails"] + 1, added=added,
                next_run=t + w["interval_s"] if w["enabled"] else None,
            )
        next_due = min(t + w["interval_s"], last_ping + limit + 1) if w["enabled"] else None
        return self._finish(w, ok=True, error="", state=state, fails=0, added=0, next_run=next_due)
