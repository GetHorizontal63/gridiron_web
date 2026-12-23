"""Fantasy points play by play: each rostered player's points placed on the play (ESPN game center) that earned them.

Every live tick (every 15 seconds at game time) the week's games whose play-by-play moved are re-read: each play's
stat changes (gamedata/timeline.py, reconciled with the box score) are run through the league's scoring rules, and the
change in each player's game total is saved against that play (fantasy_play_points), with the play itself in nfl_plays
(quarter, clock, wall clock, score, text). D/ST and head coaches are scored from their team's line after each play, so
points allowed moves as the opponent scores.

`timeline()` turns that into a matchup's score over time: both sides' starters, every scoring change in order of when
it happened, across all their NFL games, which is what win-probability charts are built from.
"""

from __future__ import annotations

import sqlite3

from ..matchups import service as matchups
from ..rosters.scoring import NON_STARTING, lineup_for_week
from ..scoring import engine
from ..scoring import service as scoring_rules

_DST_BASE, _HC_BASE = 16000, 14000
_seen: dict[tuple[int, str], tuple] = {}         # (league, game) -> signature of what was last recorded


def week_entries(conn: sqlite3.Connection, league_id: int, week: int) -> dict[int, dict]:
    """Every player in a lineup this week (starters and bench), by player id."""
    out = {}
    for m in matchups.week_matchups(conn, league_id, week):
        for side in ("home", "away"):
            for e in lineup_for_week(conn, league_id, m[side]["team_id"], week):
                out[e["player_id"]] = e
    return out


def _points(pid: int, position: str | None, cum: dict, team_state: dict, rules: dict) -> float | None:
    if position == "D/ST":
        t = team_state.get(str(-pid - _DST_BASE))
        return engine.dst_points(t, rules)[0] if t is not None else None
    if position == "HC":
        t = team_state.get(str(-pid - _HC_BASE))
        return engine.coach_points(t, rules)[0] if t is not None else None
    line = cum.get(str(pid))
    return engine.player_points(line, rules)[0] if line is not None else None


def record_game(conn: sqlite3.Connection, league_id: int, week: int, box, entries: dict[int, dict], rules: dict) -> int:
    """Save a game's plays and each rostered player's points play by play (replacing what was saved for it).
    Returns how many point changes were saved."""
    plays = box.timeline
    gid = str(box.game.id)
    if not plays:
        return 0
    conn.executemany("""INSERT INTO nfl_plays (game_id, play_id, seq, period, clock, wallclock, type, text, home_score, away_score, scoring)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (game_id, play_id) DO UPDATE SET seq = excluded.seq, period = excluded.period, clock = excluded.clock,
                            wallclock = excluded.wallclock, type = excluded.type, text = excluded.text,
                            home_score = excluded.home_score, away_score = excluded.away_score, scoring = excluded.scoring""",
                     [(gid, p["id"], p["seq"], p["period"], p["clock"], p["wallclock"], p["type"], p["text"], p["home_score"],
                       p["away_score"], int(p["scoring"])) for p in plays])
    teams = {box.game.home.team.id, box.game.away.team.id}
    in_game = {pid: e for pid, e in entries.items()
               if (e["position"] == "D/ST" and str(-pid - _DST_BASE) in teams) or (e["position"] == "HC" and str(-pid - _HC_BASE) in teams)
               or str(pid) in {pl for p in plays for pl in p["players"]}}
    cum: dict[str, dict[str, float]] = {}
    last: dict[int, float] = {}
    rows = []
    for p in plays:
        for pl, d in p["players"].items():
            line = cum.setdefault(pl, {})
            for k, v in d.items():
                line[k] = line.get(k, 0.0) + v
        touched = {int(pl) for pl in p["players"] if pl.lstrip("-").isdigit()}
        for pid, e in in_game.items():
            if e["position"] not in ("D/ST", "HC") and pid not in touched:
                continue
            pts = _points(pid, e["position"], cum, p["teams"], rules)
            if pts is None:
                continue
            pts = round(pts, 2)
            before = last.get(pid, 0.0)
            if abs(pts - before) > 1e-9 or (pid not in last and e["position"] in ("D/ST", "HC")):
                rows.append((league_id, week, gid, p["id"], p["seq"], pid, round(pts - before, 2), pts))
                last[pid] = pts
    conn.execute("DELETE FROM fantasy_play_points WHERE league_id = ? AND game_id = ?", (league_id, gid))
    conn.executemany("INSERT OR REPLACE INTO fantasy_play_points (league_id, week, game_id, play_id, seq, player_id, delta, total) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return len(rows)


async def record_week(conn: sqlite3.Connection, svc, league_id: int, season: int, week: int, games) -> int:
    """Record every started game of the week whose play-by-play (or the league's lineups/rules) changed since last time."""
    entries = week_entries(conn, league_id, week)
    if not entries:
        return 0
    rules = scoring_rules.rules_at(conn, league_id, week)
    lineup_sig = tuple(sorted((pid, e["position"]) for pid, e in entries.items()))
    rules_sig = tuple(sorted(rules.items()))
    n = 0
    for g in games:
        if g.status.state == "pre":
            continue
        box = (await svc.box_score(g.id)).data
        tl = box.timeline
        sig = (len(tl), tl[-1]["id"] if tl else None, tl[-1]["home_score"] if tl else None, tl[-1]["away_score"] if tl else None,
               box.game.status.completed, hash(lineup_sig), hash(rules_sig))
        if _seen.get((league_id, str(g.id))) == sig:
            continue
        conn.execute("BEGIN")
        try:
            n += record_game(conn, league_id, week, box, entries, rules)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        _seen[(league_id, str(g.id))] = sig
    return n


def timeline(conn: sqlite3.Connection, league_id: int, matchup_id: int) -> dict:
    """A matchup's score over time: each side's starters and every change to their total, in the order it happened."""
    m = conn.execute("SELECT id, week, home_team_id, away_team_id FROM matchups WHERE id = ? AND league_id = ?", (matchup_id, league_id)).fetchone()
    if m is None:
        from ..leagues.service import LeagueError
        raise LeagueError("matchup not found", 404)
    week = m["week"]
    out = {"matchup_id": m["id"], "week": week, "sides": {}}
    for side, tid in (("home", m["home_team_id"]), ("away", m["away_team_id"])):
        try:
            lineup = lineup_for_week(conn, league_id, tid, week)
        except Exception:
            lineup = []
        starters = [e for e in lineup if e["slot"] not in NON_STARTING]
        ids = [e["player_id"] for e in starters]
        events = []
        if ids:
            rows = conn.execute(f"""SELECT f.player_id, f.delta, f.total, f.game_id, f.play_id, p.seq, p.period, p.clock, p.wallclock, p.type, p.text
                                    FROM fantasy_play_points f JOIN nfl_plays p ON p.game_id = f.game_id AND p.play_id = f.play_id
                                    WHERE f.league_id = ? AND f.week = ? AND f.player_id IN ({','.join('?' * len(ids))})
                                    ORDER BY p.wallclock, f.game_id, p.seq""", (league_id, week, *ids)).fetchall()
            score = 0.0
            for r in rows:
                if not r["delta"]:
                    continue
                score = round(score + r["delta"], 2)
                events.append({**dict(r), "score": score})
        out["sides"][side] = {"team_id": tid, "starters": [{"player_id": e["player_id"], "name": e["name"], "position": e["position"],
                                                             "nfl_team": e["nfl_team"], "slot": e["slot"]} for e in starters],
                              "events": events, "score": events[-1]["score"] if events else 0.0}
    return out
