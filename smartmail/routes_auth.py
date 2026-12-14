"""Accounts, sessions and API keys."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from .auth import Auth
from .db import NotFound
from .deps import COOKIE, current, need_full, need_read

router = APIRouter(prefix="/api/v1")


class Register(BaseModel):
    email: str
    password: str
    name: str = ""


class Login(BaseModel):
    email: str
    password: str
    device: str = ""


class MePatch(BaseModel):
    name: str | None = None


class PasswordIn(BaseModel):
    current: str
    new: str


class KeyIn(BaseModel):
    name: str = ""
    scope: str = "send"


def _auth(request: Request) -> Auth:
    return request.app.state.auth


def _session(request: Request, response: Response, user: dict[str, Any], device: str = "") -> dict[str, Any]:
    a = _auth(request)
    label = (device or "").strip()[:80] or request.headers.get("user-agent", "")[:60] or "Browser"
    raw, _ = a.issue(user["id"], "session", label)
    response.set_cookie(COOKIE, raw, max_age=a.session_days * 86400, httponly=True, samesite="strict", path="/")
    return {"token": raw, "user": Auth.user_out(user)}


@router.get("/auth/state")
def state(request: Request) -> dict[str, Any]:
    a = _auth(request)
    return {"needs_owner": not a.has_users(), "registration_open": a.registration_open()}


@router.post("/auth/register")
def register(body: Register, request: Request, response: Response) -> dict[str, Any]:
    user = _auth(request).register(body.email, body.password, body.name)
    return _session(request, response, user)


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response) -> dict[str, Any]:
    user = _auth(request).login(body.email, body.password)
    return _session(request, response, user, body.device)


@router.post("/auth/logout")
def logout(request: Request, response: Response) -> dict[str, Any]:
    c = current(request)
    if c.token["kind"] == "session":
        _auth(request).revoke(c.uid, c.token["id"])
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.post("/auth/logout-all")
def logout_all(request: Request, response: Response) -> dict[str, Any]:
    c = need_full(request)
    _auth(request).revoke_all(c.uid)
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request) -> dict[str, Any]:
    return {"user": Auth.user_out(current(request).user)}


@router.patch("/auth/me")
def patch_me(body: MePatch, request: Request) -> dict[str, Any]:
    c = need_full(request)
    user = _auth(request).rename(c.uid, body.name) if body.name is not None else c.user
    return {"user": Auth.user_out(user)}


@router.post("/auth/password")
def password(body: PasswordIn, request: Request) -> dict[str, Any]:
    c = need_full(request)
    keep = c.token["id"] if c.token["kind"] == "session" else None
    _auth(request).change_password(c.uid, body.current, body.new, keep)
    return {"ok": True}


@router.get("/keys")
def keys(request: Request) -> dict[str, Any]:
    c = need_read(request)
    return {"keys": [Auth.key_out(t) for t in _auth(request).keys(c.uid)]}


@router.post("/keys")
def make_key(body: KeyIn, request: Request) -> dict[str, Any]:
    c = need_full(request)
    raw, row = _auth(request).issue(c.uid, "key", body.name, body.scope)
    return {"key": Auth.key_out(row), "token": raw}


@router.delete("/keys/{key_id}")
def delete_key(key_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    if not _auth(request).revoke(c.uid, key_id, "key"):
        raise NotFound("No such key.")
    return {"ok": True}
