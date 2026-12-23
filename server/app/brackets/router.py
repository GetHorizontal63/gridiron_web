"""/api/leagues/{id}/brackets: view, build from a template or by hand, edit games, override winners."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, StrictInt

from ..auth.deps import current_user
from ..db import get_db
from ..gamedata.service import AllProvidersFailed, GameDataService
from ..leagues import service as leagues
from ..rosters.scoring import team_week_score
from . import service

router = APIRouter(prefix="/api/leagues/{league_id}/brackets", tags=["brackets"])


class CreateBody(BaseModel):
    key: str
    name: str
    template: dict[str, Any] | None = None   # {"type": "single_elim" | "double_elim" | "play_in", ...}
    games: list[dict[str, Any]] | None = None  # or a hand-written bracket
    kind: str = "custom"


class GameChange(BaseModel):
    weeks: list[StrictInt] | None = None
    a: dict[str, Any] | None = None
    b: dict[str, Any] | None = None
    round_name: str | None = None


class WinnerBody(BaseModel):
    team_id: StrictInt | None


class PresetBody(BaseModel):
    weeks: dict[str, Any] | None = None


class FormatBody(BaseModel):
    format: dict[str, Any]


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except leagues.LeagueError as e:
        raise HTTPException(e.status, str(e))


@router.get("")
async def get_brackets(
    request: Request, league_id: int, projected: bool = False, live: bool = False,
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    """All brackets. `projected=true` seeds from today's standings (a preview before the regular season ends);
    `live=true` folds in the current week's in-progress scores. Neither changes anything stored."""
    _guard(leagues.require_member, conn, league_id, user["id"])
    lg = conn.execute("SELECT * FROM leagues WHERE id = ?", (league_id,)).fetchone()
    live_scores, live_error = None, None
    if live and lg["current_week"] > lg["finalized_week"]:
        svc: GameDataService = request.app.state.gamedata
        try:
            stats = await svc.week_stats(lg["season"], lg["current_week"])
            live_scores = {(t["id"], lg["current_week"]): team_week_score(conn, league_id, t["id"], lg["current_week"], stats)["total"]
                           for t in conn.execute("SELECT id FROM teams WHERE league_id = ?", (league_id,)).fetchall()}
        except AllProvidersFailed:
            live_error = "live scores unavailable right now"
    body = _guard(service.view, conn, league_id, projected=projected, live=live_scores)
    return {**body, "live": live_scores is not None, "live_error": live_error}


@router.post("", status_code=201)
def create_bracket(league_id: int, body: CreateBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: create a bracket from a template (single/double elimination, play-in) or from hand-written games."""
    if bool(body.template) == bool(body.games):
        raise HTTPException(422, "give either a template or a list of games")
    if body.template:
        games = _guard(service.build_template, {**body.template, "key": body.key})
        kind = body.template.get("type", "custom")
    else:
        games, kind = body.games, body.kind
        for g in games:
            g.setdefault("only_if", None)
            missing = {"key", "round", "round_name", "slot", "weeks", "a", "b"} - set(g)
            if missing:
                raise HTTPException(422, f"game {g.get('key')!r} is missing {sorted(missing)}")
    return _guard(service.create_bracket, conn, league_id, user["id"], body.key, body.name, kind, games)


@router.get("/format")
def get_format(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """The league's playoff format, every format there is, and whether the current one fits the season."""
    _guard(leagues.require_member, conn, league_id, user["id"])
    return _guard(service.formats_info, conn, league_id)


@router.put("/format")
def put_format(league_id: int, body: FormatBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: choose the playoff format; its brackets replace the stored ones until the playoffs start."""
    return _guard(service.save_format, conn, league_id, user["id"], body.format)


@router.post("/format/preview")
def preview_format(league_id: int, body: FormatBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """The brackets a format would make, seeded from today's standings. Nothing is saved."""
    _guard(leagues.require_member, conn, league_id, user["id"])
    try:
        layout = service.layout_for(conn, league_id, body.format)
    except service.formats.FormatError as e:
        raise HTTPException(422, str(e))
    return _guard(service.view, conn, league_id, layout=layout)


@router.post("/preset/2026", status_code=201)
def preset_2026(league_id: int, body: PresetBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: build the 2026 layout (play-in, championship, Gulag) as an editable draft."""
    return _guard(service.apply_preset_2026, conn, league_id, user["id"], body.weeks)


@router.patch("/games/{game_key}")
def patch_game(
    league_id: int, game_key: str, body: GameChange, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    """Commissioner: change one game's weeks (e.g. make a final two weeks long) or where an entrant comes from."""
    return _guard(service.update_game, conn, league_id, user["id"], game_key, body.model_dump(exclude_unset=True))


@router.put("/games/{game_key}/winner")
def put_winner(
    league_id: int, game_key: str, body: WinnerBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    """Commissioner: decide a game by hand, or send `{"team_id": null}` to go back to the scores."""
    return _guard(service.set_winner, conn, league_id, user["id"], game_key, body.team_id)


@router.delete("/{bracket_key}", status_code=204)
def delete_bracket(league_id: int, bracket_key: str, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.delete_bracket, conn, league_id, user["id"], bracket_key)
