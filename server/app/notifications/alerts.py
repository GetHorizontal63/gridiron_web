"""League alerts that aren't a reply to someone's action: scheduled score updates, the weekly standings and player
health changes. Each one is written as an ordinary notification (service.notify_*), which the site's bell and the phone
app pick up.

Score updates go out at fixed Eastern times: Thursday, Friday, Saturday and Monday at 7:00 and 11:00 pm, and Sunday at
11:00 am, 1:00, 4:15, 7:30 and 11:45 pm. A slot is sent once per league (alert_runs), within SLOT_GRACE of its time,
so a server that was down at that moment doesn't send a stale update hours later.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..db import connect
from ..gamedata.service import AllProvidersFailed, GameDataService
from .service import notify_teams

ET = ZoneInfo("America/New_York")
# weekday (Monday = 0) -> (hour, minute) Eastern
SCORE_SLOTS = {0: [(19, 0), (23, 0)], 3: [(19, 0), (23, 0)], 4: [(19, 0), (23, 0)], 5: [(19, 0), (23, 0)],
               6: [(11, 0), (13, 0), (16, 15), (19, 30), (23, 45)]}
SLOT_GRACE = timedelta(minutes=30)
STATUS_WORDS = {"ACTIVE": "Healthy", "QUESTIONABLE": "Questionable", "DOUBTFUL": "Doubtful", "OUT": "Out",
                "INJURY_RESERVE": "Injured reserve", "IR": "Injured reserve", "SUSPENSION": "Suspended", "PUP": "PUP"}
log = logging.getLogger("alerts")


def _one(x) -> str:
    return f"{float(x or 0):.1f}"


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def due_slot(now: datetime) -> str | None:
    """The score-update slot `now` falls in (its key), or None."""
    et = now.astimezone(ET)
    for h, m in SCORE_SLOTS.get(et.weekday(), []):
        at = et.replace(hour=h, minute=m, second=0, microsecond=0)
        if at <= et < at + SLOT_GRACE:
            return "scores:" + at.strftime("%Y-%m-%dT%H:%M")
    return None


def claim(conn: sqlite3.Connection, league_id: int, key: str) -> bool:
    """True the first time a league's alert `key` is claimed (then never again)."""
    return conn.execute("INSERT OR IGNORE INTO alert_runs (league_id, key) VALUES (?, ?)", (league_id, key)).rowcount == 1


# -- score updates ------------------------------------------------------------------------------------------------------------------


def score_update(conn: sqlite3.Connection, league_id: int, week: int, matchups: list[dict]) -> int:
    """Each manager's matchup score for the week (matchups as matchups.service.week_matchups, live scores applied)."""
    sent = 0
    link = f"/pages/my-team.html#/matchup?week={week}"
    for m in matchups:
        h, a = m["home"], m["away"]
        for me, them in ((h, a), (a, h)):
            mine, theirs = float(me["score"] or 0), float(them["score"] or 0)
            state = "leading" if mine > theirs else "trailing" if mine < theirs else "tied with"
            sent += notify_teams(conn, league_id, [me["team_id"]], "score_update", f"Week {week}: {_one(mine)} - {_one(theirs)}",
                                 f"{me['name']} is {state} {them['name']}", link)
    return sent


async def send_score_updates(db_path, svc: GameDataService, now: datetime) -> int:
    key = due_slot(now)
    if not key:
        return 0
    from ..matchups import service as mu

    def leagues():
        conn = connect(db_path)
        try:
            return [dict(r) for r in conn.execute(
                "SELECT id, season, current_week, finalized_week FROM leagues WHERE status = 'in_season'")]
        finally:
            conn.close()

    sent = 0
    for lg in await asyncio.to_thread(leagues):
        week = lg["current_week"]
        try:
            stats = await svc.week_stats(lg["season"], week) if week > lg["finalized_week"] else None
        except AllProvidersFailed:
            continue                                            # try again next tick, still inside the slot

        def write(lg=lg, week=week, stats=stats):
            conn = connect(db_path)
            try:
                with conn:
                    if not claim(conn, lg["id"], key):
                        return 0
                    games = [m for m in mu.week_matchups(conn, lg["id"], week)]
                    if not games:
                        return 0
                    if stats is not None:
                        mu.apply_live_scores(conn, lg["id"], games, stats)
                    return score_update(conn, lg["id"], week, games)
            finally:
                conn.close()
        sent += await asyncio.to_thread(write)
    return sent


async def run_alerts(db_path, svc_getter, clock, interval: float = 30.0) -> None:
    while True:
        try:
            n = await send_score_updates(db_path, svc_getter(), clock())
            if n:
                log.info("sent %s score updates", n)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("alerts tick failed; will retry")
        await asyncio.sleep(interval)


# -- the weekly standings ----------------------------------------------------------------------------------------------------------


def standings_update(conn: sqlite3.Connection, league_id: int, week: int) -> int:
    """After a week is final: each manager's place in their division and who leads it."""
    from ..matchups.service import standings
    if not claim(conn, league_id, f"standings:{week}"):
        return 0
    st = standings(conn, league_id)
    sent = 0
    link = "/pages/members/standings.html?league=%d" % league_id
    rec = lambda t: f"{t['wins']}-{t['losses']}" + (f"-{t['ties']}" if t.get("ties") else "")
    for d in st["divisions"]:
        rows = d["teams"]
        if not rows:
            continue
        top = rows[0]
        div = d["name"] or "the league"
        for t in rows:
            first = t is top
            body = (f"You lead {div} at {rec(t)}" if first else
                    f"You're {_ordinal(t['rank'])} in {div} at {rec(t)}. First: {top['name']} ({rec(top)})")
            sent += notify_teams(conn, league_id, [t["team_id"]], "standings", f"Week {week} standings", body, link)
    return sent


# -- player health ------------------------------------------------------------------------------------------------------------------


def health_changes(conn: sqlite3.Connection, changes: dict[int, tuple[str | None, str]]) -> int:
    """Tell each manager who has the player: {player_id: (old status, new status)}. A first reading (old None) isn't a change."""
    changes = {pid: (a, b) for pid, (a, b) in changes.items() if a is not None and a != b}
    if not changes:
        return 0
    sent = 0
    rows = conn.execute(
        """SELECT DISTINCT re.league_id, re.team_id, p.id, p.name, p.position FROM roster_entries re
           JOIN players p ON p.id = re.player_id JOIN leagues l ON l.id = re.league_id
           WHERE l.status != 'complete' AND re.player_id IN (%s)""" % ",".join("?" * len(changes)), tuple(changes)).fetchall()
    for r in rows:
        old, new = changes[r["id"]]
        word = lambda s: STATUS_WORDS.get(s, s.replace("_", " ").title())
        title = f"{r['name']}: {word(new)}" if new != "ACTIVE" else f"{r['name']} is healthy again"
        sent += notify_teams(conn, r["league_id"], [r["team_id"]], "injury", title, f"{r['position']} · was {word(old)}",
                             f"/pages/my-team.html#/roster")
    return sent
