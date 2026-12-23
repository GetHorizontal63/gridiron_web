"""Start a new season: copy a league's teams, managers, divisions, rules and settings into an empty league that is
ready for a draft. Rosters, the schedule, brackets and history stay with the old season."""

from __future__ import annotations

import json
import sqlite3

from ..db import transaction
from ..scoring import service as scoring_rules
from .service import LeagueError, require_commissioner

_SETTINGS = ("name", "scoring_type", "regular_season_weeks", "playoff_auto_per_division", "playoff_playin_per_division",
             "tiebreak", "waiver_hours", "waiver_process_days", "waiver_process_hour", "timezone", "trade_review_hours",
             "trade_veto_votes", "public_history")


def rollover_league(conn: sqlite3.Connection, league_id: int, user_id: int, season: int) -> dict:
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        old = conn.execute("SELECT * FROM leagues WHERE id = ?", (league_id,)).fetchone()
        if not isinstance(season, int) or isinstance(season, bool) or season <= old["season"]:
            raise LeagueError(f"the new season must be after {old['season']}", 422)
        if conn.execute("SELECT 1 FROM leagues WHERE name = ? AND season = ?", (old["name"], season)).fetchone():
            raise LeagueError(f"{old['name']} {season} already exists", 409)
        cols = ", ".join(_SETTINGS)
        new_id = conn.execute(
            f"INSERT INTO leagues ({cols}, season, status, current_week, locked_week, finalized_week, schedule_source) "
            f"VALUES ({', '.join('?' * len(_SETTINGS))}, ?, 'predraft', 1, 0, 0, 'none')",
            (*[old[c] for c in _SETTINGS], season)).lastrowid

        # the league's history (imported and its Gridiron seasons) carries on under the first season's key
        conn.execute("UPDATE leagues SET history_key = ? WHERE id = ?", (old["history_key"] or league_id, new_id))
        divisions = {}
        for d in conn.execute("SELECT id, name FROM divisions WHERE league_id = ?", (league_id,)).fetchall():
            divisions[d["id"]] = conn.execute("INSERT INTO divisions (league_id, name) VALUES (?, ?)", (new_id, d["name"])).lastrowid
        teams = {}
        for t in conn.execute("SELECT * FROM teams WHERE league_id = ? ORDER BY id", (league_id,)).fetchall():
            teams[t["id"]] = conn.execute(
                """INSERT INTO teams (league_id, division_id, user_id, legacy_owner_id, history_owner_id, owner_name, name, abbrev, logo,
                                    waiver_priority)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (new_id, divisions.get(t["division_id"]), t["user_id"], t["legacy_owner_id"], t["history_owner_id"], t["owner_name"], t["name"],
                 t["abbrev"], t["logo"], t["waiver_priority"])).lastrowid
        conn.execute("INSERT INTO league_members (league_id, user_id, role) SELECT ?, user_id, role FROM league_members WHERE league_id = ?",
                     (new_id, league_id))
        conn.execute("INSERT INTO roster_slots (league_id, slot, count, position) SELECT ?, slot, count, position FROM roster_slots WHERE league_id = ?",
                     (new_id, league_id))
        conn.execute("INSERT INTO position_limits (league_id, position, max_count) SELECT ?, position, max_count FROM position_limits WHERE league_id = ?",
                     (new_id, league_id))
        # the rules as they stand at the end of the old season, applying from week 1 of the new one
        conn.executemany("INSERT INTO scoring_rules (league_id, stat_category, effective_week, points) VALUES (?, ?, 1, ?)",
                         [(new_id, k, v) for k, v in scoring_rules.rules_at(conn, league_id, 22).items()])
        conn.execute("UPDATE leagues SET status = 'complete' WHERE id = ? AND status <> 'complete'", (league_id,))
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'league.rollover', ?)",
                     (new_id, user_id, json.dumps({"from_league": league_id, "season": season})))
    return {"league_id": new_id, "season": season, "teams": len(teams)}
