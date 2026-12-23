"""The team "players" every league can draft: each NFL team's defense / special teams and head coach.

The NFL player registry (Sleeper) covers QB, RB, WR, TE and K. Defenses and head coaches are per-team entries with
ESPN's ids (D/ST = -16000 - team id, coach = -14000 - team id), so scoring and history line up with ESPN's.
"""

from __future__ import annotations

import sqlite3

# ESPN pro team id, abbreviation, nickname
NFL_TEAMS = [
    (22, "ARI", "Cardinals"), (1, "ATL", "Falcons"), (33, "BAL", "Ravens"), (2, "BUF", "Bills"), (29, "CAR", "Panthers"),
    (3, "CHI", "Bears"), (4, "CIN", "Bengals"), (5, "CLE", "Browns"), (6, "DAL", "Cowboys"), (7, "DEN", "Broncos"),
    (8, "DET", "Lions"), (9, "GB", "Packers"), (34, "HOU", "Texans"), (11, "IND", "Colts"), (30, "JAX", "Jaguars"),
    (12, "KC", "Chiefs"), (13, "LV", "Raiders"), (24, "LAC", "Chargers"), (14, "LAR", "Rams"), (15, "MIA", "Dolphins"),
    (16, "MIN", "Vikings"), (17, "NE", "Patriots"), (18, "NO", "Saints"), (19, "NYG", "Giants"), (20, "NYJ", "Jets"),
    (21, "PHI", "Eagles"), (23, "PIT", "Steelers"), (25, "SF", "49ers"), (26, "SEA", "Seahawks"), (27, "TB", "Buccaneers"),
    (10, "TEN", "Titans"), (28, "WSH", "Commanders"),
]


def ensure_team_players(conn: sqlite3.Connection) -> int:
    """Add any missing D/ST and head-coach entries. Returns how many were added."""
    rows = []
    for tid, abbr, nick in NFL_TEAMS:
        rows.append((-16000 - tid, f"{nick} D/ST", "D/ST", abbr))
        rows.append((-14000 - tid, f"{nick} Coach", "HC", abbr))
    before = conn.execute("SELECT COUNT(*) FROM players WHERE id < 0").fetchone()[0]
    conn.executemany("INSERT OR IGNORE INTO players (id, name, position, nfl_team) VALUES (?, ?, ?, ?)", rows)
    return conn.execute("SELECT COUNT(*) FROM players WHERE id < 0").fetchone()[0] - before
