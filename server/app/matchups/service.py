"""Matchups and standings on top of the schedule, team scoring and the tiebreak rules."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from ..brackets import formats as playoff_formats
from ..db import transaction
from ..gamedata.service import WeekStats
from ..leagues.service import LeagueError
from ..rosters.scoring import team_week_score
from .standings import compute_standings, playoff_position

_TEAM_COLUMNS = """t.id AS team_id, t.name, t.abbrev, t.logo, t.owner_name, t.division_id, d.name AS division"""


def _league(conn: sqlite3.Connection, league_id: int) -> sqlite3.Row:
    lg = conn.execute("SELECT * FROM leagues WHERE id = ?", (league_id,)).fetchone()
    if lg is None:
        raise LeagueError("league not found", 404)
    return lg


def standings(conn: sqlite3.Connection, league_id: int) -> dict:
    lg = _league(conn, league_id)
    teams = [dict(r) for r in conn.execute(
        f"SELECT {_TEAM_COLUMNS} FROM teams t LEFT JOIN divisions d ON d.id = t.division_id WHERE t.league_id = ?",
        (league_id,))]
    games = [dict(r) for r in conn.execute(
        """SELECT week, home_team_id, away_team_id, home_score, away_score FROM matchups
           WHERE league_id = ? AND phase = 'regular' AND home_score IS NOT NULL AND away_score IS NOT NULL""",
        (league_id,))]
    result = compute_standings(teams, games, lg["tiebreak"])
    total = conn.execute("SELECT COUNT(*) FROM matchups WHERE league_id = ? AND phase = 'regular'", (league_id,)).fetchone()[0]
    per_team = 2 * total // max(len(teams), 1) if teams else 0
    final = lg["finalized_week"] >= lg["regular_season_weeks"]
    divisions = []
    for div_id, rows in sorted(result["divisions"].items(), key=lambda kv: (kv[1][0]["division"] or "", kv[0])):
        divisions.append({
            "division_id": div_id, "name": rows[0]["division"],
            "teams": [{**r, "games_remaining": max(per_team - r["wins"] - r["losses"] - r["ties"], 0),
                       "playoff_position": playoff_position(r["rank"], lg["playoff_auto_per_division"],
                                                            lg["playoff_playin_per_division"])} for r in rows],
        })
    overall = [{"team_id": r["team_id"], "overall_rank": r["overall_rank"]} for r in result["overall"]]
    places, fmt_name = _playoff_places(conn, lg, divisions, overall, len(teams))
    for d in divisions:
        for t in d["teams"]:
            t["playoff"] = places.get(t["team_id"], {"tag": "out", "label": "Out"})
    return {"season": lg["season"], "through_week": lg["finalized_week"], "regular_season_weeks": lg["regular_season_weeks"],
            "final": final, "schedule_source": lg["schedule_source"], "tiebreak": lg["tiebreak"], "playoff_format_name": fmt_name,
            "playoff_format": {"championship_per_division": lg["playoff_auto_per_division"],
                               "play_in_per_division": lg["playoff_playin_per_division"]},
            "divisions": divisions,
            "overall": overall}


def _playoff_places(conn: sqlite3.Connection, lg: sqlite3.Row, divisions: list[dict], overall: list[dict],
                    n_teams: int) -> tuple[dict, str]:
    """Each team's place in the league's playoff format if the season ended today (or as it did end)."""
    if lg["playoff_format"]:
        fmt = json.loads(lg["playoff_format"])
    else:
        fmt = playoff_formats.default(n_teams, len(divisions), lg["playoff_auto_per_division"], lg["playoff_playin_per_division"])
    try:
        f = playoff_formats.normalize(fmt, n_teams, len(divisions))
        layout = playoff_formats.layout(f, sorted(d["division_id"] for d in divisions), n_teams, lg["regular_season_weeks"])
    except playoff_formats.FormatError:
        return {}, ""
    ctx = playoff_formats.context(divisions, overall)
    name = next((x["name"] for x in playoff_formats.FORMATS if x["key"] == f["format"]), "")
    return playoff_formats.positions(f, layout, ctx), name


def week_matchups(conn: sqlite3.Connection, league_id: int, week: int | None = None) -> list[dict]:
    where, args = ("AND m.week = ?", (league_id, week)) if week else ("", (league_id,))
    rows = conn.execute(
        f"""SELECT m.id, m.week, m.phase, m.home_score, m.away_score,
                   h.id AS home_id, h.name AS home_name, h.abbrev AS home_abbrev, h.logo AS home_logo, h.owner_name AS home_owner,
                   a.id AS away_id, a.name AS away_name, a.abbrev AS away_abbrev, a.logo AS away_logo, a.owner_name AS away_owner,
                   d.name AS division
            FROM matchups m JOIN teams h ON h.id = m.home_team_id JOIN teams a ON a.id = m.away_team_id
            LEFT JOIN divisions d ON d.id = h.division_id
            WHERE m.league_id = ? {where} ORDER BY m.week, d.name, h.name""", args)
    return [{
        "id": r["id"], "week": r["week"], "phase": r["phase"], "division": r["division"],
        "home": {"team_id": r["home_id"], "name": r["home_name"], "abbrev": r["home_abbrev"], "logo": r["home_logo"],
                 "owner_name": r["home_owner"], "score": r["home_score"]},
        "away": {"team_id": r["away_id"], "name": r["away_name"], "abbrev": r["away_abbrev"], "logo": r["away_logo"],
                 "owner_name": r["away_owner"], "score": r["away_score"]},
    } for r in rows]


def apply_live_scores(conn: sqlite3.Connection, league_id: int, matchups: list[dict], stats: WeekStats) -> None:
    """Fill in scores for unfinished matchups of the *current* week from lineups + game data (in place)."""
    for m in matchups:
        for side in ("home", "away"):
            if m[side]["score"] is None:
                m[side]["score"] = team_week_score(conn, league_id, m[side]["team_id"], m["week"], stats)["total"]
        m["live"] = True


def record_week_scores(conn: sqlite3.Connection, league_id: int, week: int, stats: WeekStats) -> int:
    """Store every team's final score for a finalized week (team_week_scores) and every rostered player's final
    points (player_week_points, starters and bench), then fill in that week's matchup results. Playoff weeks have no
    matchups but still get their scores recorded, which is what bracket games add up. Idempotent: existing scores
    are never recomputed. Returns rows written."""
    lg = _league(conn, league_id)
    if week > lg["finalized_week"]:
        raise LeagueError(f"week {week} is not final yet", 409)
    written = 0
    with transaction(conn):
        have = {r["team_id"] for r in conn.execute(
            "SELECT team_id FROM team_week_scores WHERE league_id = ? AND week = ?", (league_id, week))}
        have_players = {r["team_id"] for r in conn.execute(
            "SELECT DISTINCT team_id FROM player_week_points WHERE league_id = ? AND week = ? AND final = 1",
            (league_id, week))}
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for t in conn.execute("SELECT id FROM teams WHERE league_id = ?", (league_id,)).fetchall():
            if t["id"] in have and t["id"] in have_players:
                continue
            scored = team_week_score(conn, league_id, t["id"], week, stats)
            if t["id"] not in have:
                conn.execute("INSERT INTO team_week_scores (league_id, team_id, week, score) VALUES (?, ?, ?, ?)",
                             (league_id, t["id"], week, scored["total"]))
                written += 1
            if t["id"] not in have_players:
                for e in scored["starters"] + scored["bench"]:
                    conn.execute(
                        """INSERT INTO player_week_points (league_id, team_id, week, player_id, slot, points, final, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                           ON CONFLICT (league_id, team_id, week, player_id)
                           DO UPDATE SET slot = excluded.slot, points = excluded.points, final = 1, updated_at = excluded.updated_at""",
                        (league_id, t["id"], week, e["player_id"], e["slot"], round(e["points"], 2), now))
        cur = conn.execute(
            """UPDATE matchups SET
                 home_score = (SELECT score FROM team_week_scores s WHERE s.league_id = matchups.league_id
                               AND s.team_id = matchups.home_team_id AND s.week = matchups.week),
                 away_score = (SELECT score FROM team_week_scores s WHERE s.league_id = matchups.league_id
                               AND s.team_id = matchups.away_team_id AND s.week = matchups.week)
               WHERE league_id = ? AND week = ? AND (home_score IS NULL OR away_score IS NULL)""", (league_id, week))
        written += cur.rowcount
    return written


def weeks_missing_scores(conn: sqlite3.Connection, league_id: int) -> list[int]:
    """Finalized weeks where some team has no recorded score, or a matchup has no result."""
    lg = _league(conn, league_id)
    n_teams = conn.execute("SELECT COUNT(*) FROM teams WHERE league_id = ?", (league_id,)).fetchone()[0]
    scored = {r["week"]: r["n"] for r in conn.execute(
        "SELECT week, COUNT(*) AS n FROM team_week_scores WHERE league_id = ? GROUP BY week", (league_id,))}
    unresolved = {r["week"] for r in conn.execute(
        "SELECT DISTINCT week FROM matchups WHERE league_id = ? AND (home_score IS NULL OR away_score IS NULL)",
        (league_id,))}
    # a week finalized before player points were kept (or interrupted mid-way) has lineups but no final player rows
    no_players = {r["week"] for r in conn.execute(
        """SELECT DISTINCT l.week FROM lineup_history l WHERE l.league_id = ? AND NOT EXISTS (
               SELECT 1 FROM player_week_points p WHERE p.league_id = l.league_id AND p.week = l.week AND p.final = 1)""",
        (league_id,))}
    imported = lg["imported_through_week"] or 0          # imported weeks' player points live in the history file
    return [w for w in range(1, lg["finalized_week"] + 1)
            if scored.get(w, 0) < n_teams or w in unresolved or (w in no_players and w > imported)]
