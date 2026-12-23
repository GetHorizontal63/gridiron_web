"""/api/setup (first run) and /api/history (importing a league's history from ESPN, setting a season up from it)."""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, StrictBool, StrictInt

from ..auth import service as auth
from ..auth.deps import current_user
from ..auth.router import _me, _set_cookie
from ..db import get_db
from ..espn.importer import ImportError_, Progress, run_import
from ..site import service as site
from . import service

log = logging.getLogger("setup")
router = APIRouter(tags=["setup"])


class AdminBody(BaseModel):
    email: str
    display_name: str
    password: str
    site_name: str | None = Field(None, max_length=80)


class LeagueBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    season: StrictInt
    teams: StrictInt = 10
    divisions: StrictInt = 2
    regular_weeks: StrictInt = 14
    playoff_per_division: StrictInt = 2
    public: StrictBool | None = None      # admin only: its seasons go into the public league.db (default: if no league does yet)


class ImportBody(BaseModel):
    espn_league_id: StrictInt
    first_season: StrictInt
    last_season: StrictInt
    espn_s2: str | None = Field(None, max_length=1000)
    swid: str | None = Field(None, max_length=60)


class FromImportBody(BaseModel):
    season: StrictInt
    owner: str = Field(min_length=1, max_length=60)
    name: str | None = Field(None, max_length=60)


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (service.SetupError, site.SiteError) as e:
        raise HTTPException(e.status, str(e))


def _tz() -> str:
    return os.environ.get("GRIDIRON_TZ") or os.environ.get("TZ") or "America/New_York"


def _job(request: Request) -> Progress:
    st = request.app.state
    if not hasattr(st, "history_job"):
        st.history_job = Progress()
    return st.history_job


@router.get("/api/setup")
def setup_status(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    return {"needs_setup": site.needs_setup(conn), "import": _job(request).view(),
            "season": datetime.now(timezone.utc).year if datetime.now(timezone.utc).month >= 3 else datetime.now(timezone.utc).year - 1}


@router.post("/api/setup/admin", status_code=201)
def make_admin(body: AdminBody, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)):
    """The first account on a new install. Signs it in."""
    user_id = _guard(service.create_admin, conn, body.email, body.display_name, body.password, body.site_name)
    token = auth.create_session(conn, user_id, request.app.state.settings.session_days)
    _set_cookie(request, response, token)
    return _me(conn, auth.user_for_token(conn, token))


@router.post("/api/setup/league", status_code=201)
async def make_league(body: LeagueBody, request: Request, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Admin: a brand-new league (no history). The admin gets team 1 and is commissioner; the other invites come back."""
    out = _guard(service.new_league, conn, user["id"], name=body.name, season=body.season, teams=body.teams, divisions=body.divisions,
                 regular_weeks=body.regular_weeks, playoff_per_division=body.playoff_per_division, public=body.public,
                 invite_days=request.app.state.settings.invite_days, timezone=_tz())
    _load_players_soon(request)
    return out


@router.get("/api/history/import")
def import_status(request: Request, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(site.require_admin, conn, user["id"])
    return _job(request).view()


@router.post("/api/history/import", status_code=202)
async def start_import(body: ImportBody, request: Request, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Admin: import the league's history from ESPN in the background. The cookies are used for this import only."""
    _guard(site.require_admin, conn, user["id"])
    job = _job(request)
    if job.state == "running":
        raise HTTPException(409, "an import is already running")
    first, last = sorted((body.first_season, body.last_season))
    if not 2004 <= first <= last <= datetime.now(timezone.utc).year + 1 or last - first > 30:
        raise HTTPException(422, "choose seasons between 2004 and next year")
    seasons = list(range(first, last + 1))
    history = request.app.state.settings.legacy_db_path
    gamedata = request.app.state.gamedata
    job.__init__()
    job.state, job.total = "running", len(seasons) * 22
    job.say(f"Starting: ESPN league {body.espn_league_id}, {first}-{last}")

    async def go():
        try:
            await run_import(history, body.espn_league_id, seasons, espn_s2=body.espn_s2, swid=body.swid, gamedata=gamedata, progress=job)
        except ImportError_ as e:
            job.state, job.error = "failed", str(e)
            job.say("Stopped: " + str(e))
        except Exception as e:                                   # never leave the page spinning
            log.exception("ESPN import failed")
            job.state, job.error = "failed", f"unexpected error ({e.__class__.__name__}); see the server log"
            job.say("Stopped: " + job.error)

    request.app.state.history_task = asyncio.create_task(go())
    return job.view()


@router.post("/api/history/league", status_code=201)
async def league_from_history(body: FromImportBody, request: Request, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Admin: set a season up here from the imported history; the admin takes their own team as commissioner."""
    name = body.name or site.get(conn, "site_name", site.DEFAULT_NAME) or site.DEFAULT_NAME
    out = _guard(service.league_from_import, conn, user["id"], request.app.state.settings.legacy_db_path, season=body.season,
                 owner=body.owner, name=name[:60], invite_days=request.app.state.settings.invite_days, timezone=_tz())
    _load_players_soon(request)
    return out


def _load_players_soon(request: Request) -> None:
    """Fill the player pool right away (the lifecycle loop would do it within minutes) so the draft can start."""
    async def go():
        from ..db import connect
        from ..rosters.lifecycle import upsert_registry
        from ..leagues.teamplayers import ensure_team_players
        try:
            fetched = await request.app.state.gamedata.players()
        except Exception:
            return
        conn = connect(request.app.state.settings.db_path)
        try:
            with conn:
                upsert_registry(conn, fetched.data)
                ensure_team_players(conn)
        finally:
            conn.close()
    try:
        asyncio.get_running_loop().create_task(go())
    except RuntimeError:
        pass
