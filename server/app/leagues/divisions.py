"""The commissioner's division setup: how many divisions, their names, which teams are in each, and the schedule format.

Divisions can change only before the first week starts. Standings, the schedule and playoff places all depend on them.
Saving rebuilds the regular-season schedule in the chosen format. It also rebuilds the playoff brackets from the
league's playoff format, because brackets name their entrants by division place.
"""

from __future__ import annotations

import json
import random
import sqlite3
from collections import Counter

from ..db import transaction
from ..matchups import formats as schedule_formats
from ..matchups.schedule import ScheduleError, fill_schedule
from .service import LeagueError, require_commissioner

MAX_DIVISIONS = 16


def describe(conn: sqlite3.Connection, league_id: int) -> dict:
    lg = conn.execute("SELECT * FROM leagues WHERE id = ?", (league_id,)).fetchone()
    if lg is None:
        raise LeagueError("league not found", 404)
    divs = [dict(r) for r in conn.execute("SELECT id, name FROM divisions WHERE league_id = ? ORDER BY id", (league_id,))]
    teams = conn.execute("SELECT id, name, abbrev, owner_name, division_id FROM teams WHERE league_id = ? ORDER BY id",
                         (league_id,)).fetchall()
    for d in divs:
        d["team_ids"] = [t["id"] for t in teams if t["division_id"] == d["id"]]
    sizes = [len(d["team_ids"]) for d in divs if d["team_ids"]]
    return {"divisions": divs, "teams": [dict(t) for t in teams], "schedule_format": lg["schedule_format"],
            "regular_season_weeks": lg["regular_season_weeks"], "locked": lg["locked_week"] > 0,
            "formats": [{**f, "problem": schedule_formats.check(f["key"], sizes, lg["regular_season_weeks"])}
                        for f in schedule_formats.FORMATS]}


def save(conn: sqlite3.Connection, league_id: int, user_id: int, divisions: list[dict], schedule_format: str,
         seed: int | None = None) -> dict:
    """Replace the league's divisions with `divisions` ([{"name", "team_ids"}], in order) and rebuild the schedule."""
    require_commissioner(conn, league_id, user_id)
    if not 1 <= len(divisions) <= MAX_DIVISIONS:
        raise LeagueError(f"a league has 1 to {MAX_DIVISIONS} divisions", 422)
    names = [str(d.get("name") or "").strip() for d in divisions]
    if any(not n or len(n) > 40 for n in names):
        raise LeagueError("every division needs a name of up to 40 characters", 422)
    if len({n.lower() for n in names}) != len(names):
        raise LeagueError("two divisions have the same name", 422)
    with transaction(conn):
        lg = conn.execute("SELECT * FROM leagues WHERE id = ?", (league_id,)).fetchone()
        if lg["locked_week"] > 0:
            raise LeagueError("divisions can't change once the season has started", 409)
        team_ids = {r["id"] for r in conn.execute("SELECT id FROM teams WHERE league_id = ?", (league_id,))}
        placed = [t for d in divisions for t in d.get("team_ids") or []]
        counts = Counter(placed)
        if any(c > 1 for c in counts.values()):
            raise LeagueError("a team is in more than one division", 422)
        if set(placed) != team_ids:
            missing, extra = sorted(team_ids - set(placed)), sorted(set(placed) - team_ids)
            raise LeagueError("every team must be in exactly one division"
                              + (f" (missing team ids {missing})" if missing else "")
                              + (f" (unknown team ids {extra})" if extra else ""), 422)
        if any(not d.get("team_ids") for d in divisions):
            raise LeagueError("every division needs at least one team", 422)
        sizes = [len(d["team_ids"]) for d in divisions]
        problem = schedule_formats.check(schedule_format, sizes, lg["regular_season_weeks"])
        if problem:
            raise LeagueError(f"schedule format: {problem}", 422)

        old = [r["id"] for r in conn.execute("SELECT id FROM divisions WHERE league_id = ? ORDER BY id", (league_id,))]
        for i in old:                                       # free the names first so divisions can swap names
            conn.execute("UPDATE divisions SET name = ? WHERE id = ?", (f"__renaming {i}", i))
        ids = []
        for i, name in enumerate(names):
            if i < len(old):
                conn.execute("UPDATE divisions SET name = ? WHERE id = ?", (name, old[i]))
                ids.append(old[i])
            else:
                ids.append(conn.execute("INSERT INTO divisions (league_id, name) VALUES (?, ?)", (league_id, name)).lastrowid)
        for div_id, d in zip(ids, divisions):
            for t in d["team_ids"]:
                conn.execute("UPDATE teams SET division_id = ? WHERE id = ? AND league_id = ?", (div_id, t, league_id))
        for gone in old[len(names):]:
            conn.execute("DELETE FROM divisions WHERE id = ?", (gone,))
        # brackets name entrants by division place, so they are rebuilt from the playoff format
        conn.execute("DELETE FROM brackets WHERE league_id = ?", (league_id,))
        conn.execute("UPDATE leagues SET schedule_format = ?, schedule_source = 'generated' WHERE id = ?",
                     (schedule_format, league_id))
        try:
            games = fill_schedule(conn, league_id, lg["regular_season_weeks"],
                                  seed if seed is not None else random.randrange(1 << 30), keep_through=0)
        except ScheduleError as e:
            raise LeagueError(f"schedule: {e}", 422) from e
        from ..brackets.service import materialize_saved   # here: the brackets package imports leagues.service
        materialize_saved(conn, league_id)
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'divisions.save', ?)",
                     (league_id, user_id, json.dumps({"divisions": [{"name": n, "teams": len(d["team_ids"])}
                                                                    for n, d in zip(names, divisions)],
                                                      "schedule_format": schedule_format})))
    return {**describe(conn, league_id), "games": games}
