"""Per-player numbers for a roster screen: this week's opponent, fantasy points (this week, last week, season, average)
and last game's stat line. Points use the league's scoring rules for each week, and count for any player whatever slot
he was in, so a benched player's production shows too."""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime

from ..gamedata.service import AllProvidersFailed, GameDataService
from ..scoring import service as scoring_rules
from .scoring import score_entry
from .service import roster as team_roster



def _final_points(svc: GameDataService) -> dict[tuple[int, int, int], tuple[float, str, bool]]:
    """Points a player scored in a finished week never change (a week's rules are locked once it starts), so they are
    kept for the life of the app: {(league, week, player): (points, line, played)}. Held on the service instance."""
    return svc.__dict__.setdefault("_final_points", {})


def _n(d: dict, key: str) -> float:
    return float(d.get(key) or 0)


def stat_summary(position: str | None, line: dict | None) -> str:
    """A short, position-appropriate stat line for one game (empty when there is nothing worth showing)."""
    if not line:
        return ""
    i = lambda k: int(_n(line, k))
    parts: list[str] = []
    if position == "QB":
        parts = [f"{i('pass_cmp')}/{i('pass_att')}", f"{i('pass_yd')} yd", f"{i('pass_td')} TD"]
        if i("pass_int"):
            parts.append(f"{i('pass_int')} INT")
        if i("rush_yd") >= 15:
            parts.append(f"{i('rush_yd')} rush yd")
    elif position == "RB":
        parts = [f"{i('rush_att')} car", f"{i('rush_yd')} yd"]
        if i("rush_td"):
            parts.append(f"{i('rush_td')} TD")
        if i("rec"):
            parts.append(f"{i('rec')} rec {i('rec_yd')} yd")
        if i("rec_td"):
            parts.append(f"{i('rec_td')} rec TD")
    elif position in ("WR", "TE"):
        parts = [f"{i('rec')}/{i('rec_tgt')} tgt", f"{i('rec_yd')} yd"]
        if i("rec_td"):
            parts.append(f"{i('rec_td')} TD")
        if i("rush_yd"):
            parts.append(f"{i('rush_yd')} rush yd")
    elif position == "K":
        parts = [f"FG {i('fgm')}/{i('fga')}", f"XP {i('xpm')}/{i('xpa')}"]
    elif position == "P":
        parts = [f"{i('punts')} punts", f"{i('punt_yd')} yd"]
        if i("punt_in20"):
            parts.append(f"{i('punt_in20')} in 20")
    elif position == "D/ST":
        parts = [f"{i('sack')} sack"]
        for key, label in (("int", "INT"), ("fum_rec", "FR"), ("def_td", "TD")):
            if i(key):
                parts.append(f"{i(key)} {label}")
    return ", ".join(parts)


async def _week_points(conn: sqlite3.Connection, svc: GameDataService, league_id: int, week: int, season: int,
                       players: list[dict], final: bool) -> dict[int, tuple[float, str, bool]] | None:
    """{player id: (points, stat line, played)} for one week, or None if the game data is unavailable."""
    result: dict[int, tuple[float, str, bool]] = {}
    cache = _final_points(svc)
    todo = []
    for p in players:
        cached = cache.get((league_id, week, p["player_id"])) if final else None
        if cached:
            result[p["player_id"]] = cached
        else:
            todo.append(p)
    if todo:
        try:
            stats = await svc.week_stats(season, week)
        except AllProvidersFailed:
            return None
        rules = scoring_rules.rules_at(conn, league_id, week)
        for p in todo:
            pid, pos = p["player_id"], p["position"]
            pts, _ = score_entry(pid, pos, stats, rules)
            line = stats.players.get(str(pid))
            played = bool(line) or (pos in ("D/ST", "HC") and pts != 0)
            result[pid] = (round(pts, 2), stat_summary(pos, line), played)
            if final and stats.complete:
                cache[(league_id, week, pid)] = result[pid]
    return result


def _opponents(games) -> dict[str, dict]:
    """{nfl team abbr: {opp, home, kickoff, state}} from a week's scoreboard; teams on a bye are absent."""
    out: dict[str, dict] = {}
    for g in games:
        for me, other, home in ((g.home, g.away, True), (g.away, g.home, False)):
            out[me.team.abbr] = {"opp": other.team.abbr, "home": home, "kickoff": g.kickoff.isoformat(),
                                 "state": g.status.state, "detail": g.status.detail,
                                 "score": me.score, "opp_score": other.score,
                                 # who has the ball right now: "us", "them" or None (no live drive)
                                 "ball": None if g.status.state != "in" or not g.possession_team_id else
                                         "us" if str(g.possession_team_id) == me.team.id else "them",
                                 "red_zone": bool(g.red_zone) and g.status.state == "in"}
    return out


async def player_stats(conn: sqlite3.Connection, svc: GameDataService, league_id: int, team_id: int) -> dict:
    return await stats_for(conn, svc, league_id, [dict(p) for p in team_roster(conn, league_id, team_id)])


def players_by_id(conn: sqlite3.Connection, ids: list[int]) -> list[dict]:
    """The fields stats_for needs, for any players (free agents, waivers, other rosters)."""
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    return [dict(r) for r in conn.execute(
        f"SELECT id AS player_id, position, nfl_team FROM players WHERE id IN ({marks})", ids)]


async def stats_for(conn: sqlite3.Connection, svc: GameDataService, league_id: int, players: list[dict]) -> dict:
    """Opponent, points (this week, last week, season, average) and last game's line for each of `players`."""
    lg = conn.execute("SELECT season, current_week, finalized_week FROM leagues WHERE id = ?", (league_id,)).fetchone()
    week, season = lg["current_week"], lg["season"]

    partial = False
    try:
        matchups = _opponents((await svc.scoreboard(season, week)).data)
    except AllProvidersFailed:
        matchups, partial = {}, True

    weeks = list(range(1, week + 1))
    results = await asyncio.gather(*[
        _week_points(conn, svc, league_id, w, season, players, final=w <= lg["finalized_week"]) for w in weeks])
    by_week: dict[int, dict] = {}
    for w, r in zip(weeks, results):
        if r is None:
            partial = True
        else:
            by_week[w] = r

    out = {}
    for p in players:
        pid = p["player_id"]
        per = {w: r[pid] for w, r in by_week.items() if pid in r}
        this = per.get(week)
        past = {w: v for w, v in per.items() if w < week and v[2]}          # weeks he played, before this one
        played_all = {w: v for w, v in per.items() if v[2]}
        last_w = max(past) if past else None
        season_pts = round(sum(v[0] for v in played_all.values()), 2)
        games = len(played_all)
        m = matchups.get(p["nfl_team"]) if p["nfl_team"] else None
        out[str(pid)] = {
            "opp": None if not m else ("@" if not m["home"] else "vs ") + m["opp"],
            "opp_team": m["opp"] if m else None,
            # the NFL game's score so far, his team first (None before kickoff)
            "team_score": m["score"] if m and m["state"] != "pre" else None,
            "opp_score": m["opp_score"] if m and m["state"] != "pre" else None,
            "line": this[1] if this and m and m["state"] != "pre" else "",
            "bye": bool(matchups) and bool(p["nfl_team"]) and m is None,
            "kickoff": m["kickoff"] if m else None,
            "game_state": m["state"] if m else None,
            "game_detail": m["detail"] if m else None,
            "possession": m["ball"] if m else None,
            "red_zone": bool(m and m["ball"] and m["red_zone"]),
            "week_pts": this[0] if this and m and m["state"] != "pre" else None,
            "last_week": last_w,
            "last_pts": past[last_w][0] if last_w else None,
            "last_line": past[last_w][1] if last_w else "",
            "season_pts": season_pts if games else None,
            "games": games,
            "avg": round(season_pts / games, 1) if games else None,
        }
    return {"week": week, "partial": partial, "as_of": datetime.now().astimezone().isoformat(), "players": out}
