"""Keeps each league's week state in step with the NFL: lock a week when its first game kicks off,
freeze its lineups when its last game ends, and refresh roster injury statuses.

`sync_leagues` is what the background loop calls; it is safe to call as often as you like (every step is
idempotent) and it never raises for a single league's failure, so one bad league can't stall the rest.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import datetime, timezone

from ..leagues.teamplayers import ensure_team_players
from ..db import connect
from ..gamedata.service import AllProvidersFailed, GameDataService
from ..transactions import trades as trade_rules, waivers as waiver_rules
from ..brackets.service import ensure_brackets, refresh as refresh_brackets
from ..matchups.service import record_week_scores, weeks_missing_scores
from .service import LAST_WEEK, finalize_week, lock_week, locked_teams, normalize_status
from ..notifications.alerts import health_changes, standings_update

log = logging.getLogger("rosters.lifecycle")
_REGISTRY_POSITIONS = {"QB", "RB", "WR", "TE", "K", "P"}  # from the Sleeper registry; D/ST and HC come from teamplayers


async def advance_league(conn: sqlite3.Connection, svc: GameDataService, league: sqlite3.Row, now: datetime) -> list[str]:
    """Move one league forward as far as the NFL schedule allows. Returns what it did."""
    did: list[str] = []
    for _ in range(LAST_WEEK):  # catch up several finished weeks if we were offline
        week = conn.execute("SELECT current_week, status FROM leagues WHERE id = ?", (league["id"],)).fetchone()
        if week is None or week["status"] != "in_season":
            break
        w = week["current_week"]
        games = (await svc.scoreboard(league["season"], w)).data
        if not games:
            break
        if any(g.status.state != "pre" or g.kickoff <= now for g in games) and lock_week(conn, league["id"], w):
            did.append(f"locked week {w}")
        if all(g.status.completed for g in games):
            # Fetch the stats BEFORE finalizing: if game data is down we retry next tick instead of freezing a
            # week whose matchup scores we then cannot compute.
            stats = await svc.week_stats(league["season"], w)
            if finalize_week(conn, league["id"], w):
                did.append(f"finalized week {w}")
                record_week_scores(conn, league["id"], w, stats)
                with conn:                                     # each manager: where they stand, who leads their division
                    standings_update(conn, league["id"], w)
                continue
        break
    return did


def refresh_injuries(conn: sqlite3.Connection, injuries: list) -> int:
    """Set every rostered real player's injury status from the injury report (absent = healthy)."""
    reported = {int(i.player_id): normalize_status(i.status) for i in injuries if str(i.player_id).lstrip("-").isdigit()}
    rostered = [r["player_id"] for r in conn.execute("SELECT DISTINCT player_id FROM roster_entries WHERE player_id > 0")]
    before = {r["id"]: r["injury_status"] for r in conn.execute(
        "SELECT id, injury_status FROM players WHERE id IN (SELECT player_id FROM roster_entries WHERE player_id > 0)")}
    changes = {}
    with conn:
        for pid in rostered:
            new = reported.get(pid, "ACTIVE")
            conn.execute("UPDATE players SET injury_status = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                         "WHERE id = ?", (new, pid))
            changes[pid] = (before.get(pid), new)
        health_changes(conn, changes)          # an upgrade or downgrade: the manager who has him hears about it
    return len(rostered)


_last_registry: dict = {}  # db path -> the registry fetch we last applied, so the big upsert runs once per refresh


def merge_registry(registry: list, rosters: list | None) -> list:
    """The player pool: ESPN's team rosters say who is on which team at which position (Sleeper's list has no ESPN id for
    most current players, and no punters); Sleeper adds draft rank and injury status. A registry player on no team's
    roster is a free agent. Without the rosters (ESPN down), the registry alone, as before."""
    if not rosters:
        return registry
    from ..gamedata.models import Player
    import re
    key = lambda name, pos: (re.sub(r"[^a-z]", "", re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", (name or "").lower())), pos)
    extra = {str(p.id): p for p in registry if str(p.id).isdigit()}
    # registry players Sleeper has no ESPN id for: matched by name and position, when that names exactly one player
    by_name: dict = {}
    for p in registry:
        if not str(p.id).isdigit():
            by_name.setdefault(key(p.name, p.position), []).append(p)
    out, seen = [], set()
    for r in rosters:
        s = extra.get(str(r.id))
        if s is None and len(cand := by_name.get(key(r.name, r.position), [])) == 1:
            s = cand[0]
        out.append(Player(id=str(r.id), sleeper_id=s.sleeper_id if s else None, name=r.name, position=r.position,
                          team_abbr=r.team_abbr, status=r.status, injury_status=s.injury_status if s else None,
                          rank=s.rank if s else None))
        seen.add(str(r.id))
    for pid, s in extra.items():
        if pid not in seen:
            out.append(s.model_copy(update={"team_abbr": None}))
    return out


def upsert_registry(conn: sqlite3.Connection, registry: list) -> int:
    """Keep the whole player pool current: add players we've never seen (rookies), and refresh everyone's position,
    NFL team and status. The registry is ~12k rows and only changes a few times a day."""
    rows = [(int(p.id), p.name, p.position, p.team_abbr, p.status, getattr(p, "rank", None)) for p in registry
            if str(p.id).isdigit() and p.position in _REGISTRY_POSITIONS and p.name]
    conn.executemany(
        """INSERT INTO players (id, name, position, nfl_team, status, adp_rank) VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET position = excluded.position, nfl_team = excluded.nfl_team,
             status = excluded.status, adp_rank = excluded.adp_rank
           WHERE position IS NOT excluded.position OR nfl_team IS NOT excluded.nfl_team
             OR status IS NOT excluded.status OR adp_rank IS NOT excluded.adp_rank""", rows)
    return len(rows)


def process_transactions(conn: sqlite3.Connection, league_id: int, season: int, now: datetime, svc_locks: dict | None) -> list[str]:
    """Run due waiver claims and accepted trades. `svc_locks` is None when the schedule is unavailable: then nothing is
    processed (claims and trades simply wait for the next tick)."""
    if svc_locks is None:
        return []
    did = []
    w = waiver_rules.process_waivers(conn, league_id, now, svc_locks)
    if w["won"] or w["failed"]:
        did.append(f"waivers: {w['won']} won, {w['failed']} failed")
    t = trade_rules.process_trades(conn, league_id, now, svc_locks)
    if t["executed"] or t["failed"]:
        did.append(f"trades: {t['executed']} executed, {t['failed']} failed")
    return did


def refresh_players(conn: sqlite3.Connection, registry: list) -> int:
    """Correct rostered players' position and NFL team from the player registry. Returns rows changed."""
    by_id = {int(p.id): p for p in registry if str(p.id).isdigit()}
    changed = 0
    for row in conn.execute(
        "SELECT p.id, p.position, p.nfl_team FROM players p WHERE p.id IN (SELECT player_id FROM roster_entries)"
    ).fetchall():
        reg = by_id.get(row["id"])
        if reg is None or reg.position not in _REGISTRY_POSITIONS:
            continue
        team = reg.team_abbr or row["nfl_team"]
        if (reg.position, team) != (row["position"], row["nfl_team"]):
            conn.execute("UPDATE players SET position = ?, nfl_team = ?, "
                         "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?", (reg.position, team, row["id"]))
            changed += 1
    return changed


async def sync_leagues(db_path, svc: GameDataService, now: datetime | None = None) -> dict[int, list[str]]:
    now = now or datetime.now(timezone.utc)
    conn = connect(db_path)
    done: dict[int, list[str]] = {}
    try:
        try:
            refresh_injuries(conn, (await svc.injuries()).data)
        except AllProvidersFailed:
            log.warning("injury report unavailable; keeping last known statuses")
        try:
            fetched = await svc.players()
            try:
                rosters = await svc.rosters()
            except AllProvidersFailed:
                rosters = None
                log.warning("NFL team rosters unavailable; player teams come from the registry alone")
            pool = merge_registry(fetched.data, rosters.data if rosters else None)
            refresh_players(conn, pool)
            stamp = (fetched.fetched_at, rosters.fetched_at if rosters else None)
            if _last_registry.get(str(db_path)) != stamp:
                with conn:
                    upsert_registry(conn, pool)
                    ensure_team_players(conn)
                _last_registry[str(db_path)] = stamp
        except AllProvidersFailed:
            log.warning("player registry unavailable; keeping last known positions")
        for league in conn.execute("SELECT id, season FROM leagues WHERE status = 'in_season'").fetchall():
            try:
                did = await advance_league(conn, svc, league, now)
                for week in weeks_missing_scores(conn, league["id"]):  # e.g. a crash between finalize and scoring
                    record_week_scores(conn, league["id"], week, await svc.week_stats(league["season"], week))
                    did.append(f"recorded week {week} scores")
                if ensure_brackets(conn, league["id"]):         # the regular season just ended: lay out the playoffs
                    did.append("built the playoff brackets")
                if did and refresh_brackets(conn, league["id"]):
                    did.append("updated brackets")
                current = conn.execute("SELECT current_week FROM leagues WHERE id = ?", (league["id"],)).fetchone()["current_week"]
                try:
                    locks = locked_teams((await svc.scoreboard(league["season"], current)).data)
                except AllProvidersFailed:
                    locks = None
                did += process_transactions(conn, league["id"], league["season"], now, locks)
                if did:
                    done[league["id"]] = did
            except AllProvidersFailed:
                log.warning("game data unavailable; league %s not advanced", league["id"])
            except Exception:
                log.exception("advancing league %s failed", league["id"])
    finally:
        conn.close()
    return done


async def run_lifecycle(db_path, svc: GameDataService, interval: float) -> None:
    while True:
        try:
            for league_id, did in (await sync_leagues(db_path, svc)).items():
                log.info("league %s: %s", league_id, ", ".join(did))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("lifecycle tick failed; will retry")
        await asyncio.sleep(interval)
