"""The files the Shakuro Style pages load: /data/league.db (league history, kept current from Gridiron's data,
live during games) and /data/team_names.json ({owner: {season: team name}})."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse

from ..db import connect
from .history import team_names

router = APIRouter(tags=["history"])
NO_CACHE = {"Cache-Control": "no-cache"}


@router.get("/data/league.db", include_in_schema=False)
def league_db(request: Request):
    conn = connect(request.app.state.db_path)
    try:
        path = request.app.state.exporter.current(conn)
    finally:
        conn.close()
    return FileResponse(path, media_type="application/vnd.sqlite3", headers=NO_CACHE)


@router.get("/data/team_names.json", include_in_schema=False)
def names(request: Request):
    conn = connect(request.app.state.db_path)
    try:
        exporter = request.app.state.exporter
        history_names = exporter.history.with_name("team_names.json") if exporter.history else None
        return JSONResponse(team_names(conn, history_names), headers=NO_CACHE)
    finally:
        conn.close()
