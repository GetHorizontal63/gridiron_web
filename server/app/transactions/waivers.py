"""Waiver claims and the waiver run (traditional / rolling waivers).

A dropped player sits on waivers until the first run after the waiver period. Managers queue claims (each optionally
paired with a player to drop). At a run, due claims are processed one at a time in waiver-priority order; the team that
wins a claim goes to the back of the line, and the player is then off waivers whether or not anyone won him.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from ..db import transaction
from ..leagues.service import LeagueError, require_commissioner, require_member
from ..notifications.service import notify_teams
from ..rosters.service import team_row
from .moves import (
    HOLDABLE_POSITIONS, apply_add_drop, availability, league_row, log_transaction, move_to_back_of_waiver_order, require_in_season,
)
from .times import iso


def _own_team(conn: sqlite3.Connection, league_id: int, user_id: int, team_id: int) -> sqlite3.Row:
    role = require_member(conn, league_id, user_id)
    team = team_row(conn, league_id, team_id)
    if role != "commissioner" and team["user_id"] != user_id:
        raise LeagueError("you can only manage your own claims", 403)
    return team


def waiver_order(conn: sqlite3.Connection, league_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT id AS team_id, name, abbrev, owner_name, waiver_priority AS priority FROM teams WHERE league_id = ? "
        "ORDER BY COALESCE(waiver_priority, 9999), id", (league_id,))]


def initial_priority(conn: sqlite3.Connection, league_id: int, worst_first: list[int]) -> None:
    """Set the starting waiver order (1 = first claim), given team ids worst-standing first."""
    for i, tid in enumerate(worst_first, 1):
        conn.execute("UPDATE teams SET waiver_priority = ? WHERE id = ? AND league_id = ?", (i, tid, league_id))


def set_waiver_order(conn: sqlite3.Connection, league_id: int, user_id: int, team_ids: list[int]) -> list[dict]:
    """Commissioner: put the teams in a new waiver order."""
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        ids = [r["id"] for r in conn.execute("SELECT id FROM teams WHERE league_id = ?", (league_id,))]
        if sorted(team_ids) != sorted(ids):
            raise LeagueError("list every team in the league exactly once", 422)
        initial_priority(conn, league_id, team_ids)
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'waivers.order', ?)",
                     (league_id, user_id, json.dumps(team_ids)))
    return waiver_order(conn, league_id)


# -- claims ---------------------------------------------------------------------------------------------------------------


def list_claims(conn: sqlite3.Connection, league_id: int, team_id: int, status: str | None = "pending") -> list[dict]:
    q = ("SELECT c.id, c.team_id, c.add_player_id, a.name AS add_name, c.drop_player_id, d.name AS drop_name, c.position, "
         "c.status, c.reason, c.created_at, c.processed_at FROM waiver_claims c "
         "JOIN players a ON a.id = c.add_player_id LEFT JOIN players d ON d.id = c.drop_player_id "
         "WHERE c.league_id = ? AND c.team_id = ?")
    args: list = [league_id, team_id]
    if status:
        q += " AND c.status = ?"
        args.append(status)
    return [dict(r) for r in conn.execute(q + " ORDER BY c.position, c.id", args)]


def submit_claim(conn: sqlite3.Connection, league_id: int, user_id: int, team_id: int, add_id: int, drop_id: int | None,
                 now: datetime) -> dict:
    _own_team(conn, league_id, user_id, team_id)
    with transaction(conn):
        require_in_season(league_row(conn, league_id))
        st = availability(conn, league_id, add_id)
        player = conn.execute("SELECT name, position FROM players WHERE id = ?", (add_id,)).fetchone()
        if player is None or player["position"] not in HOLDABLE_POSITIONS:
            raise LeagueError("player not found", 404)
        if st["state"] == "rostered":
            raise LeagueError(f"{player['name']} is already on a roster", 409)
        if st["state"] == "free":
            raise LeagueError(f"{player['name']} is not on waivers: add him directly", 409)
        if drop_id is not None and not conn.execute(
                "SELECT 1 FROM roster_entries WHERE league_id = ? AND team_id = ? AND player_id = ?", (league_id, team_id, drop_id)).fetchone():
            raise LeagueError("you can only drop players on your roster", 422)
        if drop_id == add_id:
            raise LeagueError("can't add and drop the same player", 422)
        if conn.execute("SELECT 1 FROM waiver_claims WHERE league_id = ? AND team_id = ? AND add_player_id = ? AND status = 'pending'",
                        (league_id, team_id, add_id)).fetchone():
            raise LeagueError(f"you already have a claim on {player['name']}", 409)
        pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM waiver_claims WHERE league_id = ? AND team_id = ? AND status = 'pending'",
                           (league_id, team_id)).fetchone()[0]
        cid = conn.execute(
            "INSERT INTO waiver_claims (league_id, team_id, add_player_id, drop_player_id, position, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (league_id, team_id, add_id, drop_id, pos, iso(now))).lastrowid
    return {"claim_id": cid, "position": pos, "available_at": st["available_at"]}


def cancel_claim(conn: sqlite3.Connection, league_id: int, user_id: int, claim_id: int) -> None:
    with transaction(conn):
        c = conn.execute("SELECT team_id, status FROM waiver_claims WHERE id = ? AND league_id = ?", (claim_id, league_id)).fetchone()
        if c is None:
            raise LeagueError("claim not found", 404)
        _own_team(conn, league_id, user_id, c["team_id"])
        if c["status"] != "pending":
            raise LeagueError("only pending claims can be cancelled", 409)
        conn.execute("UPDATE waiver_claims SET status = 'cancelled' WHERE id = ?", (claim_id,))


def reorder_claims(conn: sqlite3.Connection, league_id: int, user_id: int, team_id: int, claim_ids: list[int]) -> list[dict]:
    """Put a team's pending claims in the given order (its first claim is tried first)."""
    _own_team(conn, league_id, user_id, team_id)
    with transaction(conn):
        pending = [c["id"] for c in list_claims(conn, league_id, team_id)]
        if sorted(claim_ids) != sorted(pending):
            raise LeagueError("list all of your pending claims exactly once", 422)
        for i, cid in enumerate(claim_ids, 1):
            conn.execute("UPDATE waiver_claims SET position = ? WHERE id = ?", (i, cid))
    return list_claims(conn, league_id, team_id)


def waiver_list(conn: sqlite3.Connection, league_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        """SELECT w.player_id, p.name, p.position, p.nfl_team, w.available_at,
                  (SELECT COUNT(*) FROM waiver_claims c WHERE c.league_id = w.league_id AND c.add_player_id = w.player_id
                     AND c.status = 'pending') AS claims
           FROM waiver_players w JOIN players p ON p.id = w.player_id WHERE w.league_id = ? ORDER BY w.available_at, p.name""",
        (league_id,))]


# -- the run --------------------------------------------------------------------------------------------------------------


def process_waivers(conn: sqlite3.Connection, league_id: int, now: datetime, locks: dict[str, bool]) -> dict:
    """Process every claim on a player whose waiver period has ended. Idempotent: run it as often as you like."""
    lg = league_row(conn, league_id)
    stamp = iso(now)
    won = failed = 0
    with transaction(conn):
        due = {r["player_id"] for r in conn.execute(
            "SELECT player_id FROM waiver_players WHERE league_id = ? AND available_at <= ?", (league_id, stamp))}
        cleared = len(due)  # every player whose waiver period ended leaves waivers in this run, claimed or not
        while due:
            claim = conn.execute(
                """SELECT c.* FROM waiver_claims c JOIN teams t ON t.id = c.team_id
                   WHERE c.league_id = ? AND c.status = 'pending' AND c.add_player_id IN (%s)
                   ORDER BY COALESCE(t.waiver_priority, 9999), t.id, c.position, c.id LIMIT 1""" % ",".join("?" * len(due)),
                (league_id, *due)).fetchone()
            if claim is None:
                break
            try:
                # savepoint: a failed claim must not leave half a move behind
                conn.execute("SAVEPOINT claim")
                apply_add_drop(conn, lg, claim["team_id"], claim["add_player_id"], claim["drop_player_id"], now,
                               via="waiver", user_id=None, locks=locks, check_availability=False)
                conn.execute("RELEASE claim")
            except LeagueError as e:
                conn.execute("ROLLBACK TO claim")
                conn.execute("RELEASE claim")
                conn.execute("UPDATE waiver_claims SET status = 'failed', reason = ?, processed_at = ? WHERE id = ?",
                             (str(e), stamp, claim["id"]))
                failed += 1
                continue
            conn.execute("UPDATE waiver_claims SET status = 'won', processed_at = ? WHERE id = ?", (stamp, claim["id"]))
            failed += conn.execute(
                "UPDATE waiver_claims SET status = 'failed', reason = 'another team had a higher waiver priority', processed_at = ? "
                "WHERE league_id = ? AND add_player_id = ? AND status = 'pending'", (stamp, league_id, claim["add_player_id"])).rowcount
            move_to_back_of_waiver_order(conn, league_id, claim["team_id"])
            due.discard(claim["add_player_id"])
            won += 1
        # whoever is still due and unclaimed (or whose claims all failed) becomes a free agent
        failed += conn.execute("UPDATE waiver_claims SET status = 'failed', reason = 'the player cleared waivers without a valid claim', "
                               "processed_at = ? WHERE league_id = ? AND status = 'pending' AND add_player_id IN "
                               "(SELECT player_id FROM waiver_players WHERE league_id = ? AND available_at <= ?)",
                               (stamp, league_id, league_id, stamp)).rowcount
        conn.execute("DELETE FROM waiver_players WHERE league_id = ? AND available_at <= ?", (league_id, stamp))
        for c in conn.execute(
                '''SELECT c.team_id, c.status, c.reason, p.name FROM waiver_claims c JOIN players p ON p.id = c.add_player_id
                   WHERE c.league_id = ? AND c.processed_at = ? AND c.status IN ('won', 'failed')''', (league_id, stamp)).fetchall():
            if c["status"] == "won":
                notify_teams(conn, league_id, [c["team_id"]], "waiver_won", f"Waiver claim won: {c['name']}",
                             "He's on your roster now.", f"/pages/members/lineup.html?league={league_id}")
            else:
                notify_teams(conn, league_id, [c["team_id"]], "waiver_failed", f"Waiver claim for {c['name']} didn't go through",
                             c["reason"], f"/pages/members/lineup.html?league={league_id}")
        # the whole league hears who got whom
        claims = conn.execute(
            '''SELECT t.name AS team, p.name AS player, d.name AS dropped FROM waiver_claims c JOIN teams t ON t.id = c.team_id
               JOIN players p ON p.id = c.add_player_id LEFT JOIN players d ON d.id = c.drop_player_id
               WHERE c.league_id = ? AND c.processed_at = ? AND c.status = 'won' ORDER BY c.id''', (league_id, stamp)).fetchall()
        if claims:
            lines = [f"{c['team']} added {c['player']}" + (f" (dropped {c['dropped']})" if c["dropped"] else "") for c in claims]
            everyone = [r["id"] for r in conn.execute("SELECT id FROM teams WHERE league_id = ?", (league_id,))]
            notify_teams(conn, league_id, everyone, "waiver_results",
                         f"Waivers: {len(claims)} claim{'s' if len(claims) != 1 else ''} went through", "; ".join(lines),
                         f"/pages/members/transactions.html?league={league_id}")
    return {"won": won, "failed": failed, "cleared": cleared}
