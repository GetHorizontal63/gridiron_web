"""Trade analysis: what each player in a trade is likely to score for the rest of the season, week by week.

There is no projection feed, so this is an estimate built from the league's own numbers, in the league's scoring:

  rate      points per game this season, blended with last season's average (worth RATE_PRIOR games), so two hot weeks
            don't make a star; a player with neither gets his position's typical starter rate
  matchup   for each remaining game, how that opponent has done against the player's position across the league this
            season and last (points allowed vs. the position average, shrunk toward even when there are few games),
            blended with the player's own history against that team when there is one (every season in the history)
  projected rate x matchup, 0 on a bye

Game logs come from the league history (league.db: every rostered player, every week, every season) plus this season's
weeks scored here. The schedule comes from the history too, or from the game-data feed when the history doesn't have it.
"""

from __future__ import annotations

import asyncio
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

from ..gamedata.service import AllProvidersFailed, GameDataService
from ..rosters.playerstats import _week_points

RATE_PRIOR = 3           # last season's average counts as this many games
DVP_PRIOR = 12           # league-wide matchup factor: player-games before the data outweighs "even"
OWN_PRIOR = 3            # the player's own games vs. an opponent before they outweigh the league-wide factor
FACTOR_RANGE = (0.6, 1.5)
POSITIONS = ("QB", "RB", "WR", "TE", "K", "P", "D/ST", "HC")

_history_cache: dict[str, tuple[float, dict]] = {}


# -- inputs ---------------------------------------------------------------------------------------------------------------------


def _history(path: Path | None) -> dict:
    """Everything needed from league.db, cached until the file changes:
    {"logs": [(season, week, player_id, position, points, team, opp)], "schedule": {season: {week: {team: (opp, home)}}}}"""
    if not path or not Path(path).exists():
        return {"logs": [], "schedule": {}}
    key, mtime = str(path), Path(path).stat().st_mtime
    hit = _history_cache.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA query_only = ON")
        schedule: dict = defaultdict(lambda: defaultdict(dict))
        for season, week, home, away in db.execute("SELECT season, week, home_team, away_team FROM nfl_games"):
            schedule[season][week][home] = (away, True)
            schedule[season][week][away] = (home, False)
        logs = []
        for season, week, pid, pos, slot, pts, team in db.execute(
                """SELECT r.season, r.week, rp.player_id, p.position, rp.slot_position, rp.actual_points, rp.pro_team
                   FROM fantasy_roster_players rp JOIN fantasy_rosters r USING (roster_id)
                   LEFT JOIN players p ON p.player_id = rp.player_id
                   WHERE rp.actual_points IS NOT NULL"""):
            pos = pos if pos in POSITIONS else slot if slot in POSITIONS else None
            opp = schedule.get(season, {}).get(week, {}).get(team)
            if pos and opp and pts:                                # no game (bye) or no points (didn't play): not a game
                logs.append((season, week, pid, pos, float(pts), team, opp[0]))
        # one row per player-week (a player can appear on two rosters in a trade week)
        seen, unique = set(), []
        for row in logs:
            if row[:3] not in seen:
                seen.add(row[:3])
                unique.append(row)
        out = {"logs": unique, "schedule": {s: {w: dict(t) for w, t in ws.items()} for s, ws in schedule.items()}}
    finally:
        db.close()
    _history_cache[key] = (mtime, out)
    return out


async def _schedule(svc: GameDataService, season: int, weeks: range, known: dict) -> dict[int, dict]:
    """{week: {team: (opp, home)}} for `weeks`: from the history when it has the week, else from the game-data feed."""
    out = {w: known[w] for w in weeks if w in known}
    missing = [w for w in weeks if w not in out]

    async def fetch(w):
        try:
            games = (await svc.scoreboard(season, w)).data
        except AllProvidersFailed:
            return w, None
        teams = {}
        for g in games:
            teams[g.home.team.abbr] = (g.away.team.abbr, True)
            teams[g.away.team.abbr] = (g.home.team.abbr, False)
        return w, teams

    for w, teams in await asyncio.gather(*[fetch(w) for w in missing]):
        if teams:
            out[w] = teams
    return out


def last_fantasy_week(conn: sqlite3.Connection, league_id: int, regular_weeks: int) -> int:
    """The league's final week: the last week any playoff game is played, else four weeks after the regular season."""
    weeks = [int(x) for (w,) in conn.execute("SELECT weeks FROM bracket_games WHERE league_id = ?", (league_id,))
             for x in re.findall(r"\d+", str(w or ""))]
    return max(weeks) if weeks else min(regular_weeks + 4, 18)


# -- the model ------------------------------------------------------------------------------------------------------------------------


def _clamp(x: float) -> float:
    return max(FACTOR_RANGE[0], min(FACTOR_RANGE[1], x))


def _dvp(logs: list[tuple], seasons: set[int]) -> tuple[dict, dict]:
    """League-wide: {(position, opponent): (factor, games)} and {position: average points per game}."""
    total, count = defaultdict(float), defaultdict(int)
    vs_total, vs_count = defaultdict(float), defaultdict(int)
    for season, _w, _p, pos, pts, _t, opp in logs:
        if season in seasons:
            total[pos] += pts; count[pos] += 1
            vs_total[(pos, opp)] += pts; vs_count[(pos, opp)] += 1
    avg = {pos: total[pos] / count[pos] for pos in count}
    factors = {}
    for key, n in vs_count.items():
        pos = key[0]
        if avg.get(pos):
            ratio = (vs_total[key] / n) / avg[pos]
            factors[key] = (_clamp((n * ratio + DVP_PRIOR) / (n + DVP_PRIOR)), n)
    return factors, avg


async def analyze(conn: sqlite3.Connection, svc: GameDataService, history_path: Path | None, league_id: int,
                  player_ids: list[int]) -> dict:
    lg = conn.execute("SELECT season, current_week, finalized_week, regular_season_weeks FROM leagues WHERE id = ?", (league_id,)).fetchone()
    season, reg_weeks = lg["season"], lg["regular_season_weeks"]
    start = max(lg["finalized_week"] + 1, 1)
    last = max(last_fantasy_week(conn, league_id, reg_weeks), start)
    hist = _history(history_path)
    schedule = await _schedule(svc, season, range(1, last + 1), hist["schedule"].get(season, {}))

    players = {r["id"]: dict(r) for r in conn.execute(
        "SELECT id, name, position, nfl_team, injury_status FROM players WHERE id IN (%s)" % ",".join("?" * len(player_ids)), player_ids)}

    # this season, from the game data (any player, whatever roster he was on), in this league's scoring
    played = range(1, start)
    weekly = await asyncio.gather(*[_week_points(conn, svc, league_id, w, season, [{"player_id": p["id"], "position": p["position"]}
                                                                                   for p in players.values()], final=True) for w in played])
    this_season: dict[int, list[tuple[int, float, str]]] = defaultdict(list)
    for w, result in zip(played, weekly):
        for pid, (pts, _line, did_play) in (result or {}).items():
            team = players[pid]["nfl_team"]
            opp = schedule.get(w, {}).get(team)
            if did_play and opp:
                this_season[pid].append((w, pts, opp[0]))

    # league-wide logs: the history, plus this season's weeks scored here that the history doesn't have yet
    logs = list(hist["logs"])
    have = {(s, w) for s, w, *_ in logs}
    for r in conn.execute(
            """SELECT k.week, k.player_id, k.points, p.position, p.nfl_team FROM player_week_points k JOIN players p ON p.id = k.player_id
               WHERE k.league_id = ? AND k.final = 1""", (league_id,)):
        opp = schedule.get(r["week"], {}).get(r["nfl_team"])
        if (season, r["week"]) not in have and opp and r["points"] and r["position"] in POSITIONS:
            logs.append((season, r["week"], r["player_id"], r["position"], float(r["points"]), r["nfl_team"], opp[0]))
    position = {r["id"]: r["position"] for r in conn.execute("SELECT id, position FROM players WHERE position IS NOT NULL")}
    logs = [(s, w, pid, position.get(pid, pos), pts, t, opp) for s, w, pid, pos, pts, t, opp in logs]
    dvp, pos_avg = _dvp(logs, {season, season - 1})

    career: dict[int, list[tuple[int, float, str]]] = defaultdict(list)
    last_season: dict[int, list[float]] = defaultdict(list)
    for s, w, pid, _pos, pts, _t, opp in logs:
        if pid in players:
            if s != season:
                career[pid].append((s, pts, opp))
            if s == season - 1:
                last_season[pid].append(pts)

    out_players = []
    for pid in player_ids:
        p = players.get(pid)
        if not p:
            continue
        pos = p["position"]
        now = this_season.get(pid, [])
        g, tot = len(now), sum(x[1] for x in now)
        prev = last_season.get(pid, [])
        prev_avg = sum(prev) / len(prev) if prev else None
        base = pos_avg.get(pos, 0.0)
        if g and prev_avg is not None:
            rate = (tot + RATE_PRIOR * prev_avg) / (g + RATE_PRIOR)
        elif g:
            rate = (tot + RATE_PRIOR * base) / (g + RATE_PRIOR) if g < 3 else tot / g
        else:
            rate = prev_avg if prev_avg is not None else base
        all_games = [(s, pts, opp) for s, pts, opp in career.get(pid, [])] + [(season, pts, opp) for _w, pts, opp in now]
        own_avg = sum(x[1] for x in all_games) / len(all_games) if all_games else None
        weeks = []
        for w in range(start, last + 1):
            m = schedule.get(w, {}).get(p["nfl_team"])
            if not m:
                weeks.append({"week": w, "bye": True, "proj": 0.0, "playoffs": w > reg_weeks})
                continue
            opp, home = m
            league_f, league_n = dvp.get((pos, opp), (1.0, 0))
            vs = [x[1] for x in all_games if x[2] == opp]
            factor, source = league_f, "league"
            if vs and own_avg:
                own = _clamp((sum(vs) / len(vs)) / own_avg)
                factor = _clamp((len(vs) * own + OWN_PRIOR * league_f) / (len(vs) + OWN_PRIOR))
                source = "player"
            weeks.append({"week": w, "opp": opp, "home": home, "proj": round(rate * factor, 1), "factor": round(factor, 3),
                          "source": source, "league_factor": round(league_f, 3), "league_games": league_n,
                          "vs_games": len(vs), "vs_avg": round(sum(vs) / len(vs), 1) if vs else None, "playoffs": w > reg_weeks})
        regular = sum(x["proj"] for x in weeks if not x["playoffs"])
        playoffs = sum(x["proj"] for x in weeks if x["playoffs"])
        out_players.append({
            "player_id": pid, "name": p["name"], "position": pos, "nfl_team": p["nfl_team"], "injury_status": p["injury_status"],
            "season": {"games": g, "points": round(tot, 1), "avg": round(tot / g, 1) if g else None},
            "last_season_avg": round(prev_avg, 1) if prev_avg is not None else None,
            "rate": round(rate, 1), "weeks": weeks,
            "rest_of_season": round(regular + playoffs, 1), "regular": round(regular, 1), "playoffs": round(playoffs, 1)})
    return {"season": season, "from_week": start, "last_week": last, "regular_season_weeks": reg_weeks, "players": out_players}
