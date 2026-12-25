"""A week's NFL games grouped into windows (TNF, 1300, 1630, SNF, MNF, ...) and placed on game time.

Win-probability charts run on game time rather than the wall clock: every window is one 60-minute block (four
15-minute quarters), the windows in kickoff order. A scoring play sits at its window's start plus the minutes played in
its game when it happened (from its quarter and clock), so the chart reads TNF Q1 ... MNF Q4 with no dead hours between.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
GAP = timedelta(minutes=150)        # a kickoff this long after a window's first one starts a new window
BLOCK = 60                          # game minutes per window
_DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
_NIGHT = {3: "TNF", 6: "SNF", 0: "MNF"}


def game_minute(period: int | None, clock: str | None) -> float:
    """Minutes played in a game at (quarter, clock remaining in it): 0 to 60; overtime counts as the end of the 4th."""
    p = int(period or 0)
    if p <= 0:
        return 0.0
    if p > 4:
        return float(BLOCK)
    left = 15.0
    if clock and ":" in clock:
        m, _, s = clock.partition(":")
        try:
            left = min(15.0, int(m) + float(s) / 60)
        except ValueError:
            pass
    elif clock:
        try:
            left = min(15.0, float(clock) / 60)       # a bare number of seconds
        except ValueError:
            pass
    return round(min(BLOCK, (p - 1) * 15 + (15 - left)), 2)


def _label(kicks: list[datetime]) -> str:
    first = kicks[0].astimezone(ET)
    if first.hour >= 19 and first.weekday() in _NIGHT:
        return _NIGHT[first.weekday()]
    # the window's usual kickoff, to the half hour (13:00, 16:05 and 16:25 read 1300, 1600, 1630)
    common = Counter(k.astimezone(ET).replace(second=0, microsecond=0) for k in kicks).most_common(1)[0][0]
    mins = round((common.hour * 60 + common.minute) / 30) * 30
    hhmm = f"{mins // 60:02d}{mins % 60:02d}"
    return hhmm if first.weekday() == 6 else f"{_DAYS[first.weekday()]} {hhmm}"


def windows(games: list) -> list[dict]:
    """[{label, start, game_ids}] in kickoff order, for scoreboard games (gamedata.models.Game)."""
    out: list[dict] = []
    for g in sorted(games, key=lambda g: g.kickoff):
        if not out or g.kickoff - out[-1]["_first"] > GAP:
            out.append({"_first": g.kickoff, "_kicks": [], "game_ids": []})
        out[-1]["_kicks"].append(g.kickoff)
        out[-1]["game_ids"].append(g.id)
    return [{"label": _label(w["_kicks"]), "start": w["_first"].isoformat(), "game_ids": w["game_ids"]} for w in out]


def annotate(timeline: dict, games: list, proj: dict[int, float | None]) -> dict:
    """Add game time to a matchup timeline (matchups/router.py): the week's windows, each NFL game's window and
    progress, each starter's game and projection, and each scoring change's place on the game-time axis (x)."""
    wins = windows(games)
    where = {gid: i for i, w in enumerate(wins) for gid in w["game_ids"]}
    by_team, info = {}, {}
    for g in games:
        state = g.status.state
        info[g.id] = {"id": g.id, "window": where.get(g.id), "state": state, "home": g.home.team.abbr, "away": g.away.team.abbr,
                      "minute": 0.0 if state == "pre" else float(BLOCK) if state == "post" else game_minute(g.status.period, g.status.clock)}
        by_team[g.home.team.abbr] = by_team[g.away.team.abbr] = g.id
    timeline["windows"] = [{"label": w["label"], "start": w["start"]} for w in wins]
    timeline["games"] = list(info.values())
    timeline["block"] = BLOCK
    for side in timeline["sides"].values():
        for p in side["starters"]:
            gid = by_team.get(p.get("nfl_team") or "")
            p["game_id"], p["proj"] = gid, proj.get(p["player_id"])
        for e in side["events"]:
            w = where.get(str(e.get("game_id")))
            e["x"] = None if w is None else round(w * BLOCK + game_minute(e.get("period"), e.get("clock")), 2)
    return timeline
