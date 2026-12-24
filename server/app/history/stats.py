"""Past seasons' NFL stat lines (ESPN box scores, 2011 on) and what each player scored per season under a league's rules.

  backfill(...)       fetches every regular-season week not stored yet into stat_history (idempotent, resumable)
  ensure_league(...)  turns stat_history into a league's per-season totals (player_season_points) with its rules,
                      rebuilt only when the stored history has grown since
  player_seasons(...) a player's seasons for the draft room and player cards: [{season, games, points, avg}], newest first
"""

from __future__ import annotations

from ..gamedata.service import AllProvidersFailed

import asyncio
import hashlib
import json
import logging
import sqlite3
from datetime import datetime, timezone

from ..db import transaction
from ..rosters.scoring import _DST_BASE, _HC_BASE
from ..scoring import catalog, engine
from ..scoring import service as scoring_rules

log = logging.getLogger("history.stats")
FIRST_SEASON = 2011
_ANY = {k: 1.0 for k in catalog.DEFAULTS}          # a stat line counts if any scoring category touches it


DETAIL = 2        # what a stored week holds: 1 = games and teams, 2 = penalties too

def weeks_in(season: int) -> int:
    return 18 if season >= 2021 else 17


def last_complete_season(now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    return now.year - 1 if now.month >= 3 else now.year - 2


def status(conn: sqlite3.Connection) -> dict:
    rows = conn.execute("SELECT season, COUNT(*) AS weeks FROM stat_history_weeks GROUP BY season ORDER BY season").fetchall()
    return {"seasons": {r["season"]: r["weeks"] for r in rows},
            "complete": [r["season"] for r in rows if r["weeks"] >= weeks_in(r["season"])]}


async def backfill(conn: sqlite3.Connection, svc, first: int = FIRST_SEASON, last: int | None = None, progress=None) -> int:
    """Store each missing regular-season week's stat lines. Returns weeks fetched. Stops at the first failure
    (the next run picks up where this one stopped)."""
    last = last if last is not None else last_complete_season()
    # a week stored with less than today's detail is read again (0: no games / teams; 1: no penalties)
    have = {(r[0], r[1]) for r in conn.execute("SELECT season, week FROM stat_history_weeks WHERE detail >= ? OR games = 0", (DETAIL,))}
    fetched = 0
    # newest first: last season is what the draft room shows, so it is there a minute after the server starts
    for season in range(last, first - 1, -1):
        for week in range(1, weeks_in(season) + 1):
            if (season, week) in have:
                continue
            board = await svc.scoreboard(season, week)
            if getattr(board, "source", "espn") != "espn":
                # box scores come from ESPN and need ESPN's game ids; another provider's schedule can't be used here
                raise AllProvidersFailed(f"ESPN scoreboard unavailable for {season} week {week} (got {getattr(board, 'source', '?')})")
            games = board.data
            # a season that is over can still list a game that never finished (moved for snow, cancelled like Bills at
            # Bengals in 2022): that week is history all the same. Only a season still going waits for its weeks.
            if games and season > last_complete_season() and not all(g.status.completed for g in games):
                return fetched
            rows, game_rows = [], []
            for g in games or []:
                if g.status.state == "pre":
                    continue
                box = (await svc.box_score(g.id)).data
                game_rows.append((str(g.id), season, week, g.kickoff.isoformat() if g.kickoff else None, g.home.team.abbr, g.away.team.abbr,
                                  g.home.score, g.away.score))
                rows += [(season, week, "p", p.player_id, json.dumps(p.stats), p.team_abbr, str(g.id)) for p in box.players
                         if p.stats and engine.player_points(p.stats, _ANY)[1]]
                rows += [(season, week, "t", t.team_id, json.dumps(t.stats), t.team_abbr, str(g.id)) for t in box.teams if t.stats]
            with transaction(conn):
                conn.executemany("INSERT OR REPLACE INTO stat_history (season, week, kind, ref, stats, team, game_id) VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
                conn.executemany("INSERT OR REPLACE INTO stat_history_games VALUES (?, ?, ?, ?, ?, ?, ?, ?)", game_rows)
                conn.execute("INSERT OR REPLACE INTO stat_history_weeks (season, week, games, detail) VALUES (?, ?, ?, ?)",
                             (season, week, len(games or []), DETAIL))
            fetched += 1
            if progress:
                progress(season, week)
    return fetched


def _signature(conn: sqlite3.Connection, league_id: int) -> str:
    weeks = conn.execute("SELECT COUNT(*) || ':' || COALESCE(MAX(fetched_at), '') FROM stat_history_weeks").fetchone()[0]
    rules = conn.execute("SELECT group_concat(stat_category || '=' || points, ',') FROM (SELECT * FROM scoring_rules WHERE league_id = ? ORDER BY stat_category, effective_week)",
                         (league_id,)).fetchone()[0]
    return f"{weeks}|{hashlib.sha1((rules or '').encode()).hexdigest()}"


def ensure_league(conn: sqlite3.Connection, league_id: int) -> int:
    """Build (or rebuild) the league's per-season totals. Returns rows written (0 if already current)."""
    sig = _signature(conn, league_id)
    row = conn.execute("SELECT signature FROM player_season_points_built WHERE league_id = ?", (league_id,)).fetchone()
    if row and row["signature"] == sig:
        return 0
    rules = scoring_rules.rules_at(conn, league_id, 1)
    pos = {r["id"]: r["position"] for r in conn.execute("SELECT id, position FROM players WHERE position IS NOT NULL")}
    # ESPN ref -> our player ids: athletes by id; each team's D/ST and head coach from its ESPN team id
    want_p = {str(pid): pid for pid, p in pos.items() if pid > 0}
    totals: dict[tuple[int, int], list] = {}
    for r in conn.execute("SELECT season, kind, ref, stats FROM stat_history"):
        s = json.loads(r["stats"])
        if r["kind"] == "p":
            pid = want_p.get(r["ref"])
            if pid is None:
                continue
            pts = engine.player_points(s, rules)[0]
            t = totals.setdefault((pid, r["season"]), [0, 0.0])
            t[0] += 1
            t[1] += pts
        elif r["ref"].isdigit():
            for pid, fn in ((-(_DST_BASE + int(r["ref"])), engine.dst_points), (-(_HC_BASE + int(r["ref"])), engine.coach_points)):
                if pid in pos:
                    t = totals.setdefault((pid, r["season"]), [0, 0.0])
                    t[0] += 1
                    t[1] += fn(s, rules)[0]
    with transaction(conn):
        conn.execute("DELETE FROM player_season_points WHERE league_id = ?", (league_id,))
        conn.executemany("INSERT INTO player_season_points VALUES (?, ?, ?, ?, ?)",
                         [(league_id, pid, season, g, round(p, 2)) for (pid, season), (g, p) in totals.items()])
        conn.execute("INSERT OR REPLACE INTO player_season_points_built VALUES (?, ?)", (league_id, sig))
    return len(totals)


def player_seasons(conn: sqlite3.Connection, league_id: int, player_id: int) -> list[dict]:
    return [{"season": r["season"], "games": r["games"], "points": r["points"],
             "avg": round(r["points"] / r["games"], 2) if r["games"] else 0.0}
            for r in conn.execute("SELECT season, games, points FROM player_season_points WHERE league_id = ? AND player_id = ? ORDER BY season DESC",
                                  (league_id, player_id))]


async def run_history(db_path, get_service, interval: float = 6 * 3600, retry: float = 300) -> None:
    """Forever: fill in any missing past weeks, newest season first (the first run fetches 2011 on, about 15 minutes), then check again later
    (a season that just ended gets added). A failure waits for the next round."""
    from ..db import connect
    while True:
        conn = connect(db_path)
        try:
            n = await backfill(conn, get_service(), progress=lambda s, w: log.info("stat history: %s week %s", s, w) if w == 1 else None)
            if n:
                log.info("stat history: %s week(s) added", n)
            wait = interval
        except Exception as e:                                          # offline or ESPN hiccup: try again in a few minutes
            log.warning("stat history paused (retrying in %d min): %s", retry // 60, e)
            wait = retry
        finally:
            conn.close()
        await asyncio.sleep(wait)
