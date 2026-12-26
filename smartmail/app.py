"""The FastAPI app: REST API under /api/v1, web app at /app/, landing page at /, MCP at /mcp."""

from __future__ import annotations

import asyncio
import time
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from pathlib import Path
from typing import AsyncIterator

import anyio
import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Mount, Route

from . import __version__
from .ai import AILane
from .alerts import Notifier
from .auth import Auth
from .bus import Bus, Waiters
from .config import Settings
from .db import DB, SmartMailError
from .guard import Guard
from .mcp_tools import create_mcp
from .routes_auth import router as auth_router
from .routes_mailboxes import router as mailboxes_router
from .routes_mails import router as mails_router
from .routes_watchers import router as watchers_router
from .store import Store
from .timewords import BadTime
from .watchers import Fetcher, Watchers

WEB = Path(__file__).parent / "web"

HTML_CSP = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'"

PLACEHOLDER = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ping Mail</title><body style="font:16px system-ui;margin:12vh auto;max-width:34rem;padding:0 1rem;color:#333">
<h1>Ping Mail</h1><p>The inbox your agents write to.</p>
<p>The server is running. This part of the web app isn't installed yet.</p>
<p><a href="/api/docs">API docs</a> · <a href="/api/v1/health">health</a></p>"""


class Site(StaticFiles):
    """Static files from a folder that may not exist yet. SPA deep links fall back to index.html;
    a missing folder serves a small placeholder page instead of crashing."""

    def __init__(self, directory: Path, spa: bool = False) -> None:
        super().__init__(directory=directory, html=True, check_dir=False)
        self.root, self.spa = Path(directory), spa

    async def get_response(self, path: str, scope):  # type: ignore[no-untyped-def]
        if not (self.root / "index.html").is_file():
            return HTMLResponse(PLACEHOLDER)
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code == 404 and self.spa and "." not in path.rsplit("/", 1)[-1]:
                return await super().get_response("index.html", scope)
            if e.status_code == 404 and scope["path"].startswith("/api/"):
                return JSONResponse({"detail": "Not found."}, status_code=404)
            raise


def create_app(
    settings: Settings | None = None,
    *,
    fetcher: Fetcher | None = None,
    ai_client: httpx.AsyncClient | None = None,
    clock=time.time,  # type: ignore[no-untyped-def]
) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.data.mkdir(parents=True, exist_ok=True)
    db = DB(settings.data / "smartmail.sqlite")
    bus = Bus()
    waiters = Waiters()
    notifier = Notifier("smartmail", db.path, settings.notify_url, settings.notify_key, settings.tz)
    store = Store(
        db,
        settings.data,
        bus=bus,
        waiters=waiters,
        tz=settings.tz,
        max_attachment_mb=settings.max_attachment_mb,
        trash_days=settings.trash_days,
        clock=clock,
        notifier=notifier,
    )
    watchers = Watchers(db, store, demo=settings.demo, fetcher=fetcher, clock=clock)
    ai = AILane(
        db,
        store,
        enabled=settings.ai,
        ollama=settings.ollama,
        model=settings.model,
        tz=settings.tz,
        clock=clock,
        client=ai_client,
    )
    store.on_new_mail = ai.enqueue if settings.ai else None

    @asynccontextmanager
    async def lifespan(a: FastAPI) -> AsyncIterator[None]:
        loop = asyncio.get_running_loop()
        bus.bind(loop)
        waiters.bind(loop)
        ai.bind(loop)
        notifier.start()

        async def housekeeping() -> None:
            last_wake = store.now()
            while True:
                try:
                    await anyio.to_thread.run_sync(store.purge_trash)
                    await anyio.to_thread.run_sync(store.auto_archive)
                    now_t = store.now()
                    await anyio.to_thread.run_sync(store.wake_snoozed, last_wake)
                    last_wake = now_t
                    await anyio.to_thread.run_sync(store.prune)
                    await ai.run_digests_if_due()
                    if settings.ai:
                        await ai.probe()
                except Exception:  # noqa: BLE001
                    pass
                await asyncio.sleep(60)

        tasks: list[asyncio.Task[object]] = []
        if settings.run_background:
            tasks.append(asyncio.create_task(housekeeping()))
            if not settings.demo:
                tasks.append(asyncio.create_task(watchers.run_scheduler()))
            if settings.ai:
                tasks.append(asyncio.create_task(ai.run_worker()))
        if settings.demo and settings.demo_tick > 0:
            from .demo import tick_loop
            tasks.append(asyncio.create_task(tick_loop(a, settings.demo_tick)))

        async with AsyncExitStack() as stack:
            for mcp_srv in a.state.mcp.values():
                await stack.enter_async_context(mcp_srv.session_manager.run())
            yield

        bus.close()
        for t in tasks:
            t.cancel()
        for t in tasks:
            with suppress(asyncio.CancelledError):
                await t
        await anyio.to_thread.run_sync(notifier.stop)
        await watchers.aclose()
        await ai.aclose()

    app = FastAPI(
        title="Ping Mail",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = db
    app.state.bus = bus
    app.state.waiters = waiters
    app.state.auth = Auth(db, settings.registration, settings.session_days)
    app.state.store = store
    app.state.watchers = watchers
    app.state.ai = ai

    app.include_router(auth_router)
    app.include_router(mails_router)
    app.include_router(mailboxes_router)
    app.include_router(watchers_router)

    app.state.mcp, mcp_asgi = create_mcp(app)
    for path in ("/mcp", "/mcp/"):
        app.router.routes.append(
            Route(path, endpoint=mcp_asgi, methods=["GET", "POST", "DELETE"], include_in_schema=False)
        )

    @app.exception_handler(SmartMailError)
    async def _err(_: Request, e: SmartMailError) -> JSONResponse:
        return JSONResponse({"detail": e.detail}, status_code=e.status)

    @app.exception_handler(BadTime)
    async def _bad_time(_: Request, e: BadTime) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=400)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        first = e.errors()[0] if e.errors() else {}
        where = ".".join(str(x) for x in first.get("loc", ())[1:])
        return JSONResponse(
            {"detail": f"{where + ': ' if where else ''}{first.get('msg', 'Invalid request.')}"},
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            {"detail": e.detail if isinstance(e.detail, str) else "Error."},
            status_code=e.status_code,
            headers=getattr(e, "headers", None),
        )

    app.add_middleware(Guard, fastapi_app=app)

    @app.middleware("http")
    async def _headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        r = await call_next(request)
        r.headers.setdefault("X-Content-Type-Options", "nosniff")
        r.headers.setdefault("Referrer-Policy", "no-referrer")
        if not request.url.path.startswith("/api/"):
            r.headers.setdefault("Cache-Control", "no-cache")
        ctype = (r.headers.get("content-type") or "").lower()
        if ctype.startswith("text/html") and not request.url.path.startswith("/api/docs"):
            r.headers.setdefault("Content-Security-Policy", HTML_CSP)
        return r

    @app.get("/api/v1/health")
    def health() -> dict[str, object]:
        return {"app": "smartmail", "version": __version__, "ok": True, "ai": ai.status}

    @app.get("/app", include_in_schema=False)
    def app_redirect() -> RedirectResponse:
        return RedirectResponse("/app/")

    app.router.routes.append(Mount("/app", app=Site(WEB / "app", spa=True), name="web"))
    app.router.routes.append(Mount("/", app=Site(WEB / "landing"), name="landing"))
    return app
