"""Commissioner franchise tools: hand a team to a new manager, and add or remove teams before the draft.

A franchise (name, logo, roster, record, schedule) belongs to the league. A manager's history belongs to the manager:
handing a team over unlinks the departing manager and clears the team's history owner, so the next manager starts a
fresh history while past seasons stay credited to the manager who played them."""

from __future__ import annotations

import json
import sqlite3

from ..draft.service import _rebuild_picks
from ..matchups.schedule import ScheduleError, fill_schedule
from .service import LeagueError, create_invite, require_commissioner

DEFAULT_LOGO = "assets/icons/ffl-logos/default.png"
MIN_TEAMS, MAX_TEAMS = 2, 32


def _audit(conn: sqlite3.Connection, league_id: int, user_id: int, action: str, detail: dict) -> None:
    conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, ?, ?)",
                 (league_id, user_id, action, json.dumps(detail)))


def _team(conn: sqlite3.Connection, league_id: int, team_id: int) -> sqlite3.Row:
    t = conn.execute("SELECT * FROM teams WHERE id = ? AND league_id = ?", (team_id, league_id)).fetchone()
    if t is None:
        raise LeagueError("team not found in this league", 404)
    return t


# -- hand over ----------------------------------------------------------------


def release_team(conn: sqlite3.Connection, league_id: int, user_id: int, team_id: int,
                 owner_name: str | None = None) -> dict:
    """Commissioner: take a team away from its manager so a new one can claim it. The franchise stays as it is; the
    departing manager's history leaves with them. Caller holds the transaction."""
    require_commissioner(conn, league_id, user_id)
    t = _team(conn, league_id, team_id)
    if t["user_id"] is None:
        raise LeagueError("nobody manages this team yet: send it an invite", 409)
    gone = t["user_id"]
    name = (owner_name or "").strip()[:40] or None
    conn.execute("""UPDATE teams SET user_id = NULL, owner_name = COALESCE(?, owner_name),
                    history_owner_id = NULL, legacy_owner_id = NULL WHERE id = ?""", (name, team_id))
    role = conn.execute("SELECT role FROM league_members WHERE league_id = ? AND user_id = ?", (league_id, gone)).fetchone()
    if role is not None and role["role"] != "commissioner":
        conn.execute("DELETE FROM league_members WHERE league_id = ? AND user_id = ?", (league_id, gone))
    conn.execute("DELETE FROM invites WHERE team_id = ? AND used_by IS NULL", (team_id,))
    _audit(conn, league_id, user_id, "team.handover", {"team_id": team_id, "from_user": gone, "owner_name": name})
    return {"team_id": team_id, "released_user": gone}


# -- add / remove before the draft --------------------------------------------


def _need_predraft(conn: sqlite3.Connection, league_id: int) -> sqlite3.Row | None:
    lg = conn.execute("SELECT status FROM leagues WHERE id = ?", (league_id,)).fetchone()
    if lg is None:
        raise LeagueError("league not found", 404)
    d = conn.execute("SELECT * FROM drafts WHERE league_id = ?", (league_id,)).fetchone()
    started = d is not None and (d["status"] != "setup" or conn.execute(
        "SELECT 1 FROM draft_picks WHERE draft_id = ? AND player_id IS NOT NULL", (d["id"],)).fetchone())
    if lg["status"] not in ("setup", "predraft") or started:
        raise LeagueError("teams can only be added or removed before the draft starts", 409)
    return d


def teams_editable(conn: sqlite3.Connection, league_id: int) -> bool:
    """True while teams can still be added or removed (before the draft starts)."""
    try:
        _need_predraft(conn, league_id)
        return True
    except LeagueError:
        return False


def _reschedule(conn: sqlite3.Connection, league_id: int) -> str:
    """Rebuild the schedule for the new team count. If the league's format can't fit it, fall back to the plain
    whole-league rotation. Returns the format in use."""
    lg = conn.execute("SELECT regular_season_weeks, locked_week, schedule_format FROM leagues WHERE id = ?",
                      (league_id,)).fetchone()
    try:
        fill_schedule(conn, league_id, lg["regular_season_weeks"], seed=league_id, keep_through=lg["locked_week"])
        return lg["schedule_format"]
    except ScheduleError:
        conn.execute("UPDATE leagues SET schedule_format = 'auto' WHERE id = ?", (league_id,))
        fill_schedule(conn, league_id, lg["regular_season_weeks"], seed=league_id, keep_through=lg["locked_week"])
        return "auto"


def _redraft(conn: sqlite3.Connection, d: sqlite3.Row | None, order: list[int]) -> None:
    if d is None:
        return
    conn.execute("UPDATE drafts SET order_json = ? WHERE id = ?", (json.dumps(order), d["id"]))
    _rebuild_picks(conn, d["id"], order, d["rounds"])


def add_team(conn: sqlite3.Connection, league_id: int, user_id: int, invite_days: int, name: str | None = None,
             owner_name: str | None = None, division_id: int | None = None) -> dict:
    """Commissioner, before the draft: add a team at the end of the draft order and waiver order, rebuild the schedule
    and return an invite for it. Caller holds the transaction."""
    require_commissioner(conn, league_id, user_id)
    d = _need_predraft(conn, league_id)
    count = conn.execute("SELECT COUNT(*) FROM teams WHERE league_id = ?", (league_id,)).fetchone()[0]
    if count >= MAX_TEAMS:
        raise LeagueError(f"a league holds at most {MAX_TEAMS} teams", 409)
    if division_id is not None:
        if not conn.execute("SELECT 1 FROM divisions WHERE id = ? AND league_id = ?", (division_id, league_id)).fetchone():
            raise LeagueError("division not found in this league", 404)
    else:     # the smallest division, so they stay even
        row = conn.execute("""SELECT d.id FROM divisions d LEFT JOIN teams t ON t.division_id = d.id
                              WHERE d.league_id = ? GROUP BY d.id ORDER BY COUNT(t.id), d.id LIMIT 1""",
                           (league_id,)).fetchone()
        division_id = row["id"] if row else None
    used = {r[0] for r in conn.execute("SELECT abbrev FROM teams WHERE league_id = ?", (league_id,))}
    n = count + 1
    while f"T{n}" in used:
        n += 1
    team_name = ((name or "").strip() or f"Team {count + 1}")[:40]
    owner = ((owner_name or "").strip() or f"Manager {count + 1}")[:40]
    priority = conn.execute("SELECT COALESCE(MAX(waiver_priority), 0) + 1 FROM teams WHERE league_id = ?",
                            (league_id,)).fetchone()[0]
    team_id = conn.execute(
        "INSERT INTO teams (league_id, division_id, owner_name, name, abbrev, logo, waiver_priority) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (league_id, division_id, owner, team_name, f"T{n}", DEFAULT_LOGO, priority)).lastrowid
    if d is not None:
        _redraft(conn, d, json.loads(d["order_json"]) + [team_id])
    fmt = _reschedule(conn, league_id)
    invite_id, token = create_invite(conn, league_id, team_id, "manager", invite_days)
    _audit(conn, league_id, user_id, "team.add", {"team_id": team_id, "name": team_name})
    return {"team_id": team_id, "name": team_name, "owner_name": owner, "schedule_format": fmt,
            "invite": {"id": invite_id, "token": token, "join_path": f"/join?token={token}"}}


def remove_team(conn: sqlite3.Connection, league_id: int, user_id: int, team_id: int) -> dict:
    """Commissioner, before the draft: delete a team, its schedule games and draft slots, and its manager's
    membership (unless that's the commissioner). Caller holds the transaction."""
    require_commissioner(conn, league_id, user_id)
    d = _need_predraft(conn, league_id)
    t = _team(conn, league_id, team_id)
    if conn.execute("SELECT COUNT(*) FROM teams WHERE league_id = ?", (league_id,)).fetchone()[0] <= MIN_TEAMS:
        raise LeagueError(f"a league needs at least {MIN_TEAMS} teams", 409)
    if conn.execute("""SELECT 1 FROM trades WHERE proposer_team_id = ? OR recipient_team_id = ?
                       UNION SELECT 1 FROM trade_parties WHERE team_id = ?""", (team_id, team_id, team_id)).fetchone():
        raise LeagueError("this team has trades on record: hand it over instead", 409)
    if d is not None:
        _redraft(conn, d, [x for x in json.loads(d["order_json"]) if x != team_id])
    conn.execute("DELETE FROM matchups WHERE league_id = ? AND (home_team_id = ? OR away_team_id = ?)",
                 (league_id, team_id, team_id))
    conn.execute("DELETE FROM transactions WHERE team_id = ?", (team_id,))
    conn.execute("DELETE FROM invites WHERE team_id = ?", (team_id,))
    if t["user_id"] is not None:
        role = conn.execute("SELECT role FROM league_members WHERE league_id = ? AND user_id = ?",
                            (league_id, t["user_id"])).fetchone()
        if role is not None and role["role"] != "commissioner":
            conn.execute("DELETE FROM league_members WHERE league_id = ? AND user_id = ?", (league_id, t["user_id"]))
    conn.execute("DELETE FROM teams WHERE id = ?", (team_id,))
    # close the gap in the waiver order
    for i, r in enumerate(conn.execute("SELECT id FROM teams WHERE league_id = ? ORDER BY waiver_priority, id",
                                       (league_id,)).fetchall(), 1):
        conn.execute("UPDATE teams SET waiver_priority = ? WHERE id = ?", (i, r["id"]))
    fmt = _reschedule(conn, league_id)
    _audit(conn, league_id, user_id, "team.remove", {"team_id": team_id, "name": t["name"]})
    return {"removed": team_id, "schedule_format": fmt}
