"""HTTP API for NFL game data: /api/nfl/*"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from .service import AllProvidersFailed, GameDataService, Result

router = APIRouter(prefix="/api/nfl", tags=["nfl game data"])


def get_service(request: Request) -> GameDataService:
    return request.app.state.gamedata


def envelope(r: Result, data: Any = None) -> dict:
    return {
        "data": r.data if data is None else data,
        "meta": {"source": r.source, "stale": r.stale, "fetched_at": r.fetched_at},
    }


async def _call(coro) -> Result:
    try:
        return await coro
    except AllProvidersFailed as e:
        raise HTTPException(503, f"game data unavailable: {e}")


@router.get("/state")
async def state(svc: GameDataService = Depends(get_service)):
    return envelope(await _call(svc.season_state()))


@router.get("/teams")
async def teams(svc: GameDataService = Depends(get_service)):
    return envelope(await _call(svc.teams()))


@router.get("/scoreboard")
async def scoreboard(
    season: int | None = None,
    week: int | None = Query(None, ge=1, le=23),
    season_type: int = Query(2, ge=1, le=3),
    svc: GameDataService = Depends(get_service),
):
    if (season is None) != (week is None):
        raise HTTPException(422, "season and week must be given together")
    return envelope(await _call(svc.scoreboard(season, week, season_type)))


@router.get("/games/{game_id}")
async def box_score(game_id: str, svc: GameDataService = Depends(get_service)):
    return envelope(await _call(svc.box_score(game_id)))


@router.get("/injuries")
async def injuries(team: str | None = None, status: str | None = None, svc: GameDataService = Depends(get_service)):
    r = await _call(svc.injuries())
    rows = [
        i for i in r.data
        if (not team or (i.team_abbr or "").upper() == team.upper())
        and (not status or i.status.lower() == status.lower())
    ]
    return envelope(r, rows)


@router.get("/players")
async def players(
    q: str | None = None,
    position: str | None = None,
    team: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    svc: GameDataService = Depends(get_service),
):
    r = await _call(svc.players())
    rows = [
        p for p in r.data
        if (not q or q.lower() in p.name.lower())
        and (not position or (p.position or "").upper() == position.upper())
        and (not team or (p.team_abbr or "").upper() == team.upper())
    ]
    return envelope(r, rows[:limit])


@router.get("/stats/{season}/{week}")
async def player_stats(
    season: int, week: int, season_type: int = Query(2, ge=1, le=3), svc: GameDataService = Depends(get_service)
):
    return envelope(await _call(svc.player_stats(season, week, season_type)))
