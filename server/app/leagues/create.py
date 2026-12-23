"""Create a brand-new league with no history: teams, divisions, lineup slots, default scoring and an invite per team.

The league starts before its draft ("predraft"): the commissioner claims their team with the first invite, sends the
others out, names teams, adjusts settings in Manage League, then sets up and runs the draft in the Draft Room.
"""

from __future__ import annotations

import json
import sqlite3

from ..db import transaction
from ..matchups.schedule import fill_schedule
from ..scoring import catalog
from . import service
from .teamplayers import ensure_team_players

# A common lineup: QB, 2 RB, 2 WR, TE, FLEX, D/ST, K, 7 bench, 1 IR. The commissioner can change it before the draft.
DEFAULT_SLOTS = [("QB", 1), ("RB", 2), ("WR", 2), ("TE", 1), ("FLEX", 1), ("D/ST", 1), ("K", 1), ("BE", 7), ("IR", 1)]
DEFAULT_LOGO = "assets/icons/ffl-logos/default.svg"


class CreateError(Exception):
    pass


def create_league(conn: sqlite3.Connection, *, name: str, season: int, teams: int = 10, divisions: int = 2,
                  regular_season_weeks: int = 14, playoff_auto_per_division: int = 2, playoff_playin_per_division: int = 0,
                  invite_days: int = 14, timezone: str = "America/New_York", team_names: list[str] | None = None,
                  owner_names: list[str] | None = None, division_names: list[str] | None = None,
                  scoring: dict[str, float] | None = None, slots: list[tuple[str, int]] | None = None) -> dict:
    """Returns {"league_id", "invites": [{team, role, token}]}. The first team's invite makes its holder commissioner.
    Raw invite tokens exist only here, at creation time."""
    name = (name or "").strip()
    if not name or len(name) > 60:
        raise CreateError("the league needs a name (up to 60 characters)")
    if not 2 <= teams <= 32 or teams % 2:
        raise CreateError("a league needs an even number of teams, 2 to 32")
    if divisions < 1 or teams % divisions:
        raise CreateError(f"{teams} teams can't be split evenly into {divisions} divisions")
    if not 1 <= regular_season_weeks <= 18:
        raise CreateError("the regular season is 1 to 18 weeks")
    per_div = teams // divisions
    if not 0 <= playoff_auto_per_division + playoff_playin_per_division <= per_div:
        raise CreateError("more playoff spots per division than teams in it")
    with transaction(conn):
        if conn.execute("SELECT 1 FROM leagues WHERE name = ? AND season = ?", (name, season)).fetchone():
            raise CreateError(f"league {name!r} {season} already exists")
        league_id = conn.execute(
            """INSERT INTO leagues (name, season, status, current_week, locked_week, finalized_week, regular_season_weeks,
                                    playoff_auto_per_division, playoff_playin_per_division, timezone, schedule_source)
               VALUES (?, ?, 'predraft', 1, 0, 0, ?, ?, ?, ?, 'none')""",
            (name, season, regular_season_weeks, playoff_auto_per_division, playoff_playin_per_division, timezone)).lastrowid
        dnames = list(division_names or [])
        division_ids = [conn.execute("INSERT INTO divisions (league_id, name) VALUES (?, ?)",
                                     (league_id, dnames[i] if i < len(dnames) and dnames[i] else f"Division {i + 1}")).lastrowid
                        for i in range(divisions)]
        invites = []
        for i in range(teams):
            team_name = (team_names[i] if team_names and i < len(team_names) and team_names[i] else f"Team {i + 1}")[:40]
            owner = (owner_names[i] if owner_names and i < len(owner_names) and owner_names[i] else f"Manager {i + 1}")[:40]
            team_id = conn.execute(
                "INSERT INTO teams (league_id, division_id, owner_name, name, abbrev, logo, waiver_priority) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (league_id, division_ids[i % divisions], owner, team_name, f"T{i + 1}", DEFAULT_LOGO, i + 1)).lastrowid
            role = "commissioner" if i == 0 else "manager"
            _, token = service.create_invite(conn, league_id, team_id, role, invite_days)
            invites.append({"team": team_name, "role": role, "token": token})
        conn.executemany("INSERT INTO roster_slots (league_id, slot, count, position) VALUES (?, ?, ?, ?)",
                         [(league_id, slot, n, i) for i, (slot, n) in enumerate(slots or DEFAULT_SLOTS)])
        conn.executemany("INSERT INTO scoring_rules (league_id, stat_category, effective_week, points) VALUES (?, ?, 1, ?)",
                         [(league_id, key, points) for key, points in (scoring if scoring is not None else catalog.DEFAULTS).items()])
        # the regular-season schedule now (the commissioner can regenerate, edit or import it before week 1)
        fill_schedule(conn, league_id, regular_season_weeks, seed=league_id)
        conn.execute("UPDATE leagues SET schedule_source = 'generated' WHERE id = ?", (league_id,))
        ensure_team_players(conn)
        conn.execute("INSERT INTO audit_log (league_id, action, detail) VALUES (?, 'league.create', ?)",
                     (league_id, json.dumps({"teams": teams, "divisions": divisions, "season": season})))
    return {"league_id": league_id, "invites": invites}
