"""Build the league history database (league.db) the Shakuro Style pages query in the browser.

It is the imported history (GRIDIRON_HISTORY_DB, optional) with every season played on Gridiron written over it:
  owners, seasons, divisions          from the league's teams and divisions
  matchups + matchup_team_stats       finished weeks from the recorded scores, the current week live
                                      (with weekly score ranks, division ranks and bench totals)
  fantasy_rosters + _roster_players   each team's lineup and every player's points, week by week (live this week)
  player_week_points                  every player's points week by week, free agents included: the history's, plus
                                      every week Gridiron scored (its lineups and free_agent_week_points)
  players                             any player Gridiron knows that the history doesn't
  transactions (DRAFT)                the season's draft, when it was drafted on Gridiron
For a season Gridiron runs, its matchups are rebuilt from Gridiron's records (they already include the weeks it was
seeded with); lineups the history already has for a week are kept, and weeks Gridiron scored itself are replaced.

The file is rebuilt only when something changed (see `signature`), at most every MIN_REBUILD seconds during games.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from collections import defaultdict
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")
NON_STARTING = ("BE", "IR")
MIN_REBUILD = 20.0                      # seconds: live weeks change every few seconds; pages don't need every tick
GAME_ID_BASE = 100000                   # Gridiron game ids: season * 100000 + matchup id (history ids are 8 digits)


def signature(platform: sqlite3.Connection, history: Path | None) -> tuple:
    """Cheap fingerprint of everything the export depends on."""
    one = lambda sql: platform.execute(sql).fetchone()[0]
    return (
        history.stat().st_mtime if history and history.exists() else None,
        one("SELECT COUNT(*) || ':' || COALESCE(MAX(updated_at), '') FROM player_week_points"),
        one("SELECT COUNT(*) || ':' || COALESCE(MAX(updated_at), '') FROM free_agent_week_points"),
        one("SELECT COUNT(*) || ':' || COALESCE(SUM(score), 0) FROM team_week_scores"),
        one("SELECT COUNT(*) || ':' || COALESCE(SUM(COALESCE(home_score, 0) + COALESCE(away_score, 0)), 0) FROM matchups"),
        one("SELECT group_concat(id || name || owner_name, '|') FROM teams"),
        one("SELECT group_concat(id || ':' || current_week || ':' || finalized_week || ':' || status || ':' || public_history, '|') FROM leagues"),
        one("SELECT COUNT(*) FROM draft_picks"),
    )


def build(platform: sqlite3.Connection, history: Path | None, out: Path, league_ids: list[int] | None = None,
          owner_col: str = "legacy_owner_id") -> Path:
    """Write the merged history to `out` (atomically) and return it: the server-wide file (leagues marked public_history,
    owners matched through legacy_owner_id), or one league's own (`league_ids`: its seasons; `owner_col`
    history_owner_id, the owners of its imported history)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f"{out.stem}.{os.getpid()}.building")
    if tmp.exists():
        tmp.unlink()
    if history and history.exists():
        src = sqlite3.connect(history)          # only read (backed up into the new file); a URI can't name a UNC path
        dst = sqlite3.connect(tmp)
        src.backup(dst)
        src.close()
    else:
        dst = sqlite3.connect(tmp)
    dst.executescript(SCHEMA.read_text(encoding="utf-8"))
    try:
        dst.execute("BEGIN")
        if league_ids is None:
            rows = platform.execute("SELECT * FROM leagues WHERE public_history = 1 ORDER BY season").fetchall()   # other hosted leagues stay private
        else:
            rows = platform.execute(f"SELECT * FROM leagues WHERE id IN ({','.join('?' * len(league_ids))}) ORDER BY season",
                                    league_ids).fetchall() if league_ids else []
        for lg in rows:
            _write_season(platform, dst, lg, owner_col)
        dst.execute("COMMIT")
        dst.execute("VACUUM")
    finally:
        dst.close()
    os.replace(tmp, out)
    return out


def _write_season(p: sqlite3.Connection, d: sqlite3.Connection, lg, owner_col: str = "legacy_owner_id") -> None:
    season, league_id = lg["season"], lg["id"]
    teams = p.execute("SELECT * FROM teams WHERE league_id = ? ORDER BY id", (league_id,)).fetchall()
    if not teams:
        return
    owner_of = _owners(d, teams, owner_col)
    scoring = lg["scoring_type"] or "Custom"

    # season, divisions
    d.execute("INSERT OR REPLACE INTO seasons (season, num_teams, scoring_type) VALUES (?, ?, ?)", (season, len(teams), scoring))
    # lineup slots (the pages draw a box score row per starting slot, HC and P included)
    slots = {r["slot"]: r["count"] for r in p.execute("SELECT slot, count FROM roster_slots WHERE league_id = ?", (league_id,))}
    if slots:
        cols = {"QB": "qb", "RB": "rb", "WR": "wr", "TE": "te", "FLEX": "flex", "D/ST": "dst", "K": "k", "P": "p", "HC": "hc",
                "BE": "bench", "IR": "ir"}
        d.execute("INSERT OR REPLACE INTO roster_rules (season, %s, total_slots) VALUES (?, %s, ?)"
                  % (", ".join(cols.values()), ", ".join("?" * len(cols))),
                  (season, *(slots.get(s, 0) for s in cols), sum(slots.values())))
    old_divs = [r[0] for r in d.execute("SELECT division_id FROM divisions WHERE season = ?", (season,))]
    d.executemany("DELETE FROM division_members WHERE division_id = ?", [(x,) for x in old_divs])
    d.execute("DELETE FROM divisions WHERE season = ?", (season,))
    next_div = (d.execute("SELECT COALESCE(MAX(division_id), 0) FROM divisions").fetchone()[0] or 0) + 1
    div_map = {}
    for div in p.execute("SELECT id, name FROM divisions WHERE league_id = ? ORDER BY id", (league_id,)):
        div_map[div["id"]] = next_div
        d.execute("INSERT INTO divisions (division_id, season, division_name) VALUES (?, ?, ?)", (next_div, season, div["name"]))
        next_div += 1
    for t in teams:
        if t["division_id"] in div_map:
            d.execute("INSERT INTO division_members (division_id, owner_id) VALUES (?, ?)", (div_map[t["division_id"]], owner_of[t["id"]]))

    # every rostered player's points, week by week: Gridiron's records (final, or live this week)
    points = defaultdict(dict)                          # (team, week) -> {player_id: (slot, points)}
    for r in p.execute("SELECT team_id, week, player_id, slot, points FROM player_week_points WHERE league_id = ?", (league_id,)):
        points[(r["team_id"], r["week"])][r["player_id"]] = (r["slot"], r["points"])
    weeks_scored = {w for (_, w) in points}

    # team scores: recorded finals, else the live sum of starters
    finals = {(r["team_id"], r["week"]): r["score"] for r in
              p.execute("SELECT team_id, week, score FROM team_week_scores WHERE league_id = ?", (league_id,))}

    def team_score(team_id, week):
        if (team_id, week) in finals:
            return finals[(team_id, week)]
        lineup = points.get((team_id, week))
        return round(sum(pts for slot, pts in lineup.values() if slot not in NON_STARTING), 2) if lineup else None

    def bench(team_id, week):
        lineup = points.get((team_id, week))
        return round(sum(pts for slot, pts in lineup.values() if slot == "BE"), 2) if lineup else None

    # matchups: rebuilt from Gridiron's schedule for every week that has started
    current = lg["current_week"] or 0
    d.execute("DELETE FROM live_weeks WHERE season = ?", (season,))
    if lg["status"] == "in_season" and current > (lg["finalized_week"] or 0):
        d.execute("INSERT INTO live_weeks (season, week) VALUES (?, ?)", (season, current))
    old_games = [r[0] for r in d.execute("SELECT game_id FROM matchups WHERE season = ?", (season,))]
    d.executemany("DELETE FROM matchup_team_stats WHERE game_id = ?", [(g,) for g in old_games])
    d.execute("DELETE FROM matchups WHERE season = ?", (season,))
    games = p.execute("""SELECT id, week, phase, home_team_id, away_team_id FROM matchups
                         WHERE league_id = ? AND week <= ? ORDER BY week, id""", (league_id, current)).fetchall()
    league_week = _league_weeks(d, season, sorted({g["week"] for g in games}))
    div_of = {t["id"]: t["division_id"] for t in teams}
    by_week = defaultdict(list)
    for g in games:
        by_week[g["week"]].append(g)
    for week, week_games in by_week.items():
        scores = {}
        for g in week_games:
            for t in (g["home_team_id"], g["away_team_id"]):
                scores[t] = team_score(t, week)
        rank = _ranks(scores)
        div_rank = {}
        for div in set(div_of.values()):
            div_rank.update(_ranks({t: s for t, s in scores.items() if div_of.get(t) == div}))
        for g in week_games:
            gid = season * GAME_ID_BASE + g["id"]
            period = "Regular" if g["phase"] == "regular" else g["phase"].title()
            d.execute("INSERT INTO matchups (game_id, season, week, league_week, season_period) VALUES (?, ?, ?, ?, ?)",
                      (gid, season, week, league_week[week], period))
            for us, them in ((g["home_team_id"], g["away_team_id"]), (g["away_team_id"], g["home_team_id"])):
                a, b = scores.get(us), scores.get(them)
                ba, bb = bench(us, week), bench(them, week)
                d.execute(
                    """INSERT INTO matchup_team_stats (game_id, owner_id, opponent_owner_id, team_score, opponent_score, score_diff,
                           bench_score, opponent_bench_score, bench_score_diff, score_rank_on_week, opponent_score_rank_on_week,
                           division_score_rank_on_week, opponent_division_score_rank_on_week)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (gid, owner_of[us], owner_of[them], a, b, None if a is None or b is None else round(a - b, 2),
                     ba, bb, None if ba is None or bb is None else round(ba - bb, 2),
                     rank.get(us), rank.get(them), div_rank.get(us), div_rank.get(them)))

    # lineups with player points, for every week Gridiron scored (history keeps the weeks Gridiron didn't score,
    # e.g. the ESPN weeks a season was seeded with). A week Gridiron scored replaces the history's copy of it: the
    # history's is a snapshot (a scrape taken mid-week stays frozen), Gridiron's is live and matches the matchup scores.
    team_by_id = {t["id"]: t for t in teams}
    player_info = {r["id"]: r for r in p.execute("SELECT id, name, position, nfl_team, injury_status FROM players")}
    owners = ",".join("?" * len(owner_of))
    for week in sorted(weeks_scored):
        old = d.execute(f"SELECT roster_id, owner_id FROM fantasy_rosters WHERE season = ? AND week = ? AND owner_id IN ({owners})",
                        (season, week, *owner_of.values())).fetchall()
        projected = {}                                  # (owner, player) -> the history's projection, kept (Gridiron has none)
        for roster_id, owner_id in old:
            for player_id, proj in d.execute("SELECT player_id, projected_points FROM fantasy_roster_players WHERE roster_id = ?", (roster_id,)):
                if proj is not None:
                    projected[(owner_id, player_id)] = proj
        d.executemany("DELETE FROM fantasy_roster_players WHERE roster_id = ?", [(r[0],) for r in old])
        d.executemany("DELETE FROM fantasy_rosters WHERE roster_id = ?", [(r[0],) for r in old])
        for (team_id, w), lineup in points.items():
            if w != week:
                continue
            t = team_by_id[team_id]
            cur = d.execute("""INSERT INTO fantasy_rosters (season, week, team_id, owner_id, team_name, scoring_type, extracted_at)
                               VALUES (?, ?, ?, ?, ?, ?, NULL)""", (season, week, team_id, owner_of[team_id], t["name"], scoring))
            roster_id = cur.lastrowid
            for player_id, (slot, pts) in lineup.items():
                info = player_info.get(player_id)
                d.execute("""INSERT INTO fantasy_roster_players (roster_id, player_id, slot_position, actual_points, projected_points,
                                 injury_status, pro_team) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                          (roster_id, player_id, slot, pts, projected.get((owner_of[team_id], player_id)),
                           info["injury_status"] if info else None, info["nfl_team"] if info else None))
    # every player's week (free agents included) for the weeks Gridiron scored: rostered players from the lineups above,
    # free agents from free_agent_week_points. A history row is updated in place, so its projection (Gridiron has none)
    # and the weeks Gridiron didn't score are kept.
    week_pts = {}                                       # (week, player) -> (points, opp)
    for (team_id, w), lineup in points.items():
        for player_id, (slot, pts) in lineup.items():
            week_pts[(w, player_id)] = (pts, None)
    for r in p.execute("SELECT week, player_id, points, opp FROM free_agent_week_points WHERE league_id = ?", (league_id,)):
        week_pts.setdefault((r["week"], r["player_id"]), (r["points"], r["opp"]))
    d.executemany(
        "INSERT INTO player_week_points (season, week, player_id, points, opp) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (season, week, player_id) DO UPDATE SET points = excluded.points, opp = COALESCE(excluded.opp, opp)",
        [(season, w, pid, pts, opp) for (w, pid), (pts, opp) in week_pts.items()])

    # players the history doesn't know
    d.executemany("INSERT OR IGNORE INTO players (player_id, name, position, pro_team) VALUES (?, ?, ?, ?)",
                  [(r["id"], r["name"], r["position"], r["nfl_team"]) for r in player_info.values()])

    # the season's draft, when it happened on Gridiron
    picks = p.execute("""SELECT dp.pick_no, dp.team_id, dp.player_id, dp.picked_at FROM draft_picks dp
                         JOIN drafts dr ON dr.id = dp.draft_id WHERE dr.league_id = ? AND dp.player_id IS NOT NULL
                         ORDER BY dp.pick_no""", (league_id,)).fetchall()
    if picks:
        old = [r[0] for r in d.execute("SELECT transaction_id FROM transactions WHERE season = ? AND type = 'DRAFT'", (season,))]
        d.executemany("DELETE FROM transaction_items WHERE transaction_id = ?", [(x,) for x in old])
        d.execute("DELETE FROM transactions WHERE season = ? AND type = 'DRAFT'", (season,))
        for pk in picks:
            tid = f"gridiron-draft-{league_id}-{pk['pick_no']}"
            d.execute("""INSERT INTO transactions (transaction_id, season, scoring_period, type, status, team_id, owner_id, processed_at)
                         VALUES (?, ?, 0, 'DRAFT', 'EXECUTED', ?, ?, ?)""", (tid, season, pk["team_id"], owner_of[pk["team_id"]], pk["picked_at"]))
            d.execute("""INSERT INTO transaction_items (transaction_id, seq, item_type, player_id, to_team_id, to_owner_id, overall_pick)
                         VALUES (?, 0, 'DRAFT', ?, ?, ?, ?)""", (tid, pk["player_id"], pk["team_id"], owner_of[pk["team_id"]], pk["pick_no"]))


def _owners(d: sqlite3.Connection, teams, owner_col: str = "legacy_owner_id") -> dict[int, int]:
    """History owner id for each team: its legacy id when it came from the history, else a new owner row."""
    out = {}
    next_id = (d.execute("SELECT COALESCE(MAX(owner_id), 0) FROM owners").fetchone()[0] or 0) + 1
    for t in teams:
        if t[owner_col]:
            out[t["id"]] = t[owner_col]
            d.execute("INSERT OR IGNORE INTO owners (owner_id, display_name) VALUES (?, ?)", (t[owner_col], t["owner_name"]))
            continue
        row = d.execute("SELECT owner_id FROM owners WHERE display_name = ?", (t["owner_name"],)).fetchone()
        if row:
            out[t["id"]] = row[0]
        else:
            d.execute("INSERT INTO owners (owner_id, display_name) VALUES (?, ?)", (next_id, t["owner_name"]))
            out[t["id"]] = next_id
            next_id += 1
    return out


def _league_weeks(d: sqlite3.Connection, season: int, weeks: list[int]) -> dict[int, int]:
    """Running week number across all seasons: continue after the last week of earlier seasons."""
    before = d.execute("SELECT COALESCE(MAX(league_week), 0) FROM matchups WHERE season < ?", (season,)).fetchone()[0] or 0
    return {w: before + i + 1 for i, w in enumerate(weeks)}


def _ranks(scores: dict) -> dict:
    ordered = sorted((s, t) for t, s in scores.items() if s is not None)[::-1]
    return {t: i + 1 for i, (s, t) in enumerate(ordered)}


def team_names(platform: sqlite3.Connection, history_names: Path | None, league_ids: list[int] | None = None,
               owner_names: dict[int, str] | None = None) -> dict:
    """{owner: {season: team name}}: the history's names (if there is a team_names.json beside it) plus Gridiron's."""
    import json
    names = {}
    if history_names and history_names.exists():
        names = json.loads(history_names.read_text(encoding="utf-8"))
    if league_ids is None:
        rows = platform.execute("SELECT t.owner_name, t.name, l.season, NULL AS hid FROM teams t JOIN leagues l ON l.id = t.league_id "
                                "WHERE l.public_history = 1")
    else:
        rows = platform.execute("SELECT t.owner_name, t.name, l.season, t.history_owner_id AS hid FROM teams t JOIN leagues l ON l.id = t.league_id "
                                f"WHERE l.id IN ({','.join('?' * len(league_ids))})", league_ids) if league_ids else []
    for r in rows:                                      # a linked team goes under its owner's name in the imported history
        owner = (owner_names or {}).get(r["hid"]) or r["owner_name"]
        names.setdefault(owner, {})[str(r["season"])] = r["name"]
    return names


class Exporter:
    """Keeps data/export/league.db current, rebuilding only when the data changed."""

    def __init__(self, data_dir: Path, history: Path | None, out: Path | None = None, owner_col: str = "legacy_owner_id"):
        self.out = out or data_dir / "export" / "league.db"
        self.history = history
        self.owner_col = owner_col
        self._sig = None
        self._extra = None
        self._built_at = 0.0

    def current(self, platform: sqlite3.Connection, league_ids: list[int] | None = None) -> Path:
        sig = signature(platform, self.history)
        # one league's file also depends on which seasons are its own and how its teams link to the imported managers
        extra = None if league_ids is None else (tuple(league_ids), platform.execute(
            "SELECT group_concat(id || ':' || COALESCE(history_owner_id, ''), '|') FROM teams").fetchone()[0])
        fresh = self.out.exists() and sig == self._sig and extra == self._extra
        if not fresh and (not self.out.exists() or self._sig is None or extra != self._extra
                          or time.monotonic() - self._built_at >= MIN_REBUILD):
            build(platform, self.history, self.out, league_ids, self.owner_col)
            self._sig, self._extra, self._built_at = sig, extra, time.monotonic()
        return self.out
