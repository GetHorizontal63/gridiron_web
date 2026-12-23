"""/api/leagues/{id}/scoring: read for members, edit for the commissioner."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, StrictFloat, StrictInt

from ..auth.deps import current_user
from ..db import get_db, transaction
from ..leagues import service as leagues
from . import catalog, service

router = APIRouter(prefix="/api/leagues/{league_id}/scoring", tags=["scoring"])


class ScoringUpdate(BaseModel):
    effective_week: StrictInt
    changes: dict[str, StrictInt | StrictFloat]  # bools and strings are rejected
    note: str | None = None


def _guard(fn, *args):
    try:
        return fn(*args)
    except leagues.LeagueError as e:
        raise HTTPException(e.status, str(e))


@router.get("")
def scoring(
    league_id: int, week: int | None = Query(None, ge=1, le=service.MAX_WEEK),
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    """Rules in force for `week` (default: the next editable week), grouped by stat group."""
    _guard(leagues.require_member, conn, league_id, user["id"])
    week = week or _guard(service.locked_week, conn, league_id) + 1
    grouped: dict[str, dict[str, float]] = {}
    for category, points in sorted(service.rules_at(conn, league_id, week).items()):
        group, name = catalog.split(category)
        grouped.setdefault(group, {})[name] = points
    return grouped


@router.get("/settings")
def scoring_settings(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Everything the settings screen needs: editable rules, locked week, scheduled changes."""
    _guard(leagues.require_member, conn, league_id, user["id"])
    return _guard(service.settings, conn, league_id)


@router.get("/history")
def scoring_history(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Who changed what, and when. Visible to every member so rule changes are transparent."""
    _guard(leagues.require_member, conn, league_id, user["id"])
    return service.history(conn, league_id)


@router.put("")
def update_scoring(
    league_id: int, body: ScoringUpdate, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    _guard(leagues.require_commissioner, conn, league_id, user["id"])
    with transaction(conn):
        detail = _guard(service.apply_changes, conn, league_id, user["id"], body.effective_week,
                        body.changes, body.note)
    return detail


@router.delete("/scheduled/{effective_week}", status_code=204)
def cancel_scheduled(
    league_id: int, effective_week: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    _guard(leagues.require_commissioner, conn, league_id, user["id"])
    with transaction(conn):
        _guard(service.cancel_scheduled, conn, league_id, user["id"], effective_week)
