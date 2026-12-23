"""Manual schedule adjustment: the operations behind the schedule editor.

Each one keeps every week valid (every team plays exactly once) however it is used, only touches weeks that
haven't started, and marks the schedule as hand-edited.
"""

from __future__ import annotations

import itertools
import json
import sqlite3
from collections import defaultdict

from ..db import transaction
from ..leagues.service import require_commissioner
from .schedule import ScheduleError, pair, stored_weeks


def _league_row(conn: sqlite3.Connection, league_id: int) -> sqlite3.Row:
    return conn.execute("SELECT locked_week, regular_season_weeks FROM leagues WHERE id = ?", (league_id,)).fetchone()


def _replace_week(conn: sqlite3.Connection, league_id: int, week: int, games: list[tuple[int, int]]) -> None:
    conn.execute("DELETE FROM matchups WHERE league_id = ? AND phase = 'regular' AND week = ?", (league_id, week))
    for a, b in games:
        home, away = pair(a, b)
        conn.execute("INSERT INTO matchups (league_id, week, home_team_id, away_team_id) VALUES (?, ?, ?, ?)",
                     (league_id, week, home, away))


def _editable_week(lg: sqlite3.Row, week: int) -> None:
    if not 1 <= week <= lg["regular_season_weeks"]:
        raise ScheduleError(f"week {week} is outside the {lg['regular_season_weeks']}-week regular season")
    if week <= lg["locked_week"]:
        raise ScheduleError(f"week {week} has already started and can't be changed", 409)


def swap_teams(conn: sqlite3.Connection, league_id: int, user_id: int, week: int, team_a: int, team_b: int) -> dict:
    """Swap two teams' places in one week's games: each takes the other's opponent. The natural editor gesture is
    dragging one team onto another."""
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        _editable_week(_league_row(conn, league_id), week)
        ids = {r["id"] for r in conn.execute("SELECT id FROM teams WHERE league_id = ?", (league_id,))}
        if team_a == team_b or team_a not in ids or team_b not in ids:
            raise ScheduleError("pick two different teams from this league")
        games = stored_weeks(conn, league_id).get(week)
        if not games:
            raise ScheduleError(f"week {week} has no games to edit")
        swap = {team_a: team_b, team_b: team_a}
        new = [(swap.get(a, a), swap.get(b, b)) for a, b in games]
        changed = sorted(pair(*g) for g in new) != sorted(pair(*g) for g in games)
        if changed:
            _replace_week(conn, league_id, week, new)
            conn.execute("UPDATE leagues SET schedule_source = 'edited' WHERE id = ?", (league_id,))
            conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'schedule.swap_teams', ?)",
                         (league_id, user_id, json.dumps({"week": week, "teams": [team_a, team_b]})))
    return {"week": week, "changed": changed}


def swap_weeks(conn: sqlite3.Connection, league_id: int, user_id: int, week_a: int, week_b: int) -> dict:
    """Exchange two whole weeks of the schedule (both must still be unplayed)."""
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        lg = _league_row(conn, league_id)
        if week_a == week_b:
            raise ScheduleError("pick two different weeks")
        for w in (week_a, week_b):
            _editable_week(lg, w)
        # park one week on a scratch number so the unique (league, week, team) constraints never collide
        move = "UPDATE matchups SET week = ? WHERE league_id = ? AND phase = 'regular' AND week = ?"
        conn.execute(move, (-1, league_id, week_a))
        conn.execute(move, (week_a, league_id, week_b))
        conn.execute(move, (week_b, league_id, -1))
        conn.execute("UPDATE leagues SET schedule_source = 'edited' WHERE id = ?", (league_id,))
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'schedule.swap_weeks', ?)",
                     (league_id, user_id, json.dumps({"weeks": [week_a, week_b]})))
    return {"weeks": [week_a, week_b]}


def check_schedule(conn: sqlite3.Connection, league_id: int, proposed: dict[int, list[tuple[int, int]]] | None = None) -> dict:
    """Problems with the stored schedule, or with it after applying `proposed` weeks (so the editor can validate a draft
    before saving). Errors make a week unplayable; warnings are unusual but allowed."""
    total = conn.execute("SELECT regular_season_weeks FROM leagues WHERE id = ?", (league_id,)).fetchone()[0]
    weeks = {**stored_weeks(conn, league_id), **(proposed or {})}
    teams = {r["id"]: r["division_id"] for r in conn.execute("SELECT id, division_id FROM teams WHERE league_id = ?", (league_id,))}
    issues: list[dict] = []
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM teams WHERE league_id = ?", (league_id,))}

    def nm(t: int) -> str:
        return names.get(t, f"team {t}")

    def nms(ts) -> str:
        return ", ".join(nm(t) for t in ts)

    def add(level: str, week: int | None, message: str) -> None:
        issues.append({"level": level, "week": week, "message": message})

    for week in range(1, total + 1):
        games = weeks.get(week)
        if not games:
            add("error", week, "no games scheduled")
            continue
        seen = [t for g in games for t in g]
        if unknown := sorted({t for t in seen if t not in teams}):
            add("error", week, f"unknown team ids {unknown}")
        if any(a == b for a, b in games):
            add("error", week, "a team plays itself")
        if dupes := sorted({t for t in seen if seen.count(t) > 1}):
            add("error", week, f"{nms(dupes)} play more than once")
        if missing := sorted(set(teams) - set(seen)):
            add("error", week, f"{nms(missing)} have no game")
    meetings: dict[tuple[int, int], list[int]] = defaultdict(list)
    for week, games in sorted(weeks.items()):
        if not 1 <= week <= total:
            add("error", week, "outside the regular season")
            continue
        for a, b in games:
            meetings[pair(a, b)].append(week)
            if a in teams and b in teams and teams[a] != teams[b]:
                add("warning", week, f"cross-division game: {nm(a)} v {nm(b)}")
    by_div: dict[int | None, list[int]] = defaultdict(list)
    for t, d in teams.items():
        by_div[d].append(t)
    for members in by_div.values():
        # A full season has every division pair meeting twice. A shorter one (13 weeks for 8 teams) has each team
        # skip exactly one rival's second meeting, so a pair meets once or twice and each team has `skipped` singles.
        skipped = max(2 * (len(members) - 1) - total, 0)
        singles: dict[int, int] = defaultdict(int)
        for a, b in itertools.combinations(sorted(members), 2):
            n = len(meetings.get((a, b), []))
            if n == 1 and skipped:
                singles[a] += 1
                singles[b] += 1
            elif n != 2:
                expect = "once or twice" if skipped else "twice"
                add("warning", None, f"{nm(a)} and {nm(b)} meet {n} time(s); a {total}-week season has division rivals meeting {expect}")
        for t in sorted(members):
            if skipped and singles[t] != skipped:
                add("warning", None, f"{nm(t)} plays {singles[t]} rival(s) only once; a {total}-week season expects {skipped}")
    for (a, b), ws in meetings.items():
        for w1, w2 in zip(ws, ws[1:]):
            if w2 == w1 + 1:
                add("warning", w2, f"{nm(a)} and {nm(b)} play in back-to-back weeks ({w1}, {w2})")
    return {"ok": not any(i["level"] == "error" for i in issues), "issues": issues}


MIN_REGULAR_WEEKS, MAX_REGULAR_WEEKS = 8, 17


def set_regular_season_length(conn: sqlite3.Connection, league_id: int, user_id: int, weeks: int) -> dict:
    """Change how many weeks the regular season lasts, e.g. shorten it to leave room for a two-week final. Shrinking drops the
    trailing unplayed weeks; growing adds empty weeks the commissioner then fills in (the schedule check flags them until
    they are). Refused if it would cut played weeks or collide with playoff games already scheduled."""
    require_commissioner(conn, league_id, user_id)
    if isinstance(weeks, bool) or not MIN_REGULAR_WEEKS <= weeks <= MAX_REGULAR_WEEKS:
        raise ScheduleError(f"the regular season must be {MIN_REGULAR_WEEKS} to {MAX_REGULAR_WEEKS} weeks")
    with transaction(conn):
        lg = conn.execute("SELECT locked_week, regular_season_weeks FROM leagues WHERE id = ?", (league_id,)).fetchone()
        if weeks < lg["locked_week"]:
            raise ScheduleError(f"weeks up to {lg['locked_week']} have already started, so the season can't be shorter than that", 409)
        saved = conn.execute("SELECT playoff_format FROM leagues WHERE id = ?", (league_id,)).fetchone()["playoff_format"]
        played = conn.execute("SELECT 1 FROM bracket_games WHERE league_id = ? AND status IN ('final', 'bye')", (league_id,)).fetchone()
        if saved and not played:
            conn.execute("DELETE FROM brackets WHERE league_id = ?", (league_id,))   # rebuilt from the format below
        clash = [r["key"] for r in conn.execute(
            "SELECT g.key, g.weeks FROM bracket_games g WHERE g.league_id = ?", (league_id,)) if min(json.loads(r["weeks"])) <= weeks]
        if clash:
            raise ScheduleError(f"playoff games are already scheduled in weeks {weeks} or earlier: {sorted(clash)[:5]}", 409)
        removed = conn.execute("DELETE FROM matchups WHERE league_id = ? AND phase = 'regular' AND week > ?", (league_id, weeks)).rowcount
        conn.execute("UPDATE leagues SET regular_season_weeks = ?, schedule_source = 'edited' WHERE id = ?", (weeks, league_id))
        if saved and not played:
            from ..brackets.service import materialize_saved   # here: the brackets package imports matchups
            materialize_saved(conn, league_id)
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'schedule.season_length', ?)",
                     (league_id, user_id, json.dumps({"from": lg["regular_season_weeks"], "to": weeks, "games_removed": removed})))
    return {"regular_season_weeks": weeks, "games_removed": removed, "empty_weeks": list(range(lg["regular_season_weeks"] + 1, weeks + 1))}
