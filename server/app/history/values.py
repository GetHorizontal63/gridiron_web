"""Everything the website's player modal computes from league.db, built from the stat history with this league's
scoring and roster rules, so a Gridiron league's modal is the same one the website's roster pages show:

  player_week_points  every player's points each regular-season week, a projection and the opponent
  player_values       per season: points, games, position rank, VORP; projected points, rank and VORP
  player_week_roles   per week: who would have started, sat on a bench or been a free agent in this league
  season_stats        per season: the Vs The Field aggregates (js/player-field.js)

Projection: the player's average over his previous PROJ_GAMES regular-season games (none before his first game).
Starters each week: the top teams x slots at each position by projection, the FLEX slots to the best leftover
RB / WR / TE; rostered: the bench spots (teams x bench) shared out to QB / RB / WR / TE in proportion to their starters,
the next best by projection. VORP: points over the best non-starter at the position (the website's draft grades rule).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import defaultdict

from ..rosters.scoring import _DST_BASE, _HC_BASE
from ..rosters.service import flex_positions
from ..scoring import engine
from ..scoring import service as scoring_rules

PROJ_GAMES = 8
SLOT_POS = ("QB", "RB", "WR", "TE", "K", "P", "D/ST", "HC")
FLEX_POS = ("RB", "WR", "TE")
BENCH_POS = ("QB", "RB", "WR", "TE")
DEFAULT_SLOTS = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1, "D/ST": 1, "K": 1, "BE": 7}
SEASON_SUMS = ("pass_cmp", "pass_att", "pass_yds", "pass_td", "pass_int", "rush_att", "rush_yds", "rush_td",
               "rec_tgt", "rec", "rec_yds", "rec_td", "fum_lost", "fg_made", "fg_att", "xp_made", "xp_att",
               "punt", "punt_yds", "punt_in20", "pts_allowed", "yds_allowed", "def_sck", "def_int", "fum_rec", "dst_td")
STARTABLE = {"QB": 12, "TE": 12, "K": 12, "P": 12, "D/ST": 12, "HC": 12, "RB": 24, "WR": 24}
# the server's stat keys -> the website's season_stats keys
SUM_KEYS = {"pass_cmp": "pass_cmp", "pass_att": "pass_att", "pass_yd": "pass_yds", "pass_td": "pass_td", "pass_int": "pass_int",
            "rush_att": "rush_att", "rush_yd": "rush_yds", "rush_td": "rush_td", "rec_tgt": "rec_tgt", "rec": "rec",
            "rec_yd": "rec_yds", "rec_td": "rec_td", "fum_lost": "fum_lost", "fgm": "fg_made", "fga": "fg_att",
            "xpm": "xp_made", "xpa": "xp_att", "punts": "punt", "punt_yd": "punt_yds", "punt_in20": "punt_in20"}


def signature(conn: sqlite3.Connection, league_id: int) -> str:
    weeks = conn.execute("SELECT COUNT(*) || ':' || COALESCE(SUM(detail), 0) || ':' || COALESCE(MAX(fetched_at), '') FROM stat_history_weeks").fetchone()[0]
    rules = conn.execute("SELECT group_concat(stat_category || '=' || points, ',') FROM (SELECT * FROM scoring_rules WHERE league_id = ? ORDER BY stat_category, effective_week)",
                         (league_id,)).fetchone()[0] or ""
    slots = conn.execute("SELECT group_concat(slot || '=' || count, ',') FROM (SELECT * FROM roster_slots WHERE league_id = ? ORDER BY slot)",
                         (league_id,)).fetchone()[0] or ""
    teams = conn.execute("SELECT COUNT(*) FROM teams WHERE league_id = ?", (league_id,)).fetchone()[0]
    flex = conn.execute("SELECT flex_positions FROM leagues WHERE id = ?", (league_id,)).fetchone()
    teams = f"{teams}|{flex[0] if flex else ''}"
    return hashlib.sha1(f"{weeks}|{rules}|{slots}|{teams}".encode()).hexdigest()


def roster_shape(conn: sqlite3.Connection, league_id: int) -> tuple[dict[str, int], int]:
    slots = {r["slot"]: r["count"] for r in conn.execute("SELECT slot, count FROM roster_slots WHERE league_id = ?", (league_id,))}
    teams = conn.execute("SELECT COUNT(*) FROM teams WHERE league_id = ?", (league_id,)).fetchone()[0]
    return (slots or dict(DEFAULT_SLOTS)), (teams if teams >= 2 else 10)


def _dst_line(s: dict) -> dict:
    return {"pts_allowed": s.get("points_allowed", 0), "yds_allowed": s.get("yards_allowed", 0), "def_sck": s.get("sack", 0),
            "def_int": s.get("int", 0), "fum_rec": s.get("fum_rec", 0),
            "dst_td": s.get("def_td", 0) + s.get("kr_td", 0) + s.get("pr_td", 0)}


def _rank_desc(values: dict[int, float]) -> dict[int, int]:
    return {pid: i for i, (pid, _) in enumerate(sorted(values.items(), key=lambda kv: (-kv[1], kv[0])), 1)}


def replacement(values: dict[int, float], pos_of: dict[int, str], slots: dict[str, int], teams: int,
                flex: tuple[str, ...] = FLEX_POS) -> dict[str, float]:
    """Points of the best non-starter at each position (FLEX slots go to the best leftover at the FLEX positions)."""
    by_pos: dict[str, list] = defaultdict(list)
    for pid, v in values.items():
        if pos_of.get(pid) in SLOT_POS:
            by_pos[pos_of[pid]].append(v)
    for pos in by_pos:
        by_pos[pos].sort(reverse=True)
    starters = {pos: teams * slots.get(pos, 0) for pos in SLOT_POS}
    leftovers = sorted(((v, pos) for pos in flex for v in by_pos[pos][starters[pos]:]), reverse=True)
    for _, pos in leftovers[:teams * slots.get("FLEX", 0)]:
        starters[pos] += 1
    repl = {}
    for pos in SLOT_POS:
        pool, n = by_pos[pos], starters[pos]
        repl[pos] = pool[n] if n < len(pool) else (pool[-1] if pool and n else (pool[0] if pool else 0.0))
    return repl


def week_roles(rows: list[tuple[int, str, float | None]], slots: dict[str, int], teams: int,
               flex: tuple[str, ...] = FLEX_POS) -> dict[int, str]:
    """One week: [(player id, position, projection)] -> {player id: 'start' | 'bench'} (everyone else a free agent).
    Ranked by projection (unprojected players last, by id) so the same inputs always give the same lineup."""
    by_pos: dict[str, list] = defaultdict(list)
    for pid, pos, proj in rows:
        by_pos[pos].append((-(proj or 0.0), proj is None, pid))
    for pos in by_pos:
        by_pos[pos].sort(key=lambda t: (t[1], t[0], t[2]))
    role: dict[int, str] = {}
    taken = {pos: min(len(by_pos[pos]), teams * slots.get(pos, 0)) for pos in SLOT_POS}
    for pos in SLOT_POS:
        for t in by_pos[pos][:taken[pos]]:
            role[t[2]] = "start"
    leftover = sorted((t for pos in flex for t in by_pos[pos][taken[pos]:]), key=lambda t: (t[1], t[0], t[2]))
    pos_of = {pid: pos for pid, pos, _ in rows}
    for t in leftover[:teams * slots.get("FLEX", 0)]:
        role[t[2]] = "start"
        taken[pos_of[t[2]]] += 1
    starters = {pos: taken[pos] for pos in BENCH_POS}
    total = sum(starters.values()) or 1
    bench = teams * slots.get("BE", 0)
    shares = {pos: bench * starters[pos] / total for pos in BENCH_POS}
    counts = {pos: int(shares[pos]) for pos in BENCH_POS}
    # largest remainders get the spots left over, in a fixed position order on ties
    for pos in sorted(BENCH_POS, key=lambda p: -(shares[p] - counts[p]))[:bench - sum(counts.values())]:
        counts[pos] += 1
    for pos in BENCH_POS:
        free = [t for t in by_pos[pos] if t[2] not in role]
        for t in free[:counts[pos]]:
            role[t[2]] = "bench"
    return role


def compute(conn: sqlite3.Connection, league_id: int) -> dict:
    rules = scoring_rules.rules_at(conn, league_id, 1)
    slots, teams = roster_shape(conn, league_id)
    flex = flex_positions(conn, league_id)
    pos_of = {r["id"]: r["position"] for r in conn.execute("SELECT id, position FROM players WHERE position IS NOT NULL")
              if r["position"] in SLOT_POS}
    want_p = {str(pid): pid for pid in pos_of if pid > 0}
    games = {r["game_id"]: (r["home"], r["away"]) for r in conn.execute("SELECT game_id, home, away FROM stat_history_games")}

    # every player-game: (season, week, pid) -> [points, team, game id, website stat line]
    log: dict[int, list] = defaultdict(list)
    team_tot: dict[tuple, list] = defaultdict(lambda: [0, 0])       # (game, team) -> [targets, carries]
    for r in conn.execute("SELECT season, week, kind, ref, stats, team, game_id FROM stat_history ORDER BY season, week"):
        s = json.loads(r["stats"])
        if r["kind"] == "p":
            pid = want_p.get(r["ref"])
            if r["game_id"] and r["team"]:
                t = team_tot[(r["game_id"], r["team"])]
                t[0] += s.get("rec_tgt", 0) or 0
                t[1] += s.get("rush_att", 0) or 0
            if pid is None:
                continue
            line = {out: s[k] for k, out in SUM_KEYS.items() if s.get(k)}
            log[pid].append((r["season"], r["week"], engine.player_points(s, rules)[0], r["team"], r["game_id"], line))
        elif r["ref"].isdigit():
            for pid, fn in ((-(_DST_BASE + int(r["ref"])), engine.dst_points), (-(_HC_BASE + int(r["ref"])), engine.coach_points)):
                if pid in pos_of:
                    log[pid].append((r["season"], r["week"], fn(s, rules)[0], r["team"], r["game_id"], _dst_line(s)))

    week_points = []                                                 # (season, week, pid, points, projected, opp)
    by_week: dict[tuple, list] = defaultdict(list)                   # (season, week) -> [(pid, pos, proj)]
    for pid, games_of in log.items():
        pts_hist: list[float] = []
        for season, week, pts, team, gid, _ in games_of:
            proj = round(sum(pts_hist[-PROJ_GAMES:]) / len(pts_hist[-PROJ_GAMES:]), 2) if pts_hist else None
            opp = None
            if gid in games and team:
                home, away = games[gid]
                opp = away if team == home else home if team == away else None
            week_points.append((season, week, pid, round(pts, 2), proj, opp))
            by_week[(season, week)].append((pid, pos_of[pid], proj))
            pts_hist.append(pts)

    roles = []
    for (season, week), rows in by_week.items():
        for pid, role in week_roles(rows, slots, teams, flex).items():
            roles.append((season, week, pid, role))

    # per season values
    actual: dict[int, dict] = defaultdict(dict)
    proj: dict[int, dict] = defaultdict(dict)
    games_n: dict[int, dict] = defaultdict(lambda: defaultdict(int))
    for season, week, pid, pts, pr, _ in week_points:
        actual[season][pid] = actual[season].get(pid, 0.0) + pts
        if pr is not None:
            proj[season][pid] = proj[season].get(pid, 0.0) + pr
        games_n[season][pid] += 1
    values = []
    for season in sorted(actual):
        a, p = actual[season], proj[season]
        ra, rp = replacement(a, pos_of, slots, teams, flex), replacement(p, pos_of, slots, teams, flex)
        arank, prank = {}, {}
        for pos in SLOT_POS:
            arank.update(_rank_desc({pid: v for pid, v in a.items() if pos_of[pid] == pos}))
            prank.update(_rank_desc({pid: v for pid, v in p.items() if pos_of[pid] == pos}))
        for pid, pts in a.items():
            pos = pos_of[pid]
            pp = p.get(pid)
            values.append((season, pid, pos, None if pp is None else round(pp, 2), prank.get(pid),
                           None if pp is None else round(pp - rp[pos], 2), round(pts, 2), games_n[season][pid],
                           arank[pid], round(pts - ra[pos], 2)))

    return {"week_points": week_points, "values": values, "roles": roles,
            "season_stats": _season_stats(log, pos_of, team_tot)}


def _season_stats(log: dict, pos_of: dict, team_tot: dict) -> dict:
    """The website's season_stats.json seasons: {season: {player id: {grp, g, fp, fp_sd, fp_p10, fp_p90, sums, shares,
    start, elite}}} (no snap counts: the stat history has none)."""
    out: dict[str, dict] = {}
    weekly: dict[tuple, list] = defaultdict(list)
    for pid, rows in log.items():
        group = pos_of[pid]
        per_season: dict[int, list] = defaultdict(list)
        for r in rows:
            per_season[r[0]].append(r)
            weekly[(r[0], r[1], group)].append((r[2], pid))
        for season, rs in per_season.items():
            fps = sorted(round(r[2], 2) for r in rs)
            n = len(fps)
            mean = sum(fps) / n
            pct = lambda q: fps[min(n - 1, int(round(q * (n - 1))))]
            e = {"grp": group, "g": n, "fp": round(sum(fps), 1), "fp_sd": round((sum((x - mean) ** 2 for x in fps) / n) ** 0.5, 2),
                 "fp_p10": pct(0.1), "fp_p90": pct(0.9)}
            for k in SEASON_SUMS:
                v = sum(r[5].get(k, 0) or 0 for r in rs)
                if v:
                    e[k] = round(v, 1)
            tt = [team_tot.get((r[4], r[3]), [0, 0]) for r in rs]
            if e.get("rec_tgt") and sum(t[0] for t in tt):
                e["tgt_share"] = round(100 * e["rec_tgt"] / sum(t[0] for t in tt), 1)
            if e.get("rush_att") and sum(t[1] for t in tt):
                e["rush_share"] = round(100 * e["rush_att"] / sum(t[1] for t in tt), 1)
            e["start"] = e["elite"] = 0
            out.setdefault(str(season), {})[str(pid)] = e
    for (season, _week, group), lst in weekly.items():
        lst.sort(key=lambda x: (-x[0], x[1]))
        for rank, (_, pid) in enumerate(lst, 1):
            e = out[str(season)][str(pid)]
            if rank <= STARTABLE[group]:
                e["start"] += 1
            if rank <= 3:
                e["elite"] += 1
    return out


EXPORT_SCHEMA = """
CREATE TABLE IF NOT EXISTS player_values (
    season INTEGER NOT NULL, player_id INTEGER NOT NULL, pos TEXT,
    proj_points REAL, proj_pos_rank INTEGER, proj_vorp REAL,
    actual_points REAL, games INTEGER, actual_pos_rank INTEGER, actual_vorp REAL,
    drafted_pick INTEGER, drafted_owner_id INTEGER,
    PRIMARY KEY (season, player_id)
);
CREATE TABLE IF NOT EXISTS player_week_roles (
    season INTEGER NOT NULL, week INTEGER NOT NULL, player_id INTEGER NOT NULL, role TEXT NOT NULL,
    PRIMARY KEY (season, week, player_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS gridiron_values (signature TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS gridiron_values_weeks (season INTEGER NOT NULL, week INTEGER NOT NULL, PRIMARY KEY (season, week));
"""


def apply(path, data: dict, sig: str) -> None:
    """Write the computed tables into a league's exported league.db (once per signature). Weeks the file already has
    (imported or played) keep their own points and projections; the rest get the computed ones."""
    d = sqlite3.connect(path, timeout=60)
    try:
        d.executescript(EXPORT_SCHEMA)
        row = d.execute("SELECT signature FROM gridiron_values").fetchone()
        if row and row[0] == sig:
            return
        d.execute("BEGIN")
        d.execute("DELETE FROM player_week_points WHERE (season, week) IN (SELECT season, week FROM gridiron_values_weeks)")
        d.execute("DELETE FROM gridiron_values_weeks")
        d.execute("DELETE FROM gridiron_values")
        d.execute("DELETE FROM player_week_roles")
        d.execute("DELETE FROM player_values")
        real = {(r[0], r[1]) for r in d.execute("SELECT DISTINCT season, week FROM player_week_points")}
        rows = [r for r in data["week_points"] if (r[0], r[1]) not in real]
        d.executemany("INSERT OR IGNORE INTO player_week_points (season, week, player_id, points, projected, opp) VALUES (?, ?, ?, ?, ?, ?)", rows)
        d.executemany("INSERT OR IGNORE INTO gridiron_values_weeks VALUES (?, ?)", {(r[0], r[1]) for r in rows})
        d.executemany("INSERT INTO player_values VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)", data["values"])
        d.executemany("INSERT INTO player_week_roles VALUES (?, ?, ?, ?)", data["roles"])
        d.execute("INSERT INTO gridiron_values VALUES (?)", (sig,))
        d.execute("COMMIT")
    finally:
        d.close()


class Cache:
    """compute() results per league, kept until the stat history, rules, roster or team count changes."""

    def __init__(self):
        self._by_league: dict[int, tuple[str, dict]] = {}

    def get(self, conn: sqlite3.Connection, league_id: int) -> tuple[str, dict]:
        sig = signature(conn, league_id)
        hit = self._by_league.get(league_id)
        if hit is None or hit[0] != sig:
            hit = (sig, compute(conn, league_id))
            self._by_league[league_id] = hit
        return hit
