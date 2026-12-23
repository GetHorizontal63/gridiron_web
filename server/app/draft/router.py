"""/api/leagues/{id}/draft and the start-a-new-season endpoint."""

from __future__ import annotations

import sqlite3
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

from ..auth.deps import current_user
from ..db import get_db
from ..leagues import service as leagues
from ..leagues.rollover import rollover_league
from . import service

router = APIRouter(prefix="/api/leagues/{league_id}", tags=["draft"])


class CreateBody(BaseModel):
    rounds: StrictInt | None = None
    seconds_per_pick: StrictInt = 60
    scheduled_at: StrictStr | None = None


class SettingsBody(BaseModel):
    rounds: StrictInt | None = None
    seconds_per_pick: StrictInt | None = None
    scheduled_at: StrictStr | None = None
    clear_scheduled_at: StrictBool = False


class OrderBody(BaseModel):
    team_ids: list[StrictInt]


class RandomBody(BaseModel):
    seed: StrictInt | None = None


class PickBody(BaseModel):
    player_id: StrictInt


class QueueBody(BaseModel):
    player_ids: list[StrictInt]


class RolloverBody(BaseModel):
    season: StrictInt


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except leagues.LeagueError as e:
        raise HTTPException(e.status, str(e))


def _now(request: Request) -> datetime:
    return request.app.state.clock()


@router.post("/rollover", status_code=201)
def rollover(league_id: int, body: RolloverBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: start next season's league (same teams, owners, slots, limits and scoring), ready for a draft."""
    return _guard(rollover_league, conn, league_id, user["id"], body.season)


@router.post("/draft", status_code=201)
def create(request: Request, league_id: int, body: CreateBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return _guard(service.create_draft, conn, league_id, user["id"], rounds=body.rounds, seconds=body.seconds_per_pick,
                  scheduled_at=body.scheduled_at, legacy_path=request.app.state.settings.legacy_db_path)


@router.get("/draft")
def state(request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Everything the draft room shows; also runs the pick clock, so it is never stale."""
    return _guard(service.view, conn, league_id, user["id"], _now(request))


@router.put("/draft/settings")
def settings(league_id: int, body: SettingsBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    changes = body.model_dump(exclude_none=True, exclude={"clear_scheduled_at"})
    if body.clear_scheduled_at:
        changes["scheduled_at"] = None
    return _guard(service.update_settings, conn, league_id, user["id"], changes)


@router.put("/draft/order")
def order(league_id: int, body: OrderBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return {"order": _guard(service.set_order, conn, league_id, user["id"], body.team_ids)}


@router.post("/draft/randomize")
def randomize(league_id: int, body: RandomBody | None = None, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return {"order": _guard(service.randomize_order, conn, league_id, user["id"], body.seed if body else None)}


@router.post("/draft/start")
def start(request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return _guard(service.start, conn, league_id, user["id"], _now(request))


@router.post("/draft/pause")
def pause(request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return _guard(service.pause, conn, league_id, user["id"], _now(request))


@router.post("/draft/resume")
def resume(request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return _guard(service.resume, conn, league_id, user["id"], _now(request))


@router.post("/draft/pick", status_code=201)
def pick(request: Request, league_id: int, body: PickBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return _guard(service.make_pick, conn, league_id, user["id"], body.player_id, _now(request))


@router.post("/draft/undo")
def undo(request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return _guard(service.undo_last_pick, conn, league_id, user["id"], _now(request))


@router.get("/draft/players")
def players(league_id: int, q: str | None = Query(None, max_length=60), position: str | None = Query(None, max_length=5),
            limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), user=Depends(current_user),
            conn: sqlite3.Connection = Depends(get_db)):
    _guard(leagues.require_member, conn, league_id, user["id"])
    return {"players": _guard(service.available_players, conn, league_id, q=q, position=position, limit=limit, offset=offset)}


@router.get("/draft/rankings")
def get_rankings(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Your pre-draft board (the league's default ranking until you save your own)."""
    from . import rankings
    return _guard(rankings.get_rankings, conn, league_id, user["id"])


@router.put("/draft/rankings")
def put_rankings(league_id: int, body: QueueBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    from . import rankings
    return _guard(rankings.set_rankings, conn, league_id, user["id"], body.player_ids)


@router.delete("/draft/rankings")
def reset_rankings(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Back to the league's default ranking."""
    from . import rankings
    return _guard(rankings.set_rankings, conn, league_id, user["id"], [])


@router.get("/draft/teams/{team_id}/queue")
def get_queue(league_id: int, team_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return {"queue": _guard(service.queue_for, conn, league_id, user["id"], team_id)}


class AutodraftBody(BaseModel):
    on: StrictBool


@router.put("/draft/teams/{team_id}/autodraft")
def put_autodraft(request: Request, league_id: int, team_id: int, body: AutodraftBody, user=Depends(current_user),
                  conn: sqlite3.Connection = Depends(get_db)):
    return _guard(service.set_autodraft, conn, league_id, user["id"], team_id, body.on, _now(request))


@router.put("/draft/teams/{team_id}/queue")
def put_queue(league_id: int, team_id: int, body: QueueBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return {"queue": _guard(service.set_queue, conn, league_id, user["id"], team_id, body.player_ids)}
