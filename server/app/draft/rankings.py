"""Pre-draft rankings: each manager orders the player pool overall (the position views are that order filtered, so a move
inside RB only reshuffles the RB places of the overall list). Until a manager saves one, their board is the league's
default ranking. The auto-pick uses a saved board after the team's queue."""

from __future__ import annotations

import sqlite3

from ..db import transaction
from ..history import stats as history
from ..leagues.service import LeagueError, require_member
from .service import POOL_SQL

LIMIT = 400          # players on a board


def _my_team(conn: sqlite3.Connection, league_id: int, user_id: int) -> int:
    require_member(conn, league_id, user_id)
    t = conn.execute("SELECT id FROM teams WHERE league_id = ? AND user_id = ?", (league_id, user_id)).fetchone()
    if t is None:
        raise LeagueError("only managers have rankings", 403)
    return t["id"]


def _default_ids(conn: sqlite3.Connection, league_id: int) -> list[int]:
    """The league's ranking: the draft's (last season's value) once there is a draft, else draft popularity."""
    d = conn.execute("SELECT id FROM drafts WHERE league_id = ?", (league_id,)).fetchone()
    if d and conn.execute("SELECT 1 FROM draft_ranks WHERE draft_id = ? LIMIT 1", (d["id"],)).fetchone():
        sql = f"""SELECT p.id FROM players p JOIN draft_ranks k ON k.draft_id = ? AND k.player_id = p.id
                  WHERE {POOL_SQL} ORDER BY k.overall_rank, p.id LIMIT ?"""
        return [r[0] for r in conn.execute(sql, (d["id"], LIMIT))]
    sql = f"""SELECT p.id FROM players p WHERE {POOL_SQL}
              ORDER BY p.adp_rank IS NULL, p.adp_rank, p.position IN ('K', 'P', 'HC', 'D/ST'), p.name, p.id LIMIT ?"""
    return [r[0] for r in conn.execute(sql, (LIMIT,))]


def saved_ids(conn: sqlite3.Connection, team_id: int) -> list[int]:
    return [r[0] for r in conn.execute("SELECT player_id FROM draft_rankings WHERE team_id = ? ORDER BY rank", (team_id,))]


def get_rankings(conn: sqlite3.Connection, league_id: int, user_id: int) -> dict:
    team_id = _my_team(conn, league_id, user_id)
    history.ensure_league(conn, league_id)
    ids = saved_ids(conn, team_id)
    custom = bool(ids)
    ids = ids or _default_ids(conn, league_id)
    default = {pid: i for i, pid in enumerate(_default_ids(conn, league_id), 1)}
    taken = {r[0] for r in conn.execute("SELECT player_id FROM roster_entries WHERE league_id = ?", (league_id,))}
    rows = {r["player_id"]: dict(r) for r in conn.execute(
        f"""SELECT p.id AS player_id, p.name, p.position, p.nfl_team, p.injury_status,
                   c.seasons, c.points AS career_points, c.games AS career_games
            FROM players p LEFT JOIN (SELECT player_id, COUNT(*) AS seasons, SUM(points) AS points, SUM(games) AS games
                                      FROM player_season_points WHERE league_id = ? GROUP BY player_id) c ON c.player_id = p.id
            WHERE p.id IN ({','.join('?' * len(ids)) or 'NULL'})""", (league_id, *ids))}
    out, pos_seen = [], {}
    for rank, pid in enumerate((i for i in ids if i in rows), 1):
        x = rows[pid]
        pos_seen[x["position"]] = pos_seen.get(x["position"], 0) + 1
        n, g = x.pop("seasons") or 0, x.pop("career_games") or 0
        pts = x.pop("career_points")
        x.update(rank=rank, pos_rank=pos_seen[x["position"]], default_rank=default.get(pid), drafted=pid in taken,
                 pts_per_season=round(pts / n, 2) if n else None, avg_per_game=round(pts / g, 2) if g else None,
                 games_per_season=round(g / n, 2) if n else None)
        out.append(x)
    return {"team_id": team_id, "custom": custom, "players": out}


def set_rankings(conn: sqlite3.Connection, league_id: int, user_id: int, player_ids: list[int]) -> dict:
    team_id = _my_team(conn, league_id, user_id)
    if len(set(player_ids)) != len(player_ids) or len(player_ids) > LIMIT:
        raise LeagueError(f"a player appears twice (or the board has more than {LIMIT})", 422)
    if player_ids:
        found = conn.execute(f"SELECT COUNT(*) FROM players p WHERE {POOL_SQL} AND p.id IN ({','.join('?' * len(player_ids))})",
                             player_ids).fetchone()[0]
        if found != len(player_ids):
            raise LeagueError("that list has a player who can't be drafted", 422)
    with transaction(conn):
        conn.execute("DELETE FROM draft_rankings WHERE team_id = ?", (team_id,))
        conn.executemany("INSERT INTO draft_rankings VALUES (?, ?, ?, ?)", [(league_id, team_id, pid, i) for i, pid in enumerate(player_ids, 1)])
    return get_rankings(conn, league_id, user_id)
