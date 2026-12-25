"""/api/leagues/{id}/teams/{team}/roster|lineup|score and /api/leagues/{id}/roster-slots"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, StrictInt, StrictStr

from ..auth.deps import current_user
from ..db import get_db
from ..gamedata.service import AllProvidersFailed, GameDataService
from ..leagues import service as leagues
from ..scoring import service as scoring_rules
from . import playerstats, projections, scoring, service

router = APIRouter(prefix="/api/leagues/{league_id}", tags=["rosters"])


class Assignment(BaseModel):
    player_id: StrictInt
    slot: StrictStr


class LineupBody(BaseModel):
    assignments: list[Assignment]


class SlotsBody(BaseModel):
    slots: dict[str, StrictInt]
    move_extras_to_bench: bool = False
    flex_positions: list[str] | None = None      # which positions the FLEX slots take (None: unchanged)


def get_gamedata(request: Request) -> GameDataService:
    return request.app.state.gamedata


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except leagues.LeagueError as e:
        raise HTTPException(e.status, str(e))


def _league(conn: sqlite3.Connection, league_id: int, user) -> sqlite3.Row:
    _guard(leagues.require_member, conn, league_id, user["id"])
    return conn.execute("SELECT * FROM leagues WHERE id = ?", (league_id,)).fetchone()


async def _locks(svc: GameDataService, lg: sqlite3.Row) -> dict[str, bool]:
    games = (await svc.scoreboard(lg["season"], lg["current_week"])).data
    return service.locked_teams(games)


@router.get("/teams/{team_id}/roster")
async def get_roster(
    league_id: int, team_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
    svc: GameDataService = Depends(get_gamedata),
):
    lg = _league(conn, league_id, user)
    team = _guard(service.team_row, conn, league_id, team_id)
    try:
        locks = await _locks(svc, lg)
    except AllProvidersFailed:
        locks = None  # can't tell; viewing is fine, editing will refuse
    entries = service.roster(conn, league_id, team_id)
    for e in entries:
        e["locked"] = None if locks is None else service.is_locked(e, locks)
    return {"team": {"id": team["id"], "name": team["name"], "owner_name": team["owner_name"]},
            "week": lg["current_week"], "slots": service.slot_counts(conn, league_id), "entries": entries,
            "flex_positions": list(service.flex_positions(conn, league_id)),
            "can_edit": team["user_id"] == user["id"] or leagues.role_in(conn, league_id, user["id"]) == "commissioner"}


@router.get("/teams/{team_id}/player-stats")
async def get_player_stats(
    request: Request, league_id: int, team_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
    svc: GameDataService = Depends(get_gamedata),
):
    """Opponent, points (this week, last week, season, average) and last game's line for each player on the roster."""
    lg = _league(conn, league_id, user)
    _guard(service.team_row, conn, league_id, team_id)
    out = await playerstats.player_stats(conn, svc, league_id, team_id)
    # this week's projection for each player, scored with the league's rules (projections.py)
    proj = await projections.projected_points(conn, getattr(request.app.state, "http", None), league_id, lg["season"], out["week"],
                                              [int(pid) for pid in out["players"]])
    for pid, row in out["players"].items():
        row["proj"] = proj.get(int(pid))
    return out


@router.get("/player-stats")
async def get_any_player_stats(
    request: Request, league_id: int, ids: str = Query(..., max_length=1200), user=Depends(current_user),
    conn: sqlite3.Connection = Depends(get_db), svc: GameDataService = Depends(get_gamedata),
):
    """The same numbers as a roster's player-stats, for any players (the Players list: free agents and waivers too).
    ids: comma-separated player ids, at most 100."""
    lg = _league(conn, league_id, user)
    try:
        want = list(dict.fromkeys(int(x) for x in ids.split(",") if x.strip()))
    except ValueError:
        raise HTTPException(422, "ids must be comma-separated player ids")
    if len(want) > 100:
        raise HTTPException(422, "at most 100 players at a time")
    out = await playerstats.stats_for(conn, svc, league_id, playerstats.players_by_id(conn, want))
    proj = await projections.projected_points(conn, getattr(request.app.state, "http", None), league_id, lg["season"], out["week"],
                                              [int(pid) for pid in out["players"]])
    for pid, row in out["players"].items():
        row["proj"] = proj.get(int(pid))
    return out


@router.get("/players/{player_id}/week-points")
async def get_player_week_points(
    league_id: int, player_id: int, week: int | None = Query(None, ge=1, le=service.LAST_WEEK),
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db), svc: GameDataService = Depends(get_gamedata),
):
    """One player's points for a week (this week by default, live while his game is on), stat by stat: what he
    recorded and what each stat was worth under this league's rules for that week."""
    lg = _league(conn, league_id, user)
    week = week or lg["current_week"]
    if week > lg["current_week"]:
        raise HTTPException(422, f"week {week} has not started")
    p = conn.execute("SELECT id, position FROM players WHERE id = ?", (player_id,)).fetchone()
    if p is None:
        raise HTTPException(404, "player not found")
    try:
        stats = await svc.week_stats(lg["season"], week)
    except AllProvidersFailed as e:
        raise HTTPException(503, f"game data unavailable: {e}")
    points, lines = scoring.score_entry(player_id, p["position"], stats, scoring_rules.rules_at(conn, league_id, week))
    return {"player_id": player_id, "week": week, "points": round(points, 2), "final": stats.complete,
            "lines": [{**ln, "group": ln["category"].split(".", 1)[0], "label": ln["category"].split(".", 1)[-1]} for ln in lines]}


@router.put("/teams/{team_id}/lineup")
async def put_lineup(
    league_id: int, team_id: int, body: LineupBody, user=Depends(current_user),
    conn: sqlite3.Connection = Depends(get_db), svc: GameDataService = Depends(get_gamedata),
):
    lg = _league(conn, league_id, user)
    pids = [a.player_id for a in body.assignments]
    if len(pids) != len(set(pids)):
        raise HTTPException(422, "a player appears more than once")
    try:
        locks = await _locks(svc, lg)
    except AllProvidersFailed:
        # Fail closed: without the schedule we can't prove a player's game hasn't started.
        raise HTTPException(503, "game schedule unavailable; can't verify lineup locks right now")
    return _guard(service.set_lineup, conn, league_id, team_id, user["id"],
                  {a.player_id: a.slot for a in body.assignments}, locks)


@router.get("/teams/{team_id}/score")
async def get_score(
    league_id: int, team_id: int, week: int | None = Query(None, ge=1, le=service.LAST_WEEK),
    breakdown: bool = False, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
    svc: GameDataService = Depends(get_gamedata),
):
    lg = _league(conn, league_id, user)
    _guard(service.team_row, conn, league_id, team_id)
    week = week or lg["current_week"]
    if week > lg["current_week"]:
        raise HTTPException(422, f"week {week} has not started")
    try:
        stats = await svc.week_stats(lg["season"], week)
    except AllProvidersFailed as e:
        raise HTTPException(503, f"game data unavailable: {e}")
    return _guard(scoring.team_week_score, conn, league_id, team_id, week, stats, breakdown=breakdown)


@router.put("/roster-slots")
def put_roster_slots(
    league_id: int, body: SlotsBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    """Commissioner: change how many of each lineup slot every team has."""
    return _guard(service.update_slot_counts, conn, league_id, user["id"], body.slots, body.move_extras_to_bench, body.flex_positions)
