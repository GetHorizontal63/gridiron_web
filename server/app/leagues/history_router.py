"""A league's own history: import past seasons from ESPN or Sleeper (commissioner), link teams to the imported managers,
and the files the history pages read (members only).

  GET    /api/leagues/{id}/history                 what's imported, and the running import's progress
  POST   /api/leagues/{id}/history/import          commissioner: start an import (ESPN or Sleeper)
  GET    /api/leagues/{id}/history/owners          imported managers and this season's teams, with their links
  PUT    /api/leagues/{id}/history/owners          commissioner: {"links": {team_id: owner_id or null}}
  GET    /api/leagues/{id}/history/league.db       the league's history file (imported + its Gridiron seasons)
  GET    /api/leagues/{id}/history/team_names.json {owner: {season: team name}}
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, StrictInt

from ..auth.deps import current_user
from ..db import get_db, transaction
from ..espn import importer as espn
from ..export.history import Exporter, team_names
from ..sleeper import importer as sleeper
from . import history, service

log = logging.getLogger("history")
router = APIRouter(prefix="/api/leagues/{league_id}/history", tags=["history"])
PRIVATE = {"Cache-Control": "private, no-cache"}


class ImportBody(BaseModel):
    source: Literal["espn", "sleeper"]
    league: str = Field(min_length=1, max_length=40, pattern=r"^[0-9]+$")    # ESPN or Sleeper league id
    first_season: StrictInt | None = None
    last_season: StrictInt | None = None
    espn_s2: str | None = Field(None, max_length=1000)                     # ESPN private leagues only; never stored
    swid: str | None = Field(None, max_length=60)


class LinksBody(BaseModel):
    links: dict[int, int | None]


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.LeagueError as e:
        raise HTTPException(e.status, str(e))


def _data(request: Request):
    return request.app.state.settings.db_path.parent


def _jobs(request: Request) -> dict:
    st = request.app.state
    if not hasattr(st, "league_history_jobs"):
        st.league_history_jobs = {}
    return st.league_history_jobs


def _exporter(request: Request, key: int) -> Exporter:
    st = request.app.state
    if not hasattr(st, "league_exporters"):
        st.league_exporters = {}
    if key not in st.league_exporters:
        d = history.folder(_data(request), key)
        st.league_exporters[key] = Exporter(d, d / "league.db", out=d / "export.db", owner_col="history_owner_id")
    return st.league_exporters[key]


@router.get("")
def status(request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    role = _guard(service.require_member, conn, league_id, user["id"])
    key = history.key_of(conn, league_id)
    job = _jobs(request).get(key)
    return {"imported": history.meta(_data(request), key), "can_import": role == "commissioner",
            "job": job.view() if job and role == "commissioner" else None}


@router.post("/import", status_code=202)
async def start(body: ImportBody, request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.require_commissioner, conn, league_id, user["id"])
    this_year = datetime.now(timezone.utc).year
    first, last = body.first_season, body.last_season
    if first is not None or last is not None:
        first, last = sorted((first or last, last or first))
        if not 2004 <= first <= last <= this_year + 1 or last - first > 30:
            raise HTTPException(422, "choose seasons between 2004 and next year")
    elif body.source == "espn":
        raise HTTPException(422, "choose the seasons to import from ESPN")
    jobs = _jobs(request)
    if any(j.state == "running" for j in jobs.values()):
        raise HTTPException(409, "an import is already running on this server; try again when it finishes")
    with transaction(conn):
        key = history.claim_key(conn, league_id)
    out = history.folder(_data(request), key) / "league.db"
    out.parent.mkdir(parents=True, exist_ok=True)
    seasons = list(range(first, last + 1)) if first is not None else None
    gamedata = request.app.state.gamedata
    db_path, data = request.app.state.settings.db_path, _data(request)
    job = jobs[key] = espn.Progress()
    job.state = "running"
    job.say(f"Starting: {'ESPN' if body.source == 'espn' else 'Sleeper'} league {body.league}"
            + (f", {first}-{last}" if first is not None else ", every season"))

    async def go():
        try:
            if body.source == "espn":
                result = await espn.run_import(out, int(body.league), seasons, espn_s2=body.espn_s2, swid=body.swid,
                                               gamedata=gamedata, progress=job)
            else:
                result = await sleeper.run_import(out, body.league, seasons, gamedata=gamedata, progress=job)
            history.write_meta(data, key, body.source, body.league, result)
            from ..db import connect
            c = connect(db_path)
            try:
                with transaction(c):
                    linked = history.auto_link(c, data, key)
            finally:
                c.close()
            job.say(f"Linked {linked} team{'s' if linked != 1 else ''} to their managers by name")
        except espn.ImportError_ as e:
            job.state, job.error = "failed", str(e)
            job.say("Stopped: " + str(e))
        except Exception as e:                                   # never leave the page spinning
            log.exception("history import failed")
            job.state, job.error = "failed", f"unexpected error ({e.__class__.__name__}); see the server log"
            job.say("Stopped: " + job.error)

    st = request.app.state
    if not hasattr(st, "history_tasks"):
        st.history_tasks = set()                         # keep a reference so the task isn't collected mid-import
    task = asyncio.create_task(go())
    request.app.state.history_tasks.add(task)
    task.add_done_callback(request.app.state.history_tasks.discard)
    return job.view()


@router.get("/owners")
def owners(request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.require_member, conn, league_id, user["id"])
    return history.links(conn, _data(request), league_id)


@router.put("/owners")
def set_owners(body: LinksBody, request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.require_commissioner, conn, league_id, user["id"])
    with transaction(conn):
        return _guard(history.set_links, conn, _data(request), league_id, body.links)


@router.get("/league.db", include_in_schema=False)
def league_db(request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.require_member, conn, league_id, user["id"])
    key = history.key_of(conn, league_id)
    path = _exporter(request, key).current(conn, history.seasons_of(conn, key))
    # every season the stat history covers: weekly points, projections, values, roles (the player modal's numbers)
    from ..history import values
    from .router import league_values
    sig, data = league_values(request, conn, league_id)
    values.apply(path, data, f"{sig}:{league_id}")
    return FileResponse(path, media_type="application/vnd.sqlite3", headers=PRIVATE)


@router.get("/team_names.json", include_in_schema=False)
def names(request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.require_member, conn, league_id, user["id"])
    key = history.key_of(conn, league_id)
    d = history.folder(_data(request), key)
    return JSONResponse(team_names(conn, d / "team_names.json", history.seasons_of(conn, key), history.owner_names(_data(request), key)),
                        headers=PRIVATE)
