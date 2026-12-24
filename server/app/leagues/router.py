"""/api/leagues: league info, teams, scoring, and commissioner invite management."""

from __future__ import annotations

import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..auth.deps import current_user
from ..db import get_db, transaction
from . import divisions as division_setup
from . import franchise
from . import season as season_setup
from . import service

router = APIRouter(prefix="/api/leagues", tags=["leagues"])


class TeamUpdate(BaseModel):
    name: str | None = None
    owner_name: str | None = None
    abbrev: str | None = None
    logo: str | None = None


class LogoUpload(BaseModel):
    filename: str = Field(max_length=200)
    data: str = Field(max_length=3_000_000)           # base64 (a data: URL is fine too)


class SeasonBody(BaseModel):
    regular_season_weeks: int
    schedule_format: str | None = None
    replay: bool = False             # also redraw the weeks already played (results come from the recorded scores)


class TeamAdd(BaseModel):
    name: str | None = Field(None, max_length=40)
    owner_name: str | None = Field(None, max_length=40)
    division_id: int | None = None


class TeamRelease(BaseModel):
    owner_name: str | None = Field(None, max_length=40)


class InviteCreate(BaseModel):
    team_id: int
    role: Literal["manager", "commissioner"] = "manager"


def _guard(fn, *args):
    try:
        return fn(*args)
    except service.LeagueError as e:
        raise HTTPException(e.status, str(e))


class DivisionIn(BaseModel):
    name: str
    team_ids: list[int]


class DivisionsBody(BaseModel):
    divisions: list[DivisionIn]
    schedule_format: str = "auto"
    seed: int | None = None


@router.get("/{league_id}/divisions")
def get_divisions(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """The divisions, which teams are in each, and the schedule formats that fit them."""
    _guard(service.require_member, conn, league_id, user["id"])
    return _guard(division_setup.describe, conn, league_id)


@router.put("/{league_id}/divisions")
def put_divisions(league_id: int, body: DivisionsBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner, before the season starts: set the divisions and rebuild the schedule in the chosen format."""
    return _guard(division_setup.save, conn, league_id, user["id"], [d.model_dump() for d in body.divisions],
                  body.schedule_format, body.seed)


@router.put("/{league_id}/season")
def put_season(league_id: int, body: SeasonBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: the regular season's length and schedule format, rebuilt now (played weeks too with `replay`)."""
    with transaction(conn):
        return _guard(season_setup.set_season, conn, league_id, user["id"], body.regular_season_weeks,
                      body.schedule_format, body.replay)


@router.get("")
def my_leagues(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return service.memberships(conn, user["id"])


@router.get("/{league_id}")
def league_detail(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    role = _guard(service.require_member, conn, league_id, user["id"])
    lg = dict(conn.execute("SELECT * FROM leagues WHERE id = ?", (league_id,)).fetchone())
    slots = [dict(r) for r in conn.execute(
        "SELECT slot, count FROM roster_slots WHERE league_id = ? ORDER BY position", (league_id,))]
    divisions = [dict(r) for r in conn.execute(
        "SELECT id, name FROM divisions WHERE league_id = ? ORDER BY name", (league_id,))]
    return {**lg, "your_role": role, "roster_slots": slots, "divisions": divisions,
            "teams_editable": franchise.teams_editable(conn, league_id)}


@router.get("/{league_id}/players/{player_id}/seasons")
def player_seasons(league_id: int, player_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """A player's past regular seasons (2011 on) scored with this league's rules: [{season, games, points, avg}]."""
    from ..history import stats as history
    _guard(service.require_member, conn, league_id, user["id"])
    history.ensure_league(conn, league_id)
    return {"player_id": player_id, "seasons": history.player_seasons(conn, league_id, player_id)}


@router.get("/{league_id}/teams")
def teams(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.require_member, conn, league_id, user["id"])
    rows = conn.execute(
        """SELECT t.id, t.name, t.abbrev, t.logo, t.owner_name, t.legacy_owner_id AS history_owner_id, t.division_id, d.name AS division,
                  t.user_id IS NOT NULL AS claimed, t.user_id = ? AS is_yours
           FROM teams t LEFT JOIN divisions d ON d.id = t.division_id
           WHERE t.league_id = ? ORDER BY d.name, t.name""",
        (user["id"], league_id),
    )
    return [{**dict(r), "claimed": bool(r["claimed"]), "is_yours": bool(r["is_yours"])} for r in rows]


@router.patch("/{league_id}/teams/{team_id}")
def edit_team(
    league_id: int, team_id: int, body: TeamUpdate,
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    with transaction(conn):
        team = _guard(service.update_team, conn, league_id, team_id, user["id"], body.model_dump(exclude_unset=True))
    return {k: team[k] for k in ("id", "name", "abbrev", "logo", "owner_name")}


@router.post("/{league_id}/teams", status_code=201)
def add_team(request: Request, league_id: int, body: TeamAdd, user=Depends(current_user),
             conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner, before the draft: add a team and get its invite link."""
    with transaction(conn):
        return _guard(franchise.add_team, conn, league_id, user["id"], request.app.state.settings.invite_days,
                      body.name, body.owner_name, body.division_id)


@router.delete("/{league_id}/teams/{team_id}")
def remove_team(league_id: int, team_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner, before the draft: remove a team."""
    with transaction(conn):
        return _guard(franchise.remove_team, conn, league_id, user["id"], team_id)


@router.post("/{league_id}/teams/{team_id}/release")
def release_team(league_id: int, team_id: int, body: TeamRelease | None = None, user=Depends(current_user),
                 conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: hand a team over. The departing manager is unlinked (with their history); invite the next one."""
    with transaction(conn):
        return _guard(franchise.release_team, conn, league_id, user["id"], team_id, body.owner_name if body else None)


@router.post("/{league_id}/teams/{team_id}/logo")
def upload_team_logo(
    request: Request, league_id: int, team_id: int, body: LogoUpload,
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    """The team's manager (or the commissioner): upload the team's own logo."""
    with transaction(conn):
        team = _guard(service.save_team_logo, conn, request.app.state.settings.db_path.parent, league_id, team_id, user["id"],
                      body.filename, body.data)
    return {k: team[k] for k in ("id", "name", "abbrev", "logo", "owner_name")}


@router.get("/{league_id}/invites")
def invites(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.require_commissioner, conn, league_id, user["id"])
    return service.list_invites(conn, league_id)


@router.post("/{league_id}/invites", status_code=201)
def make_invite(
    league_id: int, body: InviteCreate, request: Request,
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    """The raw token is returned once; only its hash is stored."""
    _guard(service.require_commissioner, conn, league_id, user["id"])
    days = request.app.state.settings.invite_days
    with transaction(conn):
        invite_id, token = _guard(service.create_invite, conn, league_id, body.team_id, body.role, days)
        conn.execute(
            "INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'invite.create', ?)",
            (league_id, user["id"], f"team {body.team_id} as {body.role}"),
        )
    return {"id": invite_id, "token": token, "join_path": f"/join?token={token}"}


@router.delete("/{league_id}/invites/{invite_id}", status_code=204)
def revoke(league_id: int, invite_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.require_commissioner, conn, league_id, user["id"])
    _guard(service.revoke_invite, conn, league_id, invite_id)


# -- the website's player files (js/players.js), from the stat history with this league's scoring ---------------------------

@router.get("/{league_id}/player_stats/players/{ref}.json", include_in_schema=False)
async def player_stats_file(request: Request, league_id: int, ref: str, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    from ..history import profiles
    _guard(service.require_member, conn, league_id, user["id"])
    try:
        player_id = int(ref)
    except ValueError:
        raise HTTPException(404, "no such player")
    await profiles.ensure_bio(conn, getattr(request.app.state, "http", None), player_id)
    doc = profiles.player_file(conn, league_id, player_id)
    if doc is None:
        raise HTTPException(404, "no such player")
    return doc


@router.get("/{league_id}/player_stats/games.json", include_in_schema=False)
def player_stats_games(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    from ..history import profiles
    _guard(service.require_member, conn, league_id, user["id"])
    return profiles.games_file(conn)


def league_values(request: Request, conn: sqlite3.Connection, league_id: int) -> tuple[str, dict]:
    """The league's computed player values (app/history/values.py), cached on the app until their inputs change."""
    from ..history import values
    st = request.app.state
    if not hasattr(st, "league_values"):
        st.league_values = values.Cache()
    return st.league_values.get(conn, league_id)


@router.get("/{league_id}/player_stats/season_stats.json", include_in_schema=False)
def player_stats_seasons(request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.require_member, conn, league_id, user["id"])
    return {"seasons": league_values(request, conn, league_id)[1]["season_stats"]}
