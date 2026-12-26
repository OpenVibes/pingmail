"""Watcher CRUD, manual run and heartbeat ping."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from .deps import need_full, need_read, need_send
from .routes_mails import From

router = APIRouter(prefix="/api/v1")


class WatcherIn(BaseModel):
    name: str
    kind: str
    config: dict[str, Any]
    interval_s: int = 1800
    priority: str = "low"
    labels: list[str] | str = []
    enabled: bool = True


class WatcherPatch(BaseModel):
    name: str | None = None
    kind: str | None = None
    config: dict[str, Any] | None = None
    interval_s: int | None = None
    priority: str | None = None
    labels: list[str] | str | None = None
    enabled: bool | None = None


class PingIn(BaseModel):
    note: str = ""


def _watchers(request: Request):  # type: ignore[no-untyped-def]
    return request.app.state.watchers


@router.get("/watchers")
def list_watchers(request: Request, start: From = None, to: str | None = None, by: str = "") -> dict[str, Any]:
    c = need_read(request)
    return {"watchers": _watchers(request).list(c.uid, start, to, by)}


@router.post("/watchers")
def create_watcher(body: WatcherIn, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return {"watcher": _watchers(request).create(c.uid, body.model_dump(), c.actor)}


@router.patch("/watchers/{watcher_id}")
def patch_watcher(watcher_id: int, body: WatcherPatch, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return {"watcher": _watchers(request).update(c.uid, watcher_id, body.model_dump(exclude_unset=True), c.actor)}


@router.delete("/watchers/{watcher_id}")
def delete_watcher(watcher_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    _watchers(request).delete(c.uid, watcher_id, c.actor)
    return {"ok": True}


@router.post("/watchers/{watcher_id}/run")
async def run_watcher(watcher_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return await _watchers(request).run_now(c.uid, watcher_id)


@router.post("/watchers/{watcher_id}/ping")
def ping_watcher(watcher_id: int, request: Request, body: PingIn | None = None) -> dict[str, Any]:
    c = need_send(request)
    _watchers(request).ping(c.uid, watcher_id, body.note if body else "", c.actor)
    return {"ok": True}
