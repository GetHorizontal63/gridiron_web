"""/api/leagues/{id}: chat, message board, power rankings, achievements, player news and the draft recap."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, StrictBool, StrictStr

from ..auth.deps import current_user
from ..db import get_db
from ..leagues import service as leagues
from . import news, service

router = APIRouter(prefix="/api/leagues/{league_id}", tags=["social"])


class TextBody(BaseModel):
    body: StrictStr


class PostBody(BaseModel):
    title: StrictStr
    body: StrictStr


class PinBody(BaseModel):
    pinned: StrictBool


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except leagues.LeagueError as e:
        raise HTTPException(e.status, str(e))


def _member(conn: sqlite3.Connection, league_id: int, user) -> str:
    return _guard(leagues.require_member, conn, league_id, user["id"])


# -- chat ---------------------------------------------------------------------------------------------------------------------------


@router.get("/chat")
def get_chat(league_id: int, after: int = Query(0, ge=0), before: int | None = Query(None, ge=1), limit: int = Query(50, ge=1, le=200),
             user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """League chat. Poll with `after` = the newest id you have; scroll back with `before`."""
    _member(conn, league_id, user)
    return service.chat_messages(conn, league_id, user["id"], after, before, limit)


@router.post("/chat", status_code=201)
def post_chat(league_id: int, body: TextBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return _guard(service.post_chat, conn, league_id, user["id"], body.body)


@router.delete("/chat/{message_id}", status_code=204)
def delete_chat(league_id: int, message_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    _guard(service.delete_chat, conn, league_id, user["id"], message_id)


# -- message board ------------------------------------------------------------------------------------------------------------------


@router.get("/board")
def get_board(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return service.board(conn, league_id, user["id"])


@router.post("/board", status_code=201)
def new_post(league_id: int, body: PostBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return _guard(service.create_post, conn, league_id, user["id"], body.title, body.body)


@router.get("/board/{post_id}")
def get_post(league_id: int, post_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return _guard(service.board_post, conn, league_id, user["id"], post_id)


@router.post("/board/{post_id}/replies", status_code=201)
def new_reply(league_id: int, post_id: int, body: TextBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return _guard(service.reply, conn, league_id, user["id"], post_id, body.body)


@router.put("/board/{post_id}/pin")
def pin(league_id: int, post_id: int, body: PinBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: pin a post to the top of the board (or unpin it)."""
    _member(conn, league_id, user)
    return _guard(service.pin_post, conn, league_id, user["id"], post_id, body.pinned)


@router.delete("/board/replies/{reply_id}", status_code=204)
def delete_reply(league_id: int, reply_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    _guard(service.delete_reply, conn, league_id, user["id"], reply_id)


@router.delete("/board/{post_id}", status_code=204)
def delete_post(league_id: int, post_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    _guard(service.delete_post, conn, league_id, user["id"], post_id)


# -- league summaries ---------------------------------------------------------------------------------------------------------------


@router.get("/power-rankings")
def get_power_rankings(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return service.power_rankings(conn, league_id)


@router.get("/achievements")
def get_achievements(league_id: int, team_id: int | None = None, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return service.achievements(conn, league_id, team_id)


@router.get("/draft-recap")
def get_draft_recap(request: Request, league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return service.draft_recap(conn, league_id, request.app.state.settings.legacy_db_path)


@router.get("/news")
async def get_news(request: Request, league_id: int, team_id: int | None = None, limit: int = Query(40, ge=1, le=100),
                   user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """ESPN news about the league's rostered players (or one team's, with `team_id`)."""
    _member(conn, league_id, user)
    q = ("SELECT p.id, p.name, p.position, p.nfl_team, r.team_id, t.name AS team_name FROM roster_entries r "
         "JOIN players p ON p.id = r.player_id JOIN teams t ON t.id = r.team_id WHERE r.league_id = ?")
    args: list = [league_id]
    if team_id is not None:
        q += " AND r.team_id = ?"
        args.append(team_id)
    players = {r["id"]: {"name": r["name"], "position": r["position"], "nfl_team": r["nfl_team"], "team_id": r["team_id"],
                         "team_name": r["team_name"]} for r in conn.execute(q, args)}
    items = await news.feed(getattr(request.app.state, "http", None))
    return {"items": news.for_players(items, players)[:limit]}
