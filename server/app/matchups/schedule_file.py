"""Importing a league's real schedule from a schedule file (e.g. the one an ESPN league's weekly update writes).

The file names teams by owner, so it works for any league whose Gridiron teams have the same owners:

    {"format": "gridiron-schedule/1", "season": 2026, "source": "espn",
     "teams": [{"owner": "Alex", "name": "Alex's Team"}, ...],                    (optional; names help matching)
     "weeks": {"1": [{"home": "Alex", "away": "Morgan"}, ...], ...}}

Only weeks that haven't started and are inside the regular season are imported; the rest are reported, never
changed. Every imported week must have every team playing once (the same check as the schedule editor).
"""

from __future__ import annotations

import json
import sqlite3

from ..db import transaction
from ..leagues.service import require_commissioner
from .schedule import ScheduleError, pair, validate_weeks

FORMAT = "gridiron-schedule/1"


def _norm(s) -> str:
    return " ".join(str(s or "").split()).casefold()


def plan(conn: sqlite3.Connection, league_id: int, doc: dict) -> dict:
    """Check a schedule file against the league. Returns {"weeks": {week: [(team_id, team_id)]}, "skipped": [...],
    "season": ..., "source": ...}. Raises ScheduleError for anything that would make the import wrong."""
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise ScheduleError(f"not a schedule file (expected \"format\": \"{FORMAT}\")")
    lg = conn.execute("SELECT season, locked_week, regular_season_weeks FROM leagues WHERE id = ?", (league_id,)).fetchone()
    if lg is None:
        raise ScheduleError("league not found", 404)
    if doc.get("season") is not None and int(doc["season"]) != lg["season"]:
        raise ScheduleError(f"the file is for the {doc['season']} season; this league is {lg['season']}")
    weeks = doc.get("weeks")
    if not isinstance(weeks, dict) or not weeks:
        raise ScheduleError("the file has no weeks")

    teams = conn.execute("SELECT id, owner_name, name FROM teams WHERE league_id = ?", (league_id,)).fetchall()
    by_owner = {_norm(t["owner_name"]): t["id"] for t in teams if t["owner_name"]}
    by_name = {_norm(t["name"]): t["id"] for t in teams}
    alias = {}                                   # the file's own team list: owner -> team name, so either can match
    for t in doc.get("teams") or []:
        if isinstance(t, dict) and t.get("owner") and t.get("name"):
            alias[_norm(t["owner"])] = _norm(t["name"])

    unknown: set[str] = set()

    def team_id(who) -> int | None:
        k = _norm(who)
        tid = by_owner.get(k) or by_name.get(k) or by_name.get(alias.get(k, ""))
        if tid is None:
            unknown.add(str(who))
        return tid

    out: dict[int, list[tuple[int, int]]] = {}
    skipped: list[str] = []
    for key in sorted(weeks, key=lambda w: int(w)):
        week = int(key)
        games = weeks[key]
        if week <= lg["locked_week"]:
            skipped.append(f"week {week}: already started, kept as it is")
            continue
        if week > lg["regular_season_weeks"]:
            skipped.append(f"week {week}: after the {lg['regular_season_weeks']}-week regular season (playoffs are set by the bracket)")
            continue
        pairs = []
        for g in games or []:
            a, b = team_id(g.get("home")), team_id(g.get("away"))
            if a is not None and b is not None:
                pairs.append(pair(a, b))
        out[week] = pairs
    if unknown:
        raise ScheduleError("no team in this league for: " + ", ".join(sorted(unknown)) +
                            " (the file names teams by owner; check the owner names under Teams & invites)")
    if not out:
        raise ScheduleError("nothing to import: " + ("; ".join(skipped) if skipped else "no weeks"))
    validate_weeks(conn, league_id, out, lg["regular_season_weeks"])
    return {"weeks": out, "skipped": skipped, "season": lg["season"], "source": doc.get("source")}


def apply(conn: sqlite3.Connection, league_id: int, doc: dict, user_id: int | None) -> dict:
    """Replace the not-yet-started regular-season weeks with the file's matchups. `user_id` None = server admin (CLI);
    otherwise the user must be the commissioner. Returns a summary, including what changed versus before."""
    if user_id is not None:
        require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        p = plan(conn, league_id, doc)
        changed = 0
        for week, games in p["weeks"].items():
            before = {pair(r["home_team_id"], r["away_team_id"]) for r in conn.execute(
                "SELECT home_team_id, away_team_id FROM matchups WHERE league_id = ? AND phase = 'regular' AND week = ?",
                (league_id, week))}
            changed += len(set(games) - before)
            conn.execute("DELETE FROM matchups WHERE league_id = ? AND phase = 'regular' AND week = ?", (league_id, week))
            for home, away in games:
                conn.execute("INSERT INTO matchups (league_id, week, home_team_id, away_team_id) VALUES (?, ?, ?, ?)",
                             (league_id, week, home, away))
        conn.execute("UPDATE leagues SET schedule_source = 'imported' WHERE id = ?", (league_id,))
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'schedule.import_file', ?)",
                     (league_id, user_id, json.dumps({"weeks": sorted(p["weeks"]), "source": p["source"]})))
    return preview(p, changed)


def preview(p: dict, changed: int | None = None) -> dict:
    weeks = sorted(p["weeks"])
    out = {"weeks": weeks, "games": sum(len(g) for g in p["weeks"].values()), "skipped": p["skipped"], "source": p["source"]}
    if changed is not None:
        out["changed_games"] = changed
    return out


def check(conn: sqlite3.Connection, league_id: int, doc: dict, user_id: int) -> dict:
    """Commissioner dry run: what an import would do, without writing anything."""
    require_commissioner(conn, league_id, user_id)
    p = plan(conn, league_id, doc)
    changed = 0
    for week, games in p["weeks"].items():
        before = {pair(r["home_team_id"], r["away_team_id"]) for r in conn.execute(
            "SELECT home_team_id, away_team_id FROM matchups WHERE league_id = ? AND phase = 'regular' AND week = ?",
            (league_id, week))}
        changed += len(set(games) - before)
    return preview(p, changed)
