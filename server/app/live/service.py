"""Live scoring: rescore every in-season league's current week from the latest game data, save each player's
points, and push only what changed to every open page and app.

The loop runs every LIVE_INTERVAL (15) seconds at game time (a game in progress, or one about to kick off) and once a
minute otherwise. Each tick:
  1. reads the week's stat lines (cached per game; only live games are re-fetched from ESPN),
  2. scores every team in that week's matchups, player by player,
  3. saves the points (player_week_points) so history, stats and box scores include the week as it happens,
     and every free agent's points (free_agent_week_points) so the whole player pool has a scoring history,
  4. records each matchup's totals when they moved (live_score_log), and every rostered player's points play by play,
     placed on the ESPN game-center play that earned them (fantasy_play_points + nfl_plays: quarter, clock, wall clock),
  5. compares with the last tick and publishes the differences: "scores" (matchup totals and changed players)
     and "games" (NFL game scores, quarter and clock).
A page that connects gets the whole current picture first ("snapshot"), then the changes.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from ..db import connect
from ..gamedata.service import AllProvidersFailed, GameDataService
from ..matchups import service as matchups
from . import plays as play_points
from ..rosters.scoring import score_entry, team_week_score
from ..scoring import service as scoring_rules

log = logging.getLogger("live")
IDLE_INTERVAL = 60.0          # seconds between checks when no NFL game is in progress
LIVE_INTERVAL = 15.0          # seconds between ticks (each one scored and written) at game time


class Broadcaster:
    """Per-league fan-out to connected pages. Keeps the latest full picture so newcomers start complete."""

    def __init__(self, keepalive: float = 15.0, max_stream_seconds: float | None = None):
        self.keepalive = keepalive
        self.max_stream_seconds = max_stream_seconds   # None in production; tests end streams after a moment
        self._subs: dict[int, set[asyncio.Queue]] = {}
        self.state: dict[int, dict] = {}          # league_id -> {"week", "final", "matchups", "players", "games"}

    def subscribe(self, league_id: int) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._subs.setdefault(league_id, set()).add(q)
        return q

    def unsubscribe(self, league_id: int, q: asyncio.Queue) -> None:
        self._subs.get(league_id, set()).discard(q)

    def listeners(self, league_id: int) -> int:
        return len(self._subs.get(league_id, ()))

    def publish(self, league_id: int, event: str, data: dict) -> None:
        for q in list(self._subs.get(league_id, ())):
            try:
                q.put_nowait((event, data))
            except asyncio.QueueFull:             # a stalled client: it resyncs from the snapshot when it reconnects
                pass

    def snapshot(self, league_id: int) -> dict | None:
        s = self.state.get(league_id)
        if not s:
            return None
        return {"week": s["week"], "final": s["final"], "matchups": s["matchups"],
                "players": list(s["players"].values()), "games": list(s["games"].values())}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _game_line(g) -> dict:
    return {"id": g.id, "state": g.status.state, "detail": g.status.detail, "completed": g.status.completed,
            "home": g.home.team.abbr, "away": g.away.team.abbr, "home_score": g.home.score, "away_score": g.away.score,
            "possession": (g.home.team.abbr if str(g.possession_team_id) == g.home.team.id else g.away.team.abbr
                           if str(g.possession_team_id) == g.away.team.id else None) if g.status.state == "in" else None,
            "red_zone": bool(g.red_zone) and g.status.state == "in"}


async def tick(db_path: Path | str, svc: GameDataService, hub: Broadcaster) -> int:
    """One pass over every in-season league. Returns how many leagues had changes."""
    changed_leagues = 0
    conn = connect(db_path)
    try:
        leagues = conn.execute(
            "SELECT id, season, current_week, finalized_week FROM leagues WHERE status = 'in_season'").fetchall()
        for lg in leagues:
            week = lg["current_week"]
            if not week or week <= (lg["finalized_week"] or 0):
                continue
            try:
                stats = await svc.week_stats(lg["season"], week)
                games = (await svc.scoreboard(lg["season"], week)).data
            except AllProvidersFailed:
                log.warning("league %s: game data unavailable; live scores paused", lg["id"])
                continue
            if _score_league(conn, hub, lg["id"], week, stats, games):
                changed_leagues += 1
            try:                                       # points play by play (win probability, score flow)
                await play_points.record_week(conn, svc, lg["id"], lg["season"], week, games)
            except Exception:
                log.exception("league %s: play-by-play not recorded this tick", lg["id"])
    finally:
        conn.close()
    return changed_leagues


def _score_league(conn, hub: Broadcaster, league_id: int, week: int, stats, games) -> bool:
    week_matchups = matchups.week_matchups(conn, league_id, week)
    if not week_matchups:
        return False
    teams = {m[side]["team_id"] for m in week_matchups for side in ("home", "away")}
    scored = {t: team_week_score(conn, league_id, t, week, stats) for t in teams}
    players, now = {}, _now()
    conn.execute("BEGIN")
    try:
        for t, s in scored.items():
            for e in s["starters"] + s["bench"]:
                pts = round(e["points"], 2)
                players[f"{t}:{e['player_id']}"] = {"team_id": t, "player_id": e["player_id"], "slot": e["slot"], "points": pts}
                conn.execute(
                    """INSERT INTO player_week_points (league_id, team_id, week, player_id, slot, points, final, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT (league_id, team_id, week, player_id)
                       DO UPDATE SET slot = excluded.slot, points = excluded.points, final = excluded.final,
                                     updated_at = excluded.updated_at""",
                    (league_id, t, week, e["player_id"], e["slot"], pts, int(stats.complete), now))
            # the scored lineup is the whole team for the week: a player traded or dropped since loses his row here
            kept = [e["player_id"] for e in s["starters"] + s["bench"]]
            conn.execute(f"DELETE FROM player_week_points WHERE league_id = ? AND team_id = ? AND week = ?"
                         f" AND player_id NOT IN ({','.join('?' * len(kept))})", (league_id, t, week, *kept))
        _score_free_agents(conn, league_id, week, stats, games, now)
        _record_totals(conn, league_id, week, week_matchups, scored, now)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    lines = [{"id": m["id"], "home": {"team_id": m["home"]["team_id"], "score": scored[m["home"]["team_id"]]["total"]},
              "away": {"team_id": m["away"]["team_id"], "score": scored[m["away"]["team_id"]]["total"]}} for m in week_matchups]
    game_lines = {g.id: _game_line(g) for g in games}

    before = hub.state.get(league_id)
    hub.state[league_id] = {"week": week, "final": stats.complete, "matchups": lines, "players": players, "games": game_lines}
    if before is None or before["week"] != week:
        hub.publish(league_id, "snapshot", hub.snapshot(league_id))
        return True
    changed_players = [p for k, p in players.items() if before["players"].get(k) != p]
    changed_lines = [m for m in lines if m not in before["matchups"]]
    changed_games = [g for k, g in game_lines.items() if before["games"].get(k) != g]
    if changed_players or changed_lines or before["final"] != stats.complete:
        hub.publish(league_id, "scores", {"week": week, "final": stats.complete, "matchups": changed_lines, "players": changed_players})
    if changed_games:
        hub.publish(league_id, "games", {"week": week, "games": changed_games})
    return bool(changed_players or changed_lines or changed_games)


def _record_totals(conn, league_id: int, week: int, week_matchups, scored, now: str) -> int:
    """A live_score_log row for each matchup whose totals differ from its last recorded ones."""
    rows = []
    for m in week_matchups:
        h, a = scored[m["home"]["team_id"]]["total"], scored[m["away"]["team_id"]]["total"]
        h, a = (None if h is None else round(h, 2)), (None if a is None else round(a, 2))
        last = conn.execute("SELECT home_score, away_score FROM live_score_log WHERE matchup_id = ? ORDER BY recorded_at DESC LIMIT 1",
                            (m["id"],)).fetchone()
        if last is None or (last["home_score"], last["away_score"]) != (h, a):
            rows.append((league_id, week, m["id"], now, h, a))
    conn.executemany("INSERT OR REPLACE INTO live_score_log (league_id, week, matchup_id, recorded_at, home_score, away_score) "
                     "VALUES (?, ?, ?, ?, ?, ?)", rows)
    return len(rows)


_DST_BASE, _HC_BASE = 16000, 14000      # ESPN ids: D/ST = -(16000 + team id), head coach = -(14000 + team id)
_FLEX = ("RB", "WR", "TE")


def _score_free_agents(conn, league_id: int, week: int, stats, games, now: str) -> int:
    """Score every free agent who played this week (at a position the league's lineup uses) into free_agent_week_points.
    The week's rows are rewritten each tick: a player picked up since the last tick leaves the pool."""
    slots = {r["slot"] for r in conn.execute("SELECT slot FROM roster_slots WHERE league_id = ? AND count > 0", (league_id,))}
    positions = (slots - {"BE", "IR", "FLEX"}) | (set(_FLEX) if "FLEX" in slots else set())
    rostered = {r[0] for r in conn.execute("SELECT player_id FROM roster_entries WHERE league_id = ?", (league_id,))}
    opp_abbr, opp_id = {}, {}                  # team abbreviation / ESPN team id -> the opponent's abbreviation
    for g in games:
        h, a = g.home.team, g.away.team
        opp_abbr[h.abbr], opp_abbr[a.abbr] = a.abbr, h.abbr
        opp_id[str(h.id)], opp_id[str(a.id)] = a.abbr, h.abbr
    ids = [int(k) for k in stats.players if k.lstrip("-").isdigit()]
    for tid in stats.teams:
        if str(tid).isdigit():
            ids += [-(_DST_BASE + int(tid)), -(_HC_BASE + int(tid))]
    rules = scoring_rules.rules_at(conn, league_id, week)
    rows = []
    for i in range(0, len(ids), 500):
        chunk = [x for x in ids[i:i + 500] if x not in rostered]
        if not chunk:
            continue
        for p in conn.execute(f"SELECT id, position, nfl_team FROM players WHERE id IN ({','.join('?' * len(chunk))})", chunk):
            if p["position"] not in positions:
                continue
            points, _ = score_entry(p["id"], p["position"], stats, rules)
            if p["position"] in ("D/ST", "HC"):
                opp = opp_id.get(str(-p["id"] - (_DST_BASE if p["position"] == "D/ST" else _HC_BASE)))
            else:
                opp = opp_abbr.get(p["nfl_team"])
            rows.append((league_id, week, p["id"], round(points, 2), opp, int(stats.complete), now))
    conn.execute("DELETE FROM free_agent_week_points WHERE league_id = ? AND week = ?", (league_id, week))
    conn.executemany("INSERT INTO free_agent_week_points VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    return len(rows)


async def run_live(db_path: Path | str, get_service: Callable[[], GameDataService], hub: Broadcaster,
                   interval: float = LIVE_INTERVAL) -> None:
    """Forever: tick (score, write, push) every `interval` seconds at game time, every IDLE_INTERVAL otherwise."""
    while True:
        svc = get_service()
        try:
            live = await svc.game_window()
            await tick(db_path, svc, hub)
        except asyncio.CancelledError:
            raise
        except Exception:
            live = False
            log.exception("live tick failed; will retry")
        await asyncio.sleep(interval if live else IDLE_INTERVAL)
