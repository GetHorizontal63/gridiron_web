"""A team's score for a week: its lineup, the game data, and the league's rules for that week."""

from __future__ import annotations

import sqlite3

from ..gamedata.service import WeekStats
from ..leagues.service import LeagueError
from ..scoring import engine
from ..scoring import service as scoring_rules
from .service import NON_STARTING, SLOT_ORDER

_DST_BASE, _HC_BASE = 16000, 14000  # ESPN ids: D/ST = -(16000 + team id), head coach = -(14000 + team id)


def lineup_for_week(conn: sqlite3.Connection, league_id: int, team_id: int, week: int) -> list[dict]:
    """The lineup that scores `week`: frozen history for finished weeks, the live roster for the current one."""
    lg = conn.execute("SELECT current_week, finalized_week FROM leagues WHERE id = ?", (league_id,)).fetchone()
    if lg is None:
        raise LeagueError("league not found", 404)
    if week <= lg["finalized_week"]:
        table, slot_col, where = "lineup_history h", "h.slot", "h.league_id = ? AND h.team_id = ? AND h.week = ?"
        join_on, args = "p.id = h.player_id", (league_id, team_id, week)
    elif week == lg["current_week"]:
        table, slot_col, where = "roster_entries h", "h.slot", "h.league_id = ? AND h.team_id = ?"
        join_on, args = "p.id = h.player_id", (league_id, team_id)
    else:
        raise LeagueError(f"week {week} has no lineup yet", 422)
    rows = conn.execute(
        f"SELECT p.id AS player_id, p.name, p.position, p.nfl_team, {slot_col} AS slot "
        f"FROM {table} JOIN players p ON {join_on} WHERE {where}", args)
    order = {s: i for i, s in enumerate(SLOT_ORDER)}
    return sorted((dict(r) for r in rows), key=lambda r: (order.get(r["slot"], 99), r["name"]))


def score_entry(player_id: int, position: str | None, stats: WeekStats, rules: dict[str, float]) -> tuple[float, list]:
    if position == "D/ST":
        team = stats.teams.get(str(-player_id - _DST_BASE))
        return engine.dst_points(team, rules) if team else (0.0, [])
    if position == "HC":
        team = stats.teams.get(str(-player_id - _HC_BASE))
        return engine.coach_points(team, rules) if team else (0.0, [])
    line = stats.players.get(str(player_id))
    return engine.player_points(line, rules) if line else (0.0, [])  # no line = did not play


def team_week_score(
    conn: sqlite3.Connection, league_id: int, team_id: int, week: int, stats: WeekStats, *, breakdown: bool = False
) -> dict:
    rules = scoring_rules.rules_at(conn, league_id, week)
    starters, bench = [], []
    for e in lineup_for_week(conn, league_id, team_id, week):
        points, lines = score_entry(e["player_id"], e["position"], stats, rules)
        item = {**e, "points": points}
        if breakdown:
            item["breakdown"] = lines
        (bench if e["slot"] in NON_STARTING else starters).append(item)
    return {"week": week, "total": round(sum(s["points"] for s in starters), 2), "starters": starters,
            "bench": bench, "final": stats.complete}
