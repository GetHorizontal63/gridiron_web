"""Build a platform league from the historical data in league.db.

league.db is opened read-only (query_only); nothing is written to it.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from ..db import transaction
from ..matchups.schedule import ScheduleError, fill_schedule
from ..matchups.service import standings as league_standings
from ..scoring import catalog
from . import service

SLOT_ORDER = ["QB", "RB", "WR", "TE", "FLEX", "D/ST", "K", "P", "HC", "BE", "IR"]
DEFAULT_LOGO = "assets/icons/ffl-logos/default.svg"
_POSITION_SLOTS = {"QB", "RB", "WR", "TE", "K", "P", "D/ST", "HC"}  # slots only one position can fill


class SeedError(Exception):
    pass


def _open_legacy(path: Path) -> sqlite3.Connection:
    if not Path(path).exists():
        raise SeedError(f"league history database not found: {path}")
    legacy = sqlite3.connect(path)
    legacy.row_factory = sqlite3.Row
    legacy.execute("PRAGMA query_only = ON")
    return legacy


def _season_names(legacy_path: Path, season: int) -> dict[str, str]:
    """{owner: that season's team name} from team_names.json beside league.db (the league's real names), if present."""
    f = Path(legacy_path).with_name("team_names.json")
    try:
        names = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {owner: by_season[str(season)] for owner, by_season in names.items()
            if isinstance(by_season, dict) and by_season.get(str(season))}


def _abbrevs(names: list[str]) -> list[str]:
    """First up-to-4 letters of each name, made unique (ANTH, ANTH2, ...)."""
    seen: dict[str, int] = {}
    out = []
    for n in names:
        base = "".join(c for c in n.upper() if c.isalnum())[:4] or "TEAM"
        seen[base] = seen.get(base, 0) + 1
        out.append(base if seen[base] == 1 else f"{base[:4]}{seen[base]}")
    return out


def _locked_week(legacy: sqlite3.Connection, season: int) -> int:
    """Last week of an unbroken run of fully-completed weeks from week 1 (0 if week 1 isn't done)."""
    locked = 0
    for r in legacy.execute(
        "SELECT week, COUNT(*) AS n, SUM(completed) AS done FROM nfl_games WHERE season = ? GROUP BY week ORDER BY week",
        (season,),
    ):
        if r["week"] != locked + 1 or r["done"] != r["n"]:
            break
        locked = r["week"]
    return locked


def _slot_counts(legacy: sqlite3.Connection, season: int, week: int) -> dict[str, int]:
    """Lineup structure as actually used: the most any team holds in each slot that week."""
    rows = legacy.execute(
        """SELECT slot_position, MAX(n) AS n FROM (
             SELECT r.roster_id, p.slot_position, COUNT(*) AS n
             FROM fantasy_rosters r JOIN fantasy_roster_players p USING (roster_id)
             WHERE r.season = ? AND r.week = ? GROUP BY r.roster_id, p.slot_position)
           GROUP BY slot_position""",
        (season, week),
    )
    return {r["slot_position"]: r["n"] for r in rows}


def _seed_rosters(conn, league_id, team_by_owner, legacy_players, legacy_lineups, latest_week, finalized) -> None:
    """Players registry, each team's current roster (its latest recorded lineup), and frozen lineups for
    every finished week, all from league.db history."""
    conn.executemany(
        "INSERT OR IGNORE INTO players (id, name, position, nfl_team) VALUES (?, ?, ?, ?)",
        [(p["player_id"], p["name"], p["position"], p["pro_team"]) for p in legacy_players],
    )
    # league.db's player positions are unreliable (e.g. a TE stored as WR). The league's own lineups are ground
    # truth: ESPN only lets a player start at his real position, so whoever started at a position slot has it.
    for row in legacy_lineups:  # ordered by week, so the latest evidence wins
        if row["slot_position"] in _POSITION_SLOTS:
            conn.execute("UPDATE players SET position = ? WHERE id = ? AND position IS NOT ?",
                         (row["slot_position"], row["player_id"], row["slot_position"]))
    for row in legacy_lineups:
        team_id = team_by_owner.get(row["owner_id"])
        if team_id is None:
            continue
        if row["week"] == latest_week:
            conn.execute(
                "INSERT INTO roster_entries (league_id, team_id, player_id, slot) VALUES (?, ?, ?, ?)",
                (league_id, team_id, row["player_id"], row["slot_position"]),
            )
            conn.execute(
                "UPDATE players SET injury_status = ?, nfl_team = COALESCE(?, nfl_team) WHERE id = ?",
                (row["injury_status"], row["pro_team"], row["player_id"]),
            )
        if row["week"] <= finalized:
            conn.execute(
                "INSERT OR IGNORE INTO lineup_history (league_id, team_id, week, player_id, slot) VALUES (?, ?, ?, ?, ?)",
                (league_id, team_id, row["week"], row["player_id"], row["slot_position"]),
            )


# From the league's ESPN settings (rules_2025.json positionLimits). Head coach wasn't a slot in 2025, so its limit is a guess
# that matches the other single-slot team positions; the commissioner can change it.
DEFAULT_POSITION_LIMITS = {"QB": 2, "RB": 5, "WR": 6, "TE": 2, "K": 2, "P": 2, "D/ST": 2, "HC": 2}


def _seed_transactions(conn, league_id) -> None:
    """Position limits, and the starting waiver order: worst team first, best team last."""
    conn.executemany("INSERT INTO position_limits (league_id, position, max_count) VALUES (?, ?, ?)",
                     [(league_id, p, n) for p, n in DEFAULT_POSITION_LIMITS.items()])
    ranked = [r["team_id"] for r in league_standings(conn, league_id)["overall"]]   # best first
    for i, team_id in enumerate(reversed(ranked), 1):
        conn.execute("UPDATE teams SET waiver_priority = ? WHERE id = ?", (i, team_id))


def _seed_schedule(conn, league_id, team_by_owner, legacy_matchups, finalized, regular_weeks) -> None:
    """Weeks already recorded in league.db keep ESPN's own scores; the rest of the season is generated (a
    division double round-robin like every past season) until the commissioner imports the real schedule."""
    last_known = 0
    for m in legacy_matchups:
        home, away = team_by_owner.get(m["owner_id"]), team_by_owner.get(m["opponent_owner_id"])
        if home is None or away is None:
            continue
        played = m["week"] <= finalized and m["team_score"] is not None and m["opponent_score"] is not None
        conn.execute(
            "INSERT INTO matchups (league_id, week, home_team_id, away_team_id, home_score, away_score) VALUES (?, ?, ?, ?, ?, ?)",
            (league_id, m["week"], min(home, away), max(home, away),
             *(((m["team_score"], m["opponent_score"]) if home < away else (m["opponent_score"], m["team_score"]))
               if played else (None, None))))
        if played:  # ESPN's own recorded result also becomes each team's score for that week
            for team_id, score in ((home, m["team_score"]), (away, m["opponent_score"])):
                conn.execute("INSERT OR IGNORE INTO team_week_scores (league_id, team_id, week, score) VALUES (?, ?, ?, ?)",
                             (league_id, team_id, m["week"], score))
        last_known = max(last_known, m["week"])
    try:
        fill_schedule(conn, league_id, regular_weeks, seed=league_id, keep_through=last_known)
    except ScheduleError as e:
        raise SeedError(f"could not build the rest of the schedule: {e}") from e
    conn.execute("UPDATE leagues SET schedule_source = 'legacy+generated' WHERE id = ?", (league_id,))


def seed_league(
    conn: sqlite3.Connection,
    legacy_path: Path,
    season: int = 2026,
    league_name: str = "My League",
    commissioner: str = "",
    invite_days: int = 14,
    regular_season_weeks: int | None = None,
    playoff_auto_per_division: int | None = None,
    playoff_playin_per_division: int | None = None,
    scoring_override: dict[str, float] | None = None,
) -> dict:
    """Create the league, teams, divisions, lineup slots, scoring rules and one invite per team.

    Returns {"league_id", "invites": [{team, owner, role, token}]}. Raw invite tokens are
    only available here, at creation time.
    """
    legacy = _open_legacy(legacy_path)
    try:
        week_row = legacy.execute("SELECT MAX(week) AS w FROM fantasy_rosters WHERE season = ?", (season,)).fetchone()
        if week_row["w"] is None:
            raise SeedError(f"no rosters for season {season} in {legacy_path}")
        week = week_row["w"]
        teams = legacy.execute(
            """SELECT r.team_id, r.owner_id, o.display_name AS owner
               FROM fantasy_rosters r JOIN owners o USING (owner_id)
               WHERE r.season = ? AND r.week = ? ORDER BY r.team_id""",
            (season, week),
        ).fetchall()
        divisions = legacy.execute(
            """SELECT d.division_name, m.owner_id FROM divisions d JOIN division_members m USING (division_id)
               WHERE d.season = ?""",
            (season,),
        ).fetchall()
        locked = _locked_week(legacy, season)
        slots = _slot_counts(legacy, season, week)
        legacy_matchups = legacy.execute(
            """SELECT m.week, t.owner_id, t.opponent_owner_id, t.team_score, t.opponent_score
               FROM matchups m JOIN matchup_team_stats t USING (game_id)
               WHERE m.season = ? AND m.season_period = 'Regular' AND t.owner_id < t.opponent_owner_id
               ORDER BY m.week""", (season,)).fetchall()
        # 2026's own regular_season_end_week in league.db is wrong (2), so take the length from the last full season.
        prev = legacy.execute("SELECT MAX(week) AS w FROM matchups WHERE season = ? AND season_period = 'Regular'",
                              (season - 1,)).fetchone()
        regular_weeks = prev["w"] or 14
        slots_row = legacy.execute("SELECT auto_slots, playin_slots FROM playoff_division_slots WHERE season = ? LIMIT 1",
                                   (season,)).fetchone()
        playoff_auto, playoff_playin = (slots_row["auto_slots"], slots_row["playin_slots"]) if slots_row else (2, 4)
        if playoff_auto_per_division is not None:
            playoff_auto, playoff_playin = playoff_auto_per_division, playoff_playin_per_division or 0
        if regular_season_weeks is not None:
            regular_weeks = regular_season_weeks
        elif playoff_playin:
            regular_weeks -= 1  # the play-in round takes the week right after the regular season (2026: play-in is week 14)
        rule_row = legacy.execute("SELECT tiebreak FROM playoff_rules WHERE season = ?", (season,)).fetchone()
        tiebreak = {"head_to_head_points_for_point_diff": "h2h_pf_diff"}.get(
            rule_row["tiebreak"] if rule_row else None, "h2h_diff_pf")
        legacy_players = legacy.execute("SELECT player_id, name, position, pro_team FROM players").fetchall()
        legacy_lineups = legacy.execute(
            """SELECT r.week, r.owner_id, rp.player_id, rp.slot_position, rp.injury_status, rp.pro_team
               FROM fantasy_rosters r JOIN fantasy_roster_players rp USING (roster_id)
               WHERE r.season = ? ORDER BY r.week""",
            (season,),
        ).fetchall()
        scoring = legacy.execute("SELECT scoring_type FROM seasons WHERE season = ?", (season,)).fetchone()
        # team logos live with the website (web/assets); the old layout kept them next to the history database
        from app.config import Settings
        candidates = [Settings.from_env().public_dir / "assets" / "icons" / "ffl-logos",
                      Path(legacy_path).parent.parent / "assets" / "icons" / "ffl-logos"]
        logos_dir = next((d for d in candidates if d.is_dir()), candidates[0])
    finally:
        legacy.close()

    if commissioner not in {t["owner"] for t in teams}:
        raise SeedError(f"commissioner {commissioner!r} has no team in {season}: {sorted(t['owner'] for t in teams)}")
    season_names = _season_names(legacy_path, season)
    owner_division = {d["owner_id"]: d["division_name"] for d in divisions}
    finalized = min(locked, week)  # weeks whose lineups we can freeze: played AND present in the history

    with transaction(conn):
        if conn.execute("SELECT 1 FROM leagues WHERE name = ? AND season = ?", (league_name, season)).fetchone():
            raise SeedError(f"league {league_name!r} {season} already exists")
        league_id = conn.execute(
            "INSERT INTO leagues (name, season, scoring_type, status, current_week, locked_week, finalized_week, "
            "regular_season_weeks, playoff_auto_per_division, playoff_playin_per_division, tiebreak, imported_through_week, public_history) "
            "VALUES (?, ?, ?, 'in_season', ?, ?, ?, ?, ?, ?, ?, ?, 1)",
            (league_name, season, (scoring["scoring_type"] if scoring and scoring["scoring_type"] else "ppr"),
             locked + 1, locked, finalized, regular_weeks, playoff_auto, playoff_playin, tiebreak, finalized),
        ).lastrowid
        division_ids = {
            name: conn.execute("INSERT INTO divisions (league_id, name) VALUES (?, ?)", (league_id, name)).lastrowid
            for name in sorted(set(owner_division.values()))
        }
        invites = []
        for t, abbrev in zip(teams, _abbrevs([t["owner"] for t in teams])):
            logo_rel = f"assets/icons/ffl-logos/{t['owner'].lower()}.png"
            team_name = season_names.get(t["owner"]) or f"{t['owner']}'s Team"
            team_id = conn.execute(
                """INSERT INTO teams (league_id, division_id, legacy_owner_id, owner_name, name, abbrev, logo)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (league_id, division_ids.get(owner_division.get(t["owner_id"])), t["owner_id"], t["owner"],
                 team_name, abbrev, logo_rel if (logos_dir / f"{t['owner'].lower()}.png").exists() else DEFAULT_LOGO),
            ).lastrowid
            role = "commissioner" if t["owner"] == commissioner else "manager"
            _, token = service.create_invite(conn, league_id, team_id, role, invite_days)
            invites.append({"team": team_name, "owner": t["owner"], "role": role, "token": token})
        for i, slot in enumerate(sorted(slots, key=lambda s: SLOT_ORDER.index(s) if s in SLOT_ORDER else 99)):
            conn.execute(
                "INSERT INTO roster_slots (league_id, slot, count, position) VALUES (?, ?, ?, ?)",
                (league_id, slot, slots[slot], i),
            )
        # Scoring comes from the catalog (the league's real ESPN scoring, verified against ESPN's recorded
        # points), not league.db's `rules` table: for 2026 that table has wrong passing values, invented
        # yardage bonuses, and no punter/D-ST/coach rules.
        conn.executemany(
            "INSERT INTO scoring_rules (league_id, stat_category, effective_week, points) VALUES (?, ?, 1, ?)",
            [(league_id, key, points) for key, points in (scoring_override if scoring_override is not None else catalog.DEFAULTS).items()],
        )
        team_by_owner = {r["legacy_owner_id"]: r["id"] for r in conn.execute(
            "SELECT id, legacy_owner_id FROM teams WHERE league_id = ?", (league_id,))}
        _seed_rosters(conn, league_id, team_by_owner, legacy_players, legacy_lineups, week, finalized)
        _seed_schedule(conn, league_id, team_by_owner, legacy_matchups, finalized, regular_weeks)
        _seed_transactions(conn, league_id)
        conn.execute(
            "INSERT INTO audit_log (league_id, action, detail) VALUES (?, 'league.seed', ?)",
            (league_id, f"from {Path(legacy_path).name}, season {season}, week {week}"),
        )
    return {"league_id": league_id, "invites": invites, "week": week, "locked_week": locked}
