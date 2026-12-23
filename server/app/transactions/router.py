"""/api/leagues/{id}: player finder, add/drop, waivers, trades, transaction history and settings."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, StrictInt, StrictStr

from ..auth.deps import current_user
from ..db import get_db, transaction
from ..gamedata.service import AllProvidersFailed
from ..leagues import service as leagues
from ..rosters.service import locked_teams
from . import analysis, moves, trades, waivers
from .moves import HOLDABLE_POSITIONS, league_row, position_limits
from .times import iso, parse_iso

router = APIRouter(prefix="/api/leagues/{league_id}", tags=["transactions"])
PRIVATE_TRADE_STATES = ("proposed", "declined", "cancelled")


class AddDrop(BaseModel):
    add_player_id: StrictInt | None = None
    drop_player_id: StrictInt | None = None


class ClaimBody(BaseModel):
    add_player_id: StrictInt
    drop_player_id: StrictInt | None = None


class OrderBody(BaseModel):
    ids: list[StrictInt]


class TradeItem(BaseModel):
    player_id: StrictInt
    from_team_id: StrictInt
    to_team_id: StrictInt


class TradeBody(BaseModel):
    from_team_id: StrictInt                      # the proposing team
    to_team_id: StrictInt | None = None          # two-team form: give / get with this team
    give: list[StrictInt] = []
    get: list[StrictInt] = []
    items: list[TradeItem] | None = None         # any number of teams: every player and where he goes
    drops: list[StrictInt] = []                  # players the proposing team releases when the trade goes through
    note: StrictStr | None = None
    counter_of: StrictInt | None = None          # the offer to this team that this one counters (it ends)


class AcceptBody(BaseModel):
    drops: list[StrictInt] | None = None         # players the accepting team releases when the trade goes through


class AnalysisBody(BaseModel):
    player_ids: list[StrictInt]


class SettingsBody(BaseModel):
    waiver_hours: StrictInt | None = None
    waiver_process_days: list[StrictInt] | None = None
    waiver_process_hour: StrictInt | None = None
    timezone: StrictStr | None = None
    trade_review_hours: StrictInt | None = None
    trade_veto_votes: StrictInt | None = None
    trade_deadline: StrictStr | None = None
    clear_trade_deadline: bool = False
    position_limits: dict[str, StrictInt | None] | None = None


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except leagues.LeagueError as e:
        raise HTTPException(e.status, str(e))


def _now(request: Request) -> datetime:
    return request.app.state.clock()


def _member(conn: sqlite3.Connection, league_id: int, user) -> sqlite3.Row:
    _guard(leagues.require_member, conn, league_id, user["id"])
    return league_row(conn, league_id)


async def _locks(request: Request, lg: sqlite3.Row) -> dict[str, bool]:
    """Which NFL teams' games have started this week. Fails closed: with no schedule we can't prove anyone is unlocked."""
    _guard(moves.require_in_season, lg)  # before touching the network: outside the season there is nothing to lock
    try:
        return locked_teams((await request.app.state.gamedata.scoreboard(lg["season"], lg["current_week"])).data)
    except AllProvidersFailed:
        raise HTTPException(503, "game schedule unavailable; can't verify player locks right now")


# -- players and roster moves ------------------------------------------------------------------------------------------------


@router.get("/players")
def find_players(
    league_id: int, q: str | None = None, position: str | None = None, team: str | None = None,
    state: str = Query("available", pattern="^(available|free|waivers|rostered|all)$"),
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), ids: str | None = None,
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    """`position` may also be FLEX (RB, WR or TE). `ids`: a comma list (at most 500) to search only those players, in that order."""
    _member(conn, league_id, user)
    if position and position.upper() not in HOLDABLE_POSITIONS | {"FLEX"}:
        raise HTTPException(422, f"position must be one of {', '.join(sorted(HOLDABLE_POSITIONS | {'FLEX'}))}")
    id_list = None
    if ids is not None:
        try:
            id_list = [int(x) for x in ids.split(",") if x.strip()]
        except ValueError:
            raise HTTPException(422, "ids must be a comma-separated list of player ids")
        if len(id_list) > 500:
            raise HTTPException(422, "at most 500 ids")
    return moves.search_players(conn, league_id, q=q, position=position, team=team, state=state, limit=limit, offset=offset, ids=id_list)


@router.post("/teams/{team_id}/add-drop")
async def add_drop(
    request: Request, league_id: int, team_id: int, body: AddDrop, user=Depends(current_user),
    conn: sqlite3.Connection = Depends(get_db),
):
    lg = _member(conn, league_id, user)
    locks = await _locks(request, lg)
    return _guard(moves.add_drop, conn, league_id, user["id"], team_id, body.add_player_id, body.drop_player_id, _now(request), locks)


# -- waivers ----------------------------------------------------------------------------------------------------------------------


@router.get("/waivers")
def get_waivers(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Players on waivers (with when they clear and how many claims they have) and the current waiver order."""
    _member(conn, league_id, user)
    return {"order": waivers.waiver_order(conn, league_id), "players": waivers.waiver_list(conn, league_id)}


@router.put("/waiver-order")
def put_waiver_order(league_id: int, body: OrderBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: set the waiver order (team ids, first claim first)."""
    return {"order": _guard(waivers.set_waiver_order, conn, league_id, user["id"], body.ids)}


@router.get("/teams/{team_id}/waiver-claims")
def get_claims(
    league_id: int, team_id: int, status: str | None = Query("pending", pattern="^(pending|won|failed|cancelled)$"),
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    _member(conn, league_id, user)
    _guard(waivers._own_team, conn, league_id, user["id"], team_id)    # a team's claims are private (its manager and the commissioner)
    return waivers.list_claims(conn, league_id, team_id, status)


@router.post("/teams/{team_id}/waiver-claims", status_code=201)
def post_claim(request: Request, league_id: int, team_id: int, body: ClaimBody, user=Depends(current_user),
               conn: sqlite3.Connection = Depends(get_db)):
    return _guard(waivers.submit_claim, conn, league_id, user["id"], team_id, body.add_player_id, body.drop_player_id, _now(request))


@router.put("/teams/{team_id}/waiver-claims/order")
def put_claim_order(league_id: int, team_id: int, body: OrderBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return _guard(waivers.reorder_claims, conn, league_id, user["id"], team_id, body.ids)


@router.delete("/waiver-claims/{claim_id}", status_code=204)
def delete_claim(league_id: int, claim_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(waivers.cancel_claim, conn, league_id, user["id"], claim_id)


# -- trades -------------------------------------------------------------------------------------------------------------------------


@router.post("/trades", status_code=201)
async def propose_trade(request: Request, league_id: int, body: TradeBody, user=Depends(current_user),
                        conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    if body.items is not None:
        return _guard(trades.propose_items, conn, league_id, user["id"], body.from_team_id,
                      [i.model_dump() for i in body.items], body.note, _now(request), None, body.drops, body.counter_of)
    if body.to_team_id is None:
        raise HTTPException(422, "to_team_id (or items) is required")
    return _guard(trades.propose, conn, league_id, user["id"], body.from_team_id, body.to_team_id, body.give, body.get, body.note,
                  _now(request), None, body.drops, body.counter_of)


@router.post("/trade-analysis")
async def trade_analysis(request: Request, league_id: int, body: AnalysisBody, user=Depends(current_user),
                         conn: sqlite3.Connection = Depends(get_db)):
    """Rest-of-season estimates for the players in a (possible) trade: rate, week-by-week matchups and totals."""
    _member(conn, league_id, user)
    ids = list(dict.fromkeys(body.player_ids))
    if not ids or len(ids) > 40:
        raise HTTPException(422, "send 1 to 40 player ids")
    return await analysis.analyze(conn, request.app.state.gamedata, request.app.state.settings.legacy_db_path, league_id, ids)


@router.get("/trades")
def get_trades(
    league_id: int, status: str | None = Query(None, pattern="^(proposed|declined|cancelled|accepted|vetoed|executed|failed)$"),
    team_id: int | None = None, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    role = _member(conn, league_id, user) and leagues.role_in(conn, league_id, user["id"])
    rows = trades.list_trades(conn, league_id, status, team_id)
    if role == "commissioner":
        return rows
    # offers still being negotiated (and ones that died there) are private to the teams in them, as on ESPN;
    # trades everyone agreed to are public so the league can review and vote on them
    mine = {r["id"] for r in conn.execute("SELECT id FROM teams WHERE league_id = ? AND user_id = ?", (league_id, user["id"]))}
    return [t for t in rows if t["status"] not in PRIVATE_TRADE_STATES or mine & {p["team_id"] for p in t["parties"]}]


@router.post("/trades/{trade_id}/accept")
async def accept_trade(request: Request, league_id: int, trade_id: int, team_id: int | None = None, body: AcceptBody | None = None,
                       user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """A team in the trade accepts (`team_id` picks which, for the commissioner answering for a team), optionally naming
    players it drops to make room."""
    lg = _member(conn, league_id, user)
    locks = await _locks(request, lg) if lg["trade_review_hours"] == 0 else None
    return _guard(trades.respond, conn, league_id, user["id"], trade_id, True, _now(request), locks, team_id, body.drops if body else None)


@router.post("/trades/{trade_id}/decline")
def decline_trade(request: Request, league_id: int, trade_id: int, team_id: int | None = None, user=Depends(current_user),
                  conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return _guard(trades.respond, conn, league_id, user["id"], trade_id, False, _now(request), None, team_id)


@router.post("/trades/{trade_id}/cancel")
def cancel_trade(request: Request, league_id: int, trade_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return _guard(trades.cancel, conn, league_id, user["id"], trade_id, _now(request))


@router.post("/trades/{trade_id}/veto")
def veto_trade(request: Request, league_id: int, trade_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """A league member votes to veto a trade in its review period."""
    _member(conn, league_id, user)
    return _guard(trades.vote_veto, conn, league_id, user["id"], trade_id, _now(request))


@router.post("/trades/{trade_id}/approve")
async def approve_trade(request: Request, league_id: int, trade_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: execute an accepted trade now, skipping the rest of the review period."""
    lg = _member(conn, league_id, user)
    return _guard(trades.commissioner_decide, conn, league_id, user["id"], trade_id, True, _now(request), await _locks(request, lg))


@router.post("/trades/{trade_id}/commissioner-veto")
def commissioner_veto(request: Request, league_id: int, trade_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return _guard(trades.commissioner_decide, conn, league_id, user["id"], trade_id, False, _now(request))


# -- history and settings ------------------------------------------------------------------------------------------------------------


@router.get("/transactions")
def get_transactions(
    league_id: int, team_id: int | None = None, kind: str | None = None, limit: int = Query(50, ge=1, le=500),
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    _member(conn, league_id, user)
    q, args = ("SELECT t.id, t.at, t.kind, t.team_id, tm.name AS team_name, t.detail FROM transactions t "
               "LEFT JOIN teams tm ON tm.id = t.team_id WHERE t.league_id = ?"), [league_id]
    if team_id:
        q += " AND t.team_id = ?"
        args.append(team_id)
    kinds = [k.strip() for k in (kind or "").split(",") if k.strip()]       # "add_drop,waiver": several kinds at once
    if kinds:
        q += f" AND t.kind IN ({','.join('?' * len(kinds))})"
        args.extend(kinds)
    rows = conn.execute(q + " ORDER BY t.id DESC LIMIT ?", (*args, limit))
    return [{**{k: r[k] for k in ("id", "at", "kind", "team_id", "team_name")}, "detail": json.loads(r["detail"])} for r in rows]


def _settings(conn: sqlite3.Connection, league_id: int) -> dict:
    lg = league_row(conn, league_id)
    return {"waiver_hours": lg["waiver_hours"], "waiver_process_days": json.loads(lg["waiver_process_days"]),
            "waiver_process_hour": lg["waiver_process_hour"], "timezone": lg["timezone"],
            "trade_review_hours": lg["trade_review_hours"], "trade_veto_votes": lg["trade_veto_votes"],
            "trade_deadline": lg["trade_deadline"], "position_limits": position_limits(conn, league_id)}


@router.get("/transaction-settings")
def get_settings(league_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _member(conn, league_id, user)
    return _settings(conn, league_id)


@router.put("/transaction-settings")
def put_settings(league_id: int, body: SettingsBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: waiver timing, trade review/veto/deadline and roster position limits. Waiver times already
    scheduled for dropped players are not moved; the new timing applies from the next drop."""
    _guard(leagues.require_commissioner, conn, league_id, user["id"])
    changes: dict = {}
    if body.waiver_hours is not None:
        if not 0 <= body.waiver_hours <= 168:
            raise HTTPException(422, "waiver_hours must be 0 to 168")
        changes["waiver_hours"] = body.waiver_hours
    if body.waiver_process_days is not None:
        days = sorted(set(body.waiver_process_days))
        if not days or any(d < 0 or d > 6 for d in days):
            raise HTTPException(422, "waiver_process_days must be weekday numbers 0 (Monday) to 6 (Sunday), at least one")
        changes["waiver_process_days"] = json.dumps(days)
    if body.waiver_process_hour is not None:
        if not 0 <= body.waiver_process_hour <= 23:
            raise HTTPException(422, "waiver_process_hour must be 0 to 23")
        changes["waiver_process_hour"] = body.waiver_process_hour
    if body.timezone is not None:
        try:
            ZoneInfo(body.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise HTTPException(422, f"unknown time zone {body.timezone!r}")
        changes["timezone"] = body.timezone
    if body.trade_review_hours is not None:
        if not 0 <= body.trade_review_hours <= 168:
            raise HTTPException(422, "trade_review_hours must be 0 to 168")
        changes["trade_review_hours"] = body.trade_review_hours
    if body.trade_veto_votes is not None:
        if not 1 <= body.trade_veto_votes <= 15:
            raise HTTPException(422, "trade_veto_votes must be 1 to 15")
        changes["trade_veto_votes"] = body.trade_veto_votes
    if body.clear_trade_deadline:
        changes["trade_deadline"] = None
    elif body.trade_deadline is not None:
        try:
            changes["trade_deadline"] = iso(parse_iso(body.trade_deadline))
        except ValueError:
            raise HTTPException(422, "trade_deadline must be an ISO date-time, e.g. 2026-11-25T17:00:00-05:00")
    limits = body.position_limits
    if limits is not None and any(p not in HOLDABLE_POSITIONS or (n is not None and n < 0) for p, n in limits.items()):
        raise HTTPException(422, f"position limits: positions must be from {', '.join(sorted(HOLDABLE_POSITIONS))} and counts >= 0")
    if not changes and limits is None:
        raise HTTPException(422, "nothing to change")
    with transaction(conn):
        if changes:
            conn.execute("UPDATE leagues SET " + ", ".join(f"{k} = ?" for k in changes) + " WHERE id = ?", (*changes.values(), league_id))
        for pos, n in (limits or {}).items():
            if n is None:
                conn.execute("DELETE FROM position_limits WHERE league_id = ? AND position = ?", (league_id, pos))
            else:
                conn.execute("INSERT OR REPLACE INTO position_limits VALUES (?, ?, ?)", (league_id, pos, n))
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'transactions.settings', ?)",
                     (league_id, user["id"], json.dumps({**changes, "position_limits": limits})))
    return _settings(conn, league_id)
