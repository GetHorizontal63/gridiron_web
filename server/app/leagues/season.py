"""Commissioner: change the length of the regular season and the schedule format, even after weeks are played.

Every finalized week keeps each team's score in team_week_scores (playoff weeks too), so a rebuilt schedule can be
filled in for weeks already played straight from those scores: records, standings and brackets follow from them."""

from __future__ import annotations

import json
import random
import sqlite3

from ..brackets import formats as playoff_formats
from ..brackets import service as brackets
from ..matchups import formats as schedule_formats
from ..matchups.schedule import ScheduleError, fill_schedule
from .service import LeagueError, require_commissioner


def set_season(conn: sqlite3.Connection, league_id: int, user_id: int, weeks: int, fmt: str | None = None,
               replay: bool = False, seed: int | None = None) -> dict:
    """Set the regular season to `weeks` weeks (and the schedule format to `fmt`) and rebuild the schedule. Weeks
    already played are kept as they are unless `replay`, which redraws them too (their results come from the scores
    already recorded). Caller holds the transaction."""
    require_commissioner(conn, league_id, user_id)
    if not 1 <= weeks <= playoff_formats.LAST_WEEK:
        raise LeagueError(f"the regular season is 1 to {playoff_formats.LAST_WEEK} weeks", 422)
    if fmt is not None and fmt not in schedule_formats.KEYS:
        raise LeagueError(f"unknown schedule format {fmt!r}", 422)
    lg = conn.execute("SELECT * FROM leagues WHERE id = ?", (league_id,)).fetchone()
    if lg is None:
        raise LeagueError("league not found", 404)
    played = min(lg["locked_week"], lg["regular_season_weeks"])          # regular-season weeks already under way
    keep = 0 if replay else min(played, weeks)
    conn.execute("UPDATE leagues SET regular_season_weeks = ?, schedule_format = COALESCE(?, schedule_format) WHERE id = ?",
                 (weeks, fmt, league_id))
    conn.execute("DELETE FROM matchups WHERE league_id = ? AND phase = 'regular' AND week > ?", (league_id, weeks))
    try:
        games = fill_schedule(conn, league_id, weeks, seed if seed is not None else random.randrange(1 << 30), keep_through=keep)
    except ScheduleError as e:
        raise LeagueError(str(e), e.status) from e
    # weeks already final get their results from the recorded scores
    conn.execute(
        """UPDATE matchups SET
             home_score = (SELECT score FROM team_week_scores s WHERE s.league_id = matchups.league_id
                           AND s.team_id = matchups.home_team_id AND s.week = matchups.week),
             away_score = (SELECT score FROM team_week_scores s WHERE s.league_id = matchups.league_id
                           AND s.team_id = matchups.away_team_id AND s.week = matchups.week)
           WHERE league_id = ? AND phase = 'regular' AND week <= ?""", (league_id, lg["finalized_week"]))
    conn.execute("UPDATE leagues SET schedule_source = 'generated' WHERE id = ?", (league_id,))
    # the playoffs move with the season: rebuild the brackets for the new weeks (the old ones are dropped)
    conn.execute("DELETE FROM brackets WHERE league_id = ?", (league_id,))
    problem = None
    if lg["playoff_format"] or lg["finalized_week"] >= weeks:
        try:
            brackets._materialize(conn, league_id, brackets.layout_for(conn, league_id))
        except playoff_formats.FormatError as e:
            problem = str(e)
    else:
        try:
            brackets.layout_for(conn, league_id)
        except playoff_formats.FormatError as e:
            problem = str(e)
    if lg["status"] == "complete" and lg["finalized_week"] < playoff_formats.LAST_WEEK:
        conn.execute("UPDATE leagues SET status = 'in_season' WHERE id = ?", (league_id,))
    conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'season.length', ?)",
                 (league_id, user_id, json.dumps({"weeks": weeks, "format": fmt, "replay": replay})))
    return {"regular_season_weeks": weeks, "schedule_format": fmt or lg["schedule_format"], "games": games,
            "kept_through": keep, "playoff_problem": problem}
