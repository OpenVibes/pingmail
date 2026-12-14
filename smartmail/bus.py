"""Live updates: a publish/subscribe hub for the SSE stream (per account), and the long-poll waiters for replies.

Both are safe to poke from any thread (sync routes run in a thread pool)."""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, AsyncIterator


class Bus:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.subs: dict[asyncio.Queue, int] = {}

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def subscribe(self, user_id: int) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self.subs[q] = user_id
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subs.pop(q, None)

    def publish(self, user_id: int, event: str, data: Any) -> None:
        loop = self.loop
        if loop is None or loop.is_closed() or not self.subs:
            return
        try:
            loop.call_soon_threadsafe(self._deliver, user_id, (event, data))
        except RuntimeError:
            pass

    def _deliver(self, user_id: int | None, msg: tuple[str, Any] | None) -> None:
        for q, uid in list(self.subs.items()):
            if user_id is not None and uid != user_id:
                continue
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(msg)

    def close(self) -> None:
        """Ends every open stream (called when the app shuts down)."""
        self._deliver(None, None)


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"


async def stream(bus: Bus, user_id: int, ping_every: float = 20.0, hello: Any = None) -> AsyncIterator[str]:
    q = bus.subscribe(user_id)
    try:
        yield ": connected\n\n"
        if hello is not None:
            yield sse("counts", hello)
        while True:
            try:
                msg = await asyncio.wait_for(q.get(), ping_every)
            except asyncio.TimeoutError:
                yield ": ping\n\n"
                continue
            if msg is None:
                return
            yield sse(*msg)
    finally:
        bus.unsubscribe(q)


class Waiters:
    """One asyncio condition per account. `poke(uid)` (any thread) wakes every long poll of that account,
    which then re-checks the database. A version counter makes sure no poke between check and wait is lost."""

    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.conds: dict[int, asyncio.Condition] = {}
        self.ver: dict[int, int] = {}
        self._lock = threading.Lock()

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def version(self, uid: int) -> int:
        with self._lock:
            return self.ver.get(uid, 0)

    def poke(self, uid: int) -> None:
        with self._lock:
            self.ver[uid] = self.ver.get(uid, 0) + 1
        loop = self.loop
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(self._wake, uid)
            except RuntimeError:
                pass

    def _wake(self, uid: int) -> None:
        cond = self.conds.get(uid)
        if cond is None:
            return

        async def go() -> None:
            async with cond:
                cond.notify_all()
        asyncio.ensure_future(go())

    async def wait(self, uid: int, since_version: int, timeout: float) -> bool:
        """True if poked since `since_version`, False on timeout."""
        cond = self.conds.setdefault(uid, asyncio.Condition())
        try:
            async with cond:
                await asyncio.wait_for(cond.wait_for(lambda: self.version(uid) != since_version), max(0.0, timeout))
            return True
        except asyncio.TimeoutError:
            return False
