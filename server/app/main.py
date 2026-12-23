"""FastAPI entry point: `uvicorn app.main:app` from the server/ directory."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime, timezone
from urllib.parse import quote

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

APP_ORIGINS = ("https://localhost", "http://localhost", "capacitor://localhost", "ionic://localhost")

from .auth.router import router as auth_router
from .history.stats import run_history
from .hosting.router import router as hosting_router
from .brackets.router import router as brackets_router
from .config import Settings
from .db import connect, migrate
from .draft.router import router as draft_router
from .live.router import router as live_router
from .export.history import Exporter
from .export.router import router as export_router
from .live.service import Broadcaster, run_live
from .draft.service import run_draft_clock
from .notifications.alerts import run_alerts
from .gamedata.poller import run_poller
from .gamedata.providers.espn import EspnProvider
from .gamedata.providers.sleeper import SleeperProvider
from .gamedata.router import router as gamedata_router
from .gamedata.service import GameDataService
from .leagues.router import router as leagues_router
from .leagues.history_router import router as league_history_router
from .matchups.router import router as matchups_router
from .notifications.router import router as notifications_router
from .setup.router import router as setup_router
from .site.router import router as site_router
from .social.router import media_router, router as social_router
from .rosters.lifecycle import run_lifecycle
from .rosters.router import router as rosters_router
from .scoring.router import router as scoring_router
from .security import Throttle
from .transactions.router import router as transactions_router

# Only these folders of public/ are served. Never mount public/ itself:
# that would expose server/ source and .git/.
STATIC_DIRS = ("assets", "css", "js", "pages", "data")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        # No custom User-Agent by default: ESPN's edge answers 403 to some custom/partial UAs
        # while accepting the library default. Override with GRIDIRON_USER_AGENT if that changes.
        headers = {"User-Agent": settings.user_agent} if settings.user_agent else {}
        client = httpx.AsyncClient(timeout=settings.http_timeout, headers=headers, follow_redirects=True)
        conn = connect(settings.db_path)
        try:
            for name in migrate(conn):
                logging.getLogger("db").info("applied migration %s", name)
        finally:
            conn.close()
        app.state.gamedata = GameDataService([EspnProvider(client), SleeperProvider(client)])
        app.state.http = client                        # player news (social/news.py)
        tasks = []
        if settings.poll_enabled:
            tasks.append(asyncio.create_task(run_poller(app.state.gamedata, settings.poll_interval)))
            tasks.append(asyncio.create_task(
                run_lifecycle(settings.db_path, app.state.gamedata, settings.lifecycle_interval)))
            tasks.append(asyncio.create_task(run_draft_clock(settings.db_path, lambda: app.state.clock())))
            # score updates at their Eastern times (notifications/alerts.py)
            tasks.append(asyncio.create_task(run_alerts(settings.db_path, lambda: app.state.gamedata, lambda: app.state.clock())))
            # past seasons' stat lines for the draft room (2011 on; fetched once, then topped up)
            tasks.append(asyncio.create_task(run_history(settings.db_path, lambda: app.state.gamedata)))
            # live scoring: every 15 s at game time, rescore the current week, write it, push the changes
            tasks.append(asyncio.create_task(
                run_live(settings.db_path, lambda: app.state.gamedata, app.state.live, settings.live_interval)))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            await client.aclose()

    app = FastAPI(title="Gridiron", lifespan=lifespan)
    app.state.settings = settings
    app.state.db_path = settings.db_path
    app.state.login_throttle = Throttle(limit=8, window_seconds=15 * 60)
    app.state.clock = lambda: datetime.now(timezone.utc)  # tests replace this to control time
    app.state.live = Broadcaster()
    app.state.exporter = Exporter(settings.db_path.parent, settings.legacy_db_path)   # Shakuro pages' league.db

    # the phone app (Capacitor) runs from its own origin; it may read the league and call the API with its token
    app.add_middleware(CORSMiddleware, allow_origins=list(APP_ORIGINS) + list(settings.allowed_origins), allow_credentials=False, allow_methods=["*"],
                       allow_headers=["Authorization", "Content-Type", "X-Gridiron-App"], max_age=600)

    @app.middleware("http")
    async def same_origin_writes(request: Request, call_next):
        # CSRF defense in depth (cookies are also SameSite=Lax): a browser-sent write must
        # come from this site. Requests with no Origin header (curl, tests) are not browsers.
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            # the phone app authenticates with a bearer token, which a browser never attaches by itself: not a CSRF risk
            app_call = (request.headers.get("authorization") or "")[:7].lower() == "bearer " or (
                origin in APP_ORIGINS and request.url.path == "/api/auth/login")
            if origin and not app_call and origin not in settings.allowed_origins and origin.split("://", 1)[-1] != request.headers.get("host"):
                return JSONResponse({"detail": "cross-origin request blocked"}, status_code=403)
        response = await call_next(request)
        if request.method == "GET" and not request.url.path.startswith("/api/"):
            # Pages, CSS and JS revalidate on every load (a 304 when unchanged). Without this browsers reuse a stale copy
            # from the ETag/Last-Modified heuristic, so a stylesheet fix doesn't show up until the cache expires.
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    app.include_router(gamedata_router)
    app.include_router(media_router)
    app.include_router(auth_router)
    app.include_router(leagues_router)
    app.include_router(league_history_router)
    app.include_router(scoring_router)
    app.include_router(rosters_router)
    app.include_router(matchups_router)
    app.include_router(brackets_router)
    app.include_router(transactions_router)
    app.include_router(draft_router)
    app.include_router(live_router)
    app.include_router(export_router)
    app.include_router(notifications_router)
    app.include_router(social_router)
    app.include_router(setup_router)
    app.include_router(site_router)
    app.include_router(hosting_router)

    @app.get("/api/health")
    async def health():
        return {"ok": True}

    for name in STATIC_DIRS:
        if (settings.public_dir / name).is_dir():
            app.mount(f"/{name}", StaticFiles(directory=settings.public_dir / name), name=name)

    @app.get("/reset", include_in_schema=False)
    async def reset(token: str = ""):
        """Password reset links (`/reset?token=...`) land on the sign-in page, which asks for the new password."""
        return RedirectResponse("/pages/members/login.html" + (f"?reset={quote(token, safe='')}" if token else ""), status_code=302)

    @app.get("/join", include_in_schema=False)
    async def join(token: str = ""):
        """Invite links (`/join?token=...`) land on the members sign-up page."""
        return RedirectResponse("/pages/members/login.html" + (f"?token={quote(token, safe='')}" if token else ""), status_code=302)

    @app.get("/host", include_in_schema=False)
    async def host(token: str = ""):
        """Host links (`/host?token=...`) land on setup, which signs the person up (or in) and starts their league."""
        return RedirectResponse("/pages/setup.html" + (f"?host={quote(token, safe='')}" if token else ""), status_code=302)

    @app.get("/index.html", include_in_schema=False)
    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(settings.public_dir / "index.html")

    return app


logging.basicConfig(level=logging.INFO)
app = create_app()
