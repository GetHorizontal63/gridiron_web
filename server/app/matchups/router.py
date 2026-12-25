"""/api/leagues/{id}/standings, /schedule, /matchups"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, StrictInt

from ..auth.deps import current_user
from ..db import get_db
from ..gamedata.service import AllProvidersFailed, GameDataService
from ..leagues import service as leagues
from . import editing, schedule, schedule_file, service
from .standings import TIEBREAKS

router = APIRouter(prefix="/api/leagues/{league_id}", tags=["matchups"])


class ScheduleImport(BaseModel):
    weeks: dict[int, list[tuple[StrictInt, StrictInt]]]  # {week: [[team_id, team_id], ...]}


class TiebreakBody(BaseModel):
    tiebreak: str


class GenerateBody(BaseModel):
    seed: StrictInt = 1
    format: str | None = None          # a schedule format (matchups/formats.py); None keeps the league's


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except leagues.LeagueError as e:
        raise HTTPException(e.status, str(e))


def _member(conn, league_id, user):
    _guard(leagues.require_member, conn, league_id, user["id"])
    return conn.execute("SELECT * FROM leagues WHERE id = ?", (league_id,)).fetchone()


@router.get("/standings")
def get_standings(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return _guard(service.standings, conn, league_id)


@router.get("/schedule")
def get_schedule(
    league_id: int, week: int | None = Query(None, ge=1, le=22),
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    lg = _member(conn, league_id, user)
    return {"schedule_source": lg["schedule_source"], "regular_season_weeks": lg["regular_season_weeks"],
            "matchups": service.week_matchups(conn, league_id, week)}


@router.get("/matchups")
async def get_matchups(
    request: Request, league_id: int, week: int | None = Query(None, ge=1, le=22),
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    """One week's matchups with scores: final from the record, the current week live from lineups and game data."""
    lg = _member(conn, league_id, user)
    week = week or lg["current_week"]
    matchups = service.week_matchups(conn, league_id, week)
    live_error = None
    if week == lg["current_week"] and week > lg["finalized_week"] and matchups:
        svc: GameDataService = request.app.state.gamedata
        try:
            service.apply_live_scores(conn, league_id, matchups, await svc.week_stats(lg["season"], week))
        except AllProvidersFailed:
            live_error = "live scores unavailable right now"
    return {"week": week, "final": week <= lg["finalized_week"], "live_error": live_error, "matchups": matchups}


@router.put("/schedule")
def put_schedule(league_id: int, body: ScheduleImport, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: replace the schedule for the weeks given (each must have every team playing once)."""
    return _guard(schedule.import_schedule, conn, league_id, user["id"], {w: list(g) for w, g in body.weeks.items()})


@router.post("/schedule/import-file")
def import_schedule_file(
    league_id: int, body: dict, dry_run: bool = Query(False), user=Depends(current_user),
    conn: sqlite3.Connection = Depends(get_db),
):
    """Commissioner: import the real schedule from a schedule file (gridiron-schedule/1, teams named by owner).
    Only weeks that haven't started change. `dry_run=true` returns what would happen without writing."""
    if dry_run:
        return _guard(schedule_file.check, conn, league_id, body, user["id"])
    return _guard(schedule_file.apply, conn, league_id, body, user["id"])


@router.post("/schedule/generate")
def generate_schedule(
    league_id: int, body: GenerateBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    """Commissioner: rebuild every week that hasn't started (division double round-robin); played weeks are kept."""
    return _guard(schedule.regenerate_schedule, conn, league_id, user["id"], body.seed, body.format)


@router.put("/tiebreak")
def put_tiebreak(league_id: int, body: TiebreakBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: choose how teams level on record are ordered. Locked once the regular season is over."""
    _guard(leagues.require_commissioner, conn, league_id, user["id"])
    if body.tiebreak not in TIEBREAKS:
        raise HTTPException(422, f"tiebreak must be one of: {', '.join(TIEBREAKS)}")
    lg = conn.execute("SELECT finalized_week, regular_season_weeks FROM leagues WHERE id = ?", (league_id,)).fetchone()
    if lg["finalized_week"] >= lg["regular_season_weeks"]:
        raise HTTPException(409, "the regular season is over; the tiebreak can no longer change")
    conn.execute("UPDATE leagues SET tiebreak = ? WHERE id = ?", (body.tiebreak, league_id))
    conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'tiebreak.update', ?)",
                 (league_id, user["id"], body.tiebreak))
    return {"tiebreak": body.tiebreak}


class SwapTeamsBody(BaseModel):
    week: StrictInt
    team_a: StrictInt
    team_b: StrictInt


class SwapWeeksBody(BaseModel):
    week_a: StrictInt
    week_b: StrictInt


@router.post("/schedule/swap-teams")
def swap_teams(league_id: int, body: SwapTeamsBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: swap two teams' places within one week (each takes the other's opponent)."""
    return _guard(editing.swap_teams, conn, league_id, user["id"], body.week, body.team_a, body.team_b)


@router.post("/schedule/swap-weeks")
def swap_weeks(league_id: int, body: SwapWeeksBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: exchange two whole unplayed weeks."""
    return _guard(editing.swap_weeks, conn, league_id, user["id"], body.week_a, body.week_b)


@router.get("/schedule/check")
def check_schedule(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Errors and warnings for the current schedule (missing games, doubled-up teams, unusual pairings)."""
    _member(conn, league_id, user)
    return editing.check_schedule(conn, league_id)


@router.post("/schedule/validate")
def validate_schedule(league_id: int, body: ScheduleImport, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: check a draft (the weeks being edited) against the rest of the schedule without saving it."""
    _guard(leagues.require_commissioner, conn, league_id, user["id"])
    return editing.check_schedule(conn, league_id, {w: list(g) for w, g in body.weeks.items()})


class SeasonLengthBody(BaseModel):
    weeks: StrictInt


@router.put("/regular-season")
def put_regular_season(league_id: int, body: SeasonLengthBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: set the regular season's length (shorten it to make room for longer playoff rounds)."""
    return _guard(editing.set_regular_season_length, conn, league_id, user["id"], body.weeks)


@router.get("/matchups/{matchup_id}/timeline")
async def matchup_timeline(request: Request, league_id: int, matchup_id: int, user=Depends(current_user),
                           conn: sqlite3.Connection = Depends(get_db)):
    """The matchup's score over time, play by play: each side's starters and every change to its total (with the NFL
    play that made it: game, quarter, clock, wall clock, text). A week the live loop didn't record is read now."""
    from ..live import plays
    _guard(leagues.require_member, conn, league_id, user["id"])
    m = conn.execute("SELECT m.week, l.season, l.current_week FROM matchups m JOIN leagues l ON l.id = m.league_id "
                     "WHERE m.id = ? AND m.league_id = ?", (matchup_id, league_id)).fetchone()
    if m is None:
        raise HTTPException(404, "matchup not found")
    from ..rosters import projections
    svc: GameDataService = request.app.state.gamedata
    if m["week"] <= (m["current_week"] or 0) and not conn.execute(
            "SELECT 1 FROM fantasy_play_points WHERE league_id = ? AND week = ? LIMIT 1", (league_id, m["week"])).fetchone():
        try:
            games = (await svc.scoreboard(m["season"], m["week"])).data
            await plays.record_week(conn, svc, league_id, m["season"], m["week"], games)
        except AllProvidersFailed:
            pass                                    # no game data right now: show what's recorded
    out = _guard(plays.timeline, conn, league_id, matchup_id)
    # for the win probability over time: each starter's projection and his NFL game's kickoff and state
    try:
        games = {}
        for g in (await svc.scoreboard(m["season"], m["week"])).data:
            for t in (g.home, g.away):
                games[t.team.abbr] = {"kickoff": g.kickoff.isoformat(), "state": g.status.state}
    except AllProvidersFailed:
        games = {}
    ids = [p["player_id"] for side in out["sides"].values() for p in side["starters"]]
    proj = await projections.projected_points(conn, getattr(request.app.state, "http", None), league_id, m["season"], m["week"], ids)
    for side in out["sides"].values():
        for p in side["starters"]:
            g = games.get(p["nfl_team"] or "")
            p.update(proj=proj.get(p["player_id"]), kickoff=g["kickoff"] if g else None, game_state=g["state"] if g else None)
    return out
