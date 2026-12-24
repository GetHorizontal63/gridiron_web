"""The draft: setup, the pick clock, picks, auto-picks, queues, and finishing (rosters + a first lineup).

Every mutation runs in its own IMMEDIATE transaction, so two managers clicking at once are serialised by the database.
The clock is enforced two ways: a background loop calls `advance` every couple of seconds, and every request that reads
or changes the draft calls it first, so the state you see is never behind the clock even if the loop is late.
"""

from __future__ import annotations

import json
import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from ..db import transaction
from ..history import stats as history
from ..leagues.service import LeagueError, require_commissioner, require_member
from ..rosters.service import SLOT_ELIGIBILITY, eligibility, flex_positions, roster as team_roster, slot_counts, team_row
from ..transactions.moves import HOLDABLE_POSITIONS, log_transaction, position_limits, roster_problems
from ..transactions.times import iso, parse_iso

# A player is taken once he was drafted here or is on any roster in the league (the args are draft_id, league_id).
TAKEN = ("p.id NOT IN (SELECT player_id FROM draft_picks WHERE draft_id = ? AND player_id IS NOT NULL) "
         "AND p.id NOT IN (SELECT player_id FROM roster_entries WHERE league_id = ?)")
STARTER_ORDER = ["QB", "RB", "WR", "TE", "D/ST", "K", "P", "HC", "FLEX"]
POOL_SQL = ("p.position IN (%s) AND p.nfl_team IS NOT NULL AND (p.status IS NULL OR p.status NOT IN ('Inactive', 'Retired'))"
            % ",".join(f"'{p}'" for p in sorted(HOLDABLE_POSITIONS)))


# -- helpers ------------------------------------------------------------------------------------------------------------------


def snake_order(order: list[int], rounds: int) -> list[tuple[int, int, int]]:
    """[(pick_no, round, team_id)]: round 1 goes in `order`, round 2 in reverse, and so on."""
    picks, n = [], 0
    for r in range(1, rounds + 1):
        for team_id in (order if r % 2 else reversed(order)):
            n += 1
            picks.append((n, r, team_id))
    return picks


def _league(conn: sqlite3.Connection, league_id: int) -> sqlite3.Row:
    lg = conn.execute("SELECT * FROM leagues WHERE id = ?", (league_id,)).fetchone()
    if lg is None:
        raise LeagueError("league not found", 404)
    return lg


def _draft(conn: sqlite3.Connection, league_id: int) -> sqlite3.Row:
    d = conn.execute("SELECT * FROM drafts WHERE league_id = ?", (league_id,)).fetchone()
    if d is None:
        raise LeagueError("this league has no draft yet", 404)
    return d


def _rebuild_picks(conn: sqlite3.Connection, draft_id: int, order: list[int], rounds: int) -> None:
    conn.execute("DELETE FROM draft_picks WHERE draft_id = ?", (draft_id,))
    conn.executemany("INSERT INTO draft_picks (draft_id, pick_no, round, team_id) VALUES (?, ?, ?, ?)",
                     [(draft_id, n, r, t) for n, r, t in snake_order(order, rounds)])


def default_rounds(conn: sqlite3.Connection, league_id: int) -> int:
    """One round per roster spot that isn't injured reserve (starters + bench)."""
    return sum(n for slot, n in slot_counts(conn, league_id).items() if slot != "IR")


# How a FLEX slot is shared out when working out replacement level (roughly how leagues fill it), among the positions
# the league's FLEX takes
FLEX_WEIGHT = {"QB": 0.5, "RB": 0.4, "WR": 0.5, "TE": 0.1, "K": 0.02, "P": 0.02, "D/ST": 0.02, "HC": 0.02}


def flex_share(flex: tuple[str, ...] | list[str] = ("RB", "WR", "TE")) -> dict[str, float]:
    total = sum(FLEX_WEIGHT[p] for p in flex) or 1.0
    return {p: FLEX_WEIGHT[p] / total for p in flex}


FLEX_SHARE = flex_share()


def value_scores(points: dict[int, tuple[str, float]], counts: dict[str, int], teams: int,
                 share: dict[str, float] | None = None) -> dict[int, float]:
    """Value over replacement: a player's points minus the points of the best player at his position who wouldn't start
    (teams x starting slots, FLEX shared out). Raw points would put every QB first; this ranks across positions."""
    by_pos: dict[str, list[float]] = {}
    for pos, pts in points.values():
        by_pos.setdefault(pos, []).append(pts)
    replacement = {}
    for pos, pts in by_pos.items():
        pts.sort(reverse=True)
        starters = round(teams * (counts.get(pos, 0) + (share or FLEX_SHARE).get(pos, 0) * counts.get("FLEX", 0)))
        replacement[pos] = pts[starters] if starters < len(pts) else 0.0
    return {pid: round(pts - replacement.get(pos, 0.0), 2) for pid, (pos, pts) in points.items()}


def rank_by_adp(conn: sqlite3.Connection, draft_id: int) -> int:
    """A league with no last season of its own: rank by the player registry's draft-popularity rank. D/ST and head
    coaches (which the registry doesn't rank) come after the last ranked player, in name order."""
    rows = conn.execute("SELECT id, position FROM players WHERE adp_rank IS NOT NULL ORDER BY adp_rank, id").fetchall()
    if not rows:
        return 0
    extra = conn.execute("SELECT id, position FROM players WHERE adp_rank IS NULL AND position IN ('D/ST', 'K', 'P', 'HC') ORDER BY name, id").fetchall()
    out, pos_seen = [], {}
    for i, r in enumerate(list(rows) + list(extra), 1):
        pos_seen[r["position"]] = pos_seen.get(r["position"], 0) + 1
        out.append((draft_id, r["id"], round(10000.0 - i, 2), None, None, i, pos_seen[r["position"]]))
    conn.executemany("INSERT OR REPLACE INTO draft_ranks (draft_id, player_id, score, points, games, overall_rank, pos_rank) VALUES (?, ?, ?, ?, ?, ?, ?)", out)
    return len(out)


RANK_SEASONS = 2          # rank from the last two seasons...
RANK_MIN_GAMES = 10       # ...counting only players with at least this many games in each of them
SEASON_GAMES = 17         # points per game are scaled to a full season


def qualified(by_season: dict[int, dict[int, tuple[float, int]]], seasons: list[int]) -> list[tuple[int, float, int]]:
    """(player_id, points per game over `seasons` x SEASON_GAMES, games) for every player with at least RANK_MIN_GAMES
    games in each of `seasons`; nobody else is ranked."""
    out = []
    for pid in set.intersection(*(set(by_season.get(s, {})) for s in seasons)):
        played = [by_season[s][pid] for s in seasons]
        if all(g >= RANK_MIN_GAMES for _, g in played):
            games = sum(g for _, g in played)
            out.append((pid, round(sum(p for p, _ in played) / games * SEASON_GAMES, 2), games))
    return out


def build_ranks(conn: sqlite3.Connection, draft_id: int, legacy_path: Path | None, prev_season: int,
                league_id: int | None = None) -> int:
    """Rank players from the last two seasons' fantasy points in league.db (there is no projection feed): overall by
    value over replacement, and within each position by points. See `qualified` for who is ranked."""
    if not legacy_path or not Path(legacy_path).exists():
        return 0
    seasons = list(range(prev_season - RANK_SEASONS + 1, prev_season + 1))
    legacy = sqlite3.connect(legacy_path)
    try:
        legacy.execute("PRAGMA query_only = ON")
        by_season: dict[int, dict[int, tuple[float, int]]] = {}
        for season, pid, pts, games in legacy.execute(
                f"""SELECT r.season, rp.player_id, SUM(rp.actual_points), SUM(CASE WHEN rp.actual_points <> 0 THEN 1 ELSE 0 END)
                    FROM fantasy_rosters r JOIN fantasy_roster_players rp USING (roster_id)
                    WHERE r.season IN ({",".join("?" * len(seasons))}) AND rp.actual_points IS NOT NULL
                    GROUP BY r.season, rp.player_id""", seasons):
            by_season.setdefault(season, {})[pid] = (pts, games)
    finally:
        legacy.close()
    rows = qualified(by_season, seasons)
    return _store_ranks(conn, draft_id, rows, league_id) if rows else 0


def rank_from_history(conn: sqlite3.Connection, draft_id: int, league_id: int, prev_season: int) -> int:
    """A league with no league.db of its own: rank from the last two seasons' NFL stats, scored with this league's
    rules (the stat history, 2011 on; the caller has run history.ensure_league). 0 when they aren't stored yet."""
    seasons = list(range(prev_season - RANK_SEASONS + 1, prev_season + 1))
    by_season: dict[int, dict[int, tuple[float, int]]] = {}
    for r in conn.execute(f"SELECT season, player_id, points, games FROM player_season_points WHERE league_id = ? AND season IN ({','.join('?' * len(seasons))})",
                          (league_id, *seasons)):
        by_season.setdefault(r["season"], {})[r["player_id"]] = (r["points"], r["games"])
    rows = qualified(by_season, seasons)
    return _store_ranks(conn, draft_id, rows, league_id) if rows else 0


def _store_ranks(conn: sqlite3.Connection, draft_id: int, rows, league_id: int | None) -> int:
    position = {r[0]: r[1] for r in conn.execute("SELECT id, position FROM players")}
    stats = {pid: (round(pts, 2), games) for pid, pts, games in rows if pid in position and position[pid]}
    counts = {s: n for s, n in slot_counts(conn, league_id).items() if s != "IR"} if league_id else {}
    teams = conn.execute("SELECT COUNT(*) FROM teams WHERE league_id = ?", (league_id,)).fetchone()[0] if league_id else 0
    if counts and teams:
        score = value_scores({pid: (position[pid], pts) for pid, (pts, _) in stats.items()}, counts, teams,
                             flex_share(flex_positions(conn, league_id)))
    else:
        score = {pid: pts for pid, (pts, _) in stats.items()}
    overall = {pid: i for i, pid in enumerate(sorted(stats, key=lambda p: (-score[p], p)), 1)}
    pos_rank, seen = {}, {}
    for pid in sorted(stats, key=lambda p: (-stats[p][0], p)):
        seen[position[pid]] = seen.get(position[pid], 0) + 1
        pos_rank[pid] = seen[position[pid]]
    conn.executemany(
        "INSERT OR REPLACE INTO draft_ranks (draft_id, player_id, score, points, games, overall_rank, pos_rank) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(draft_id, pid, score[pid], pts, games, overall[pid], pos_rank[pid]) for pid, (pts, games) in stats.items()])
    return len(stats)


# -- setup ------------------------------------------------------------------------------------------------------------------------


def create_draft(conn: sqlite3.Connection, league_id: int, user_id: int, *, rounds: int | None = None, seconds: int = 60,
                 scheduled_at: str | None = None, legacy_path: Path | None = None) -> dict:
    require_commissioner(conn, league_id, user_id)
    history.ensure_league(conn, league_id)               # its own transaction: last season's points for the ranking
    with transaction(conn):
        lg = _league(conn, league_id)
        if lg["status"] != "predraft":
            raise LeagueError("a draft can only be set up before the season starts (start a new season first)", 409)
        if conn.execute("SELECT 1 FROM drafts WHERE league_id = ?", (league_id,)).fetchone():
            raise LeagueError("this league already has a draft", 409)
        rounds = rounds if rounds is not None else default_rounds(conn, league_id)
        _validate_settings(rounds, seconds, scheduled_at)
        order = [r["id"] for r in conn.execute("SELECT id FROM teams WHERE league_id = ? ORDER BY COALESCE(waiver_priority, 9999), id", (league_id,))]
        did = conn.execute(
            "INSERT INTO drafts (league_id, rounds, seconds_per_pick, order_json, scheduled_at) VALUES (?, ?, ?, ?, ?)",
            (league_id, rounds, seconds, json.dumps(order), iso(parse_iso(scheduled_at)) if scheduled_at else None)).lastrowid
        _rebuild_picks(conn, did, order, rounds)
        ranked = (build_ranks(conn, did, legacy_path, lg["season"] - 1, league_id) or rank_from_history(conn, did, league_id, lg["season"] - 1)
                  or rank_by_adp(conn, did))
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'draft.create', ?)",
                     (league_id, user_id, json.dumps({"rounds": rounds, "seconds": seconds})))
    return {"draft_id": did, "rounds": rounds, "picks": rounds * len(order), "ranked_players": ranked}


def rerank(conn: sqlite3.Connection, league_id: int, legacy_path: Path | None = None) -> int:
    """Rebuild a draft's rankings with the current rules (e.g. after they change mid-draft). Managers' own rankings
    are left alone. Returns how many players are ranked."""
    history.ensure_league(conn, league_id)
    with transaction(conn):
        d, lg = _draft(conn, league_id), _league(conn, league_id)
        conn.execute("DELETE FROM draft_ranks WHERE draft_id = ?", (d["id"],))
        return (build_ranks(conn, d["id"], legacy_path, lg["season"] - 1, league_id)
                or rank_from_history(conn, d["id"], league_id, lg["season"] - 1) or rank_by_adp(conn, d["id"]))


def _validate_settings(rounds: int, seconds: int, scheduled_at: str | None) -> None:
    if isinstance(rounds, bool) or not 1 <= rounds <= 30:
        raise LeagueError("rounds must be 1 to 30", 422)
    if isinstance(seconds, bool) or not 10 <= seconds <= 3600:
        raise LeagueError("seconds per pick must be 10 to 3600", 422)
    if scheduled_at:
        try:
            parse_iso(scheduled_at)
        except ValueError:
            raise LeagueError("scheduled_at must be an ISO date-time", 422)


def _need_setup(d: sqlite3.Row) -> None:
    if d["status"] != "setup":
        raise LeagueError("the draft has started; this can only change during setup", 409)


def update_settings(conn: sqlite3.Connection, league_id: int, user_id: int, changes: dict) -> dict:
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        d = _draft(conn, league_id)
        if set(changes) - {"rounds", "seconds_per_pick", "scheduled_at"}:
            raise LeagueError("changeable: rounds, seconds_per_pick, scheduled_at", 422)
        rounds = changes.get("rounds", d["rounds"])
        seconds = changes.get("seconds_per_pick", d["seconds_per_pick"])
        when = changes.get("scheduled_at", d["scheduled_at"])
        _validate_settings(rounds, seconds, when)
        if "seconds_per_pick" in changes and d["status"] in ("live", "paused"):
            pass  # a longer or shorter clock applies from the next pick
        elif d["status"] != "setup" and "rounds" in changes:
            raise LeagueError("the number of rounds can only change during setup", 409)
        conn.execute("UPDATE drafts SET rounds = ?, seconds_per_pick = ?, scheduled_at = ? WHERE id = ?",
                     (rounds, seconds, iso(parse_iso(when)) if when else None, d["id"]))
        if rounds != d["rounds"]:
            _rebuild_picks(conn, d["id"], json.loads(d["order_json"]), rounds)
    return {"rounds": rounds, "seconds_per_pick": seconds}


def set_order(conn: sqlite3.Connection, league_id: int, user_id: int, team_ids: list[int]) -> list[int]:
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        d = _draft(conn, league_id)
        _need_setup(d)
        ids = [r["id"] for r in conn.execute("SELECT id FROM teams WHERE league_id = ?", (league_id,))]
        if sorted(team_ids) != sorted(ids):
            raise LeagueError("list every team exactly once", 422)
        conn.execute("UPDATE drafts SET order_json = ? WHERE id = ?", (json.dumps(team_ids), d["id"]))
        _rebuild_picks(conn, d["id"], team_ids, d["rounds"])
    return team_ids


def randomize_order(conn: sqlite3.Connection, league_id: int, user_id: int, seed: int | None = None) -> list[int]:
    require_commissioner(conn, league_id, user_id)
    ids = [r["id"] for r in conn.execute("SELECT id FROM teams WHERE league_id = ? ORDER BY id", (league_id,))]
    random.Random(seed).shuffle(ids)
    return set_order(conn, league_id, user_id, ids)


# -- running the clock ------------------------------------------------------------------------------------------------------------


def _begin(conn: sqlite3.Connection, d: sqlite3.Row, league_id: int, now: datetime, user_id: int | None, detail: str = "") -> datetime:
    """Put the first team on the clock (inside the caller's transaction). Returns the first deadline."""
    if not conn.execute("SELECT 1 FROM draft_ranks WHERE draft_id = ? LIMIT 1", (d["id"],)).fetchone():
        rank_by_adp(conn, d["id"])
    deadline = now + timedelta(seconds=d["seconds_per_pick"])
    conn.execute("UPDATE drafts SET status = 'live', started_at = ?, current_pick = 1, pick_deadline = ? WHERE id = ?",
                 (iso(now), iso(deadline), d["id"]))
    conn.execute("UPDATE leagues SET status = 'drafting' WHERE id = ?", (league_id,))
    conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'draft.start', ?)", (league_id, user_id, detail))
    return deadline


def start(conn: sqlite3.Connection, league_id: int, user_id: int, now: datetime) -> dict:
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        d = _draft(conn, league_id)
        _need_setup(d)
        deadline = _begin(conn, d, league_id, now, user_id)
    return {"status": "live", "pick_deadline": iso(deadline)}


def start_if_due(conn: sqlite3.Connection, league_id: int, now: datetime) -> bool:
    """Start a draft still in setup once its scheduled start time has come. The first clock runs from now, so a server that
    was down at the start time doesn't hand the first teams expired clocks. Safe to call any time, any number of times."""
    d = conn.execute("SELECT * FROM drafts WHERE league_id = ?", (league_id,)).fetchone()
    if d is None or d["status"] != "setup" or not d["scheduled_at"] or parse_iso(d["scheduled_at"]) > now:
        return False
    with transaction(conn):
        d = _draft(conn, league_id)
        if d["status"] != "setup" or not d["scheduled_at"] or parse_iso(d["scheduled_at"]) > now:
            return False  # another request got here first, or the time changed
        _begin(conn, d, league_id, now, None, "scheduled")
    return True


def pause(conn: sqlite3.Connection, league_id: int, user_id: int, now: datetime) -> dict:
    require_commissioner(conn, league_id, user_id)
    advance(conn, league_id, now)
    with transaction(conn):
        d = _draft(conn, league_id)
        if d["status"] != "live":
            raise LeagueError("the draft isn't live", 409)
        left = max((parse_iso(d["pick_deadline"]) - now).total_seconds(), 0.0)
        conn.execute("UPDATE drafts SET status = 'paused', paused_remaining = ?, pick_deadline = NULL WHERE id = ?", (left, d["id"]))
    return {"status": "paused", "seconds_left": round(left, 1)}


def resume(conn: sqlite3.Connection, league_id: int, user_id: int, now: datetime) -> dict:
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        d = _draft(conn, league_id)
        if d["status"] != "paused":
            raise LeagueError("the draft isn't paused", 409)
        deadline = now + timedelta(seconds=d["paused_remaining"] or d["seconds_per_pick"])
        conn.execute("UPDATE drafts SET status = 'live', pick_deadline = ?, paused_remaining = NULL WHERE id = ?", (iso(deadline), d["id"]))
    return {"status": "live", "pick_deadline": iso(deadline)}


def autodraft_teams(conn: sqlite3.Connection, draft_id: int) -> list[int]:
    return [r[0] for r in conn.execute("SELECT team_id FROM draft_autodraft WHERE draft_id = ? ORDER BY team_id", (draft_id,))]


def _due(conn: sqlite3.Connection, d: sqlite3.Row | None, now: datetime) -> datetime | None:
    """When the pick on the clock is to be made automatically: its deadline once that has passed, or now when its team is
    on autodraft. None while it is still a manager's to make."""
    if d is None or d["status"] != "live":
        return None
    deadline = parse_iso(d["pick_deadline"])
    if deadline <= now:
        return deadline
    on = conn.execute("""SELECT 1 FROM draft_picks k JOIN draft_autodraft a ON a.draft_id = k.draft_id AND a.team_id = k.team_id
                         WHERE k.draft_id = ? AND k.pick_no = ?""", (d["id"], d["current_pick"])).fetchone()
    return now if on else None


def advance(conn: sqlite3.Connection, league_id: int, now: datetime) -> int:
    """Make the automatic pick for every expired clock and every team on autodraft. Returns picks made. Safe to call any
    time, any number of times. After downtime it catches up pick by pick, each new deadline chained from the last, so timing
    stays fair."""
    made = 0
    while True:
        d = conn.execute("SELECT * FROM drafts WHERE league_id = ?", (league_id,)).fetchone()
        if _due(conn, d, now) is None:
            return made
        with transaction(conn):
            d = _draft(conn, league_id)
            at = _due(conn, d, now)
            if at is None:
                return made  # another request got here first
            pick = conn.execute("SELECT * FROM draft_picks WHERE draft_id = ? AND pick_no = ?", (d["id"], d["current_pick"])).fetchone()
            player_id = choose_auto(conn, d, pick["team_id"])
            if player_id is None:
                raise LeagueError("no legal player is left to auto-pick", 409)
            _execute_pick(conn, _league(conn, league_id), d, pick, player_id, at, auto=True, user_id=None,
                          next_deadline=at + timedelta(seconds=d["seconds_per_pick"]))
        made += 1


def set_autodraft(conn: sqlite3.Connection, league_id: int, user_id: int, team_id: int, on: bool, now: datetime) -> dict:
    """Turn a team's autodraft on or off (its owner or the commissioner). Turned on while the team is on the clock, it picks now."""
    role = require_member(conn, league_id, user_id)
    team = team_row(conn, league_id, team_id)
    if role != "commissioner" and team["user_id"] != user_id:
        raise LeagueError("you can only change your own team's autodraft", 403)
    with transaction(conn):
        d = _draft(conn, league_id)
        if d["status"] == "complete":
            raise LeagueError("the draft is over", 409)
        if on:
            conn.execute("INSERT OR IGNORE INTO draft_autodraft VALUES (?, ?)", (d["id"], team_id))
        else:
            conn.execute("DELETE FROM draft_autodraft WHERE draft_id = ? AND team_id = ?", (d["id"], team_id))
    advance(conn, league_id, now)
    return {"team_id": team_id, "on": on}


# -- picking ------------------------------------------------------------------------------------------------------------------------


def _roster_needs(conn: sqlite3.Connection, league_id: int, entries: list[dict]) -> dict[str, int]:
    """Starter slots (excluding FLEX) this roster can't yet fill."""
    counts, have = slot_counts(conn, league_id), {}
    for e in entries:
        have[e["position"]] = have.get(e["position"], 0) + 1
    return {pos: counts.get(pos, 0) - have.get(pos, 0) for pos in STARTER_ORDER if pos != "FLEX"
            if counts.get(pos, 0) - have.get(pos, 0) > 0}


def assign_slots(players: list[dict], counts: dict[str, int], score: dict[int, float],
                 elig: dict[str, set[str] | None] | None = None) -> dict[int, str] | None:
    """Give every player a slot, best-ranked first into the specific starting slots, then FLEX, then the bench.
    None if they don't all fit (IR is never used in the draft)."""
    ranked = sorted(players, key=lambda p: (-score.get(p["player_id"], 0), p["name"], p["player_id"]))
    out: dict[int, str] = {}
    for slot in STARTER_ORDER:
        for _ in range(counts.get(slot, 0)):
            pick = next((p for p in ranked if p["player_id"] not in out and p["position"] in (elig or SLOT_ELIGIBILITY)[slot]), None)
            if pick:
                out[pick["player_id"]] = slot
    bench = counts.get("BE", 0)
    for p in ranked:
        if p["player_id"] not in out:
            if bench <= 0:
                return None
            out[p["player_id"]], bench = "BE", bench - 1
    return out


def _scores(conn: sqlite3.Connection, draft_id: int) -> dict[int, float]:
    return {r["player_id"]: r["score"] for r in conn.execute("SELECT player_id, score FROM draft_ranks WHERE draft_id = ?", (draft_id,))}


def _counts(conn: sqlite3.Connection, league_id: int) -> dict[str, int]:
    return {s: n for s, n in slot_counts(conn, league_id).items() if s != "IR"}


def _legal_for(conn: sqlite3.Connection, league_id: int, draft_id: int, entries: list[dict], player: dict) -> str | None:
    """Why `player` can't join this roster, or None if he can: the whole roster must still fit the slots, and no position
    may go over its limit because of him."""
    counts = _counts(conn, league_id)
    if assign_slots(entries + [player], counts, _scores(conn, draft_id), eligibility(conn, league_id)) is None:
        return "no roster spot for him"
    return "; ".join(roster_problems(entries + [player], counts, position_limits(conn, league_id), before=entries)) or None


def choose_auto(conn: sqlite3.Connection, draft: sqlite3.Row, team_id: int) -> int | None:
    """The auto-pick: the team's queue first, then its own pre-draft rankings, otherwise the best-ranked legal player. Near the end of the draft it only
    considers positions the team still needs to fill a starting slot, so nobody finishes without a kicker."""
    league_id = draft["league_id"]
    entries = team_roster(conn, league_id, team_id)
    needs = _roster_needs(conn, league_id, entries)
    left = conn.execute("SELECT COUNT(*) FROM draft_picks WHERE draft_id = ? AND team_id = ? AND player_id IS NULL",
                        (draft["id"], team_id)).fetchone()[0]
    must_fill = left <= sum(needs.values())

    def ok(p: dict) -> bool:
        return (not must_fill or p["position"] in needs) and _legal_for(conn, league_id, draft["id"], entries, p) is None

    for r in conn.execute(
        f"""SELECT p.id AS player_id, p.name, p.position, p.nfl_team FROM draft_queue q JOIN players p ON p.id = q.player_id
            WHERE q.draft_id = ? AND q.team_id = ? AND {POOL_SQL}
              AND {TAKEN}
            ORDER BY q.position""", (draft["id"], team_id, draft["id"], league_id)):
        if ok(dict(r)):
            return r["player_id"]
    for r in conn.execute(                                       # then the manager's own pre-draft board
        f"""SELECT p.id AS player_id, p.name, p.position, p.nfl_team FROM draft_rankings m JOIN players p ON p.id = m.player_id
            WHERE m.team_id = ? AND {POOL_SQL} AND {TAKEN} ORDER BY m.rank""", (team_id, draft["id"], league_id)):
        if ok(dict(r)):
            return r["player_id"]
    for r in conn.execute(
        f"""SELECT p.id AS player_id, p.name, p.position, p.nfl_team FROM players p
            LEFT JOIN draft_ranks k ON k.draft_id = ? AND k.player_id = p.id
            WHERE {POOL_SQL}
              AND {TAKEN}
            ORDER BY k.overall_rank IS NULL, k.overall_rank, p.name, p.id""", (draft["id"], draft["id"], league_id)):
        if ok(dict(r)):
            return r["player_id"]
    return None


def _execute_pick(conn: sqlite3.Connection, lg: sqlite3.Row, d: sqlite3.Row, pick: sqlite3.Row, player_id: int,
                  at: datetime, *, auto: bool, user_id: int | None, next_deadline: datetime | None) -> None:
    """Record a pick and put the player on the roster. Caller holds the transaction and has validated the player."""
    player = conn.execute("SELECT id AS player_id, name, position, nfl_team FROM players WHERE id = ?", (player_id,)).fetchone()
    conn.execute("UPDATE draft_picks SET player_id = ?, picked_at = ?, auto = ?, by_user_id = ? WHERE draft_id = ? AND pick_no = ?",
                 (player_id, iso(at), int(auto), user_id, d["id"], pick["pick_no"]))
    conn.execute("INSERT INTO roster_entries (league_id, team_id, player_id, slot, acquired_via, acquired_at) VALUES (?, ?, ?, 'BE', 'draft', ?)",
                 (lg["id"], pick["team_id"], player_id, iso(at)))
    auto_lineup(conn, lg["id"], pick["team_id"], d["id"])
    conn.execute("DELETE FROM draft_queue WHERE draft_id = ? AND player_id = ?", (d["id"], player_id))
    log_transaction(conn, lg["id"], at, "draft", pick["team_id"], user_id,
                    {"pick_no": pick["pick_no"], "round": pick["round"], "auto": auto,
                     "player": {"player_id": player_id, "name": player["name"], "position": player["position"]}})
    total = conn.execute("SELECT COUNT(*) FROM draft_picks WHERE draft_id = ?", (d["id"],)).fetchone()[0]
    if pick["pick_no"] >= total:
        conn.execute("UPDATE drafts SET status = 'complete', completed_at = ?, current_pick = ?, pick_deadline = NULL WHERE id = ?",
                     (iso(at), total, d["id"]))
        conn.execute("UPDATE leagues SET status = 'in_season', current_week = 1 WHERE id = ?", (lg["id"],))
        if not conn.execute("SELECT 1 FROM matchups WHERE league_id = ? AND phase = 'regular' LIMIT 1", (lg["id"],)).fetchone():
            from ..matchups.schedule import fill_schedule
            fill_schedule(conn, lg["id"], lg["regular_season_weeks"], seed=lg["id"])
            conn.execute("UPDATE leagues SET schedule_source = 'generated' WHERE id = ?", (lg["id"],))
    else:
        conn.execute("UPDATE drafts SET current_pick = ?, pick_deadline = ? WHERE id = ?",
                     (pick["pick_no"] + 1, iso(next_deadline) if next_deadline else None, d["id"]))


def make_pick(conn: sqlite3.Connection, league_id: int, user_id: int, player_id: int, now: datetime) -> dict:
    """The team on the clock (or the commissioner, for them) drafts a player."""
    advance(conn, league_id, now)
    role = require_member(conn, league_id, user_id)
    with transaction(conn):
        lg, d = _league(conn, league_id), _draft(conn, league_id)
        if d["status"] != "live":
            raise LeagueError("the draft isn't live" if d["status"] != "paused" else "the draft is paused", 409)
        pick = conn.execute("SELECT * FROM draft_picks WHERE draft_id = ? AND pick_no = ?", (d["id"], d["current_pick"])).fetchone()
        if role != "commissioner" and team_row(conn, league_id, pick["team_id"])["user_id"] != user_id:
            raise LeagueError("it isn't your pick", 403)
        p = conn.execute(f"SELECT id AS player_id, name, position, nfl_team FROM players p WHERE p.id = ? AND {POOL_SQL}", (player_id,)).fetchone()
        if p is None:
            raise LeagueError("that player isn't available in the draft", 404)
        if conn.execute("SELECT 1 FROM draft_picks WHERE draft_id = ? AND player_id = ?", (d["id"], player_id)).fetchone()                 or conn.execute("SELECT 1 FROM roster_entries WHERE league_id = ? AND player_id = ?", (league_id, player_id)).fetchone():
            raise LeagueError(f"{p['name']} has already been drafted", 409)
        why = _legal_for(conn, league_id, d["id"], team_roster(conn, league_id, pick["team_id"]), dict(p))
        if why:
            raise LeagueError(f"can't draft {p['name']}: {why}", 409)
        _execute_pick(conn, lg, d, pick, player_id, now, auto=False, user_id=user_id,
                      next_deadline=now + timedelta(seconds=d["seconds_per_pick"]))
    return {"pick_no": pick["pick_no"], "player_id": player_id, "team_id": pick["team_id"]}


def undo_last_pick(conn: sqlite3.Connection, league_id: int, user_id: int, now: datetime) -> dict:
    """Commissioner: take back the most recent pick (a mis-click or a wrong pick for someone). The clock restarts."""
    require_commissioner(conn, league_id, user_id)
    advance(conn, league_id, now)
    with transaction(conn):
        d = _draft(conn, league_id)
        if d["status"] not in ("live", "paused"):
            raise LeagueError("picks can only be undone while the draft is live or paused", 409)
        last = conn.execute("SELECT * FROM draft_picks WHERE draft_id = ? AND player_id IS NOT NULL ORDER BY pick_no DESC LIMIT 1", (d["id"],)).fetchone()
        if last is None:
            raise LeagueError("no picks have been made", 409)
        conn.execute("DELETE FROM roster_entries WHERE league_id = ? AND player_id = ?", (league_id, last["player_id"]))
        auto_lineup(conn, league_id, last["team_id"], d["id"])
        conn.execute("UPDATE draft_picks SET player_id = NULL, picked_at = NULL, auto = 0, by_user_id = NULL WHERE draft_id = ? AND pick_no = ?",
                     (d["id"], last["pick_no"]))
        if d["status"] == "live":
            conn.execute("UPDATE drafts SET current_pick = ?, pick_deadline = ? WHERE id = ?",
                         (last["pick_no"], iso(now + timedelta(seconds=d["seconds_per_pick"])), d["id"]))
        else:
            conn.execute("UPDATE drafts SET current_pick = ?, paused_remaining = ? WHERE id = ?", (last["pick_no"], d["seconds_per_pick"], d["id"]))
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'draft.undo', ?)",
                     (league_id, user_id, json.dumps({"pick_no": last["pick_no"], "player_id": last["player_id"]})))
    return {"undone": last["pick_no"]}


# -- queues ---------------------------------------------------------------------------------------------------------------------------


def queue_for(conn: sqlite3.Connection, league_id: int, user_id: int, team_id: int) -> list[dict]:
    """A queue is private: only its team's owner and the commissioner may read it."""
    role = require_member(conn, league_id, user_id)
    if role != "commissioner" and team_row(conn, league_id, team_id)["user_id"] != user_id:
        raise LeagueError("you can only see your own queue", 403)
    return get_queue(conn, league_id, team_id)


def get_queue(conn: sqlite3.Connection, league_id: int, team_id: int) -> list[dict]:
    d = _draft(conn, league_id)
    return [dict(r) for r in conn.execute(
        """SELECT p.id AS player_id, p.name, p.position, p.nfl_team, q.position AS queue_position FROM draft_queue q
           JOIN players p ON p.id = q.player_id WHERE q.draft_id = ? AND q.team_id = ? ORDER BY q.position""", (d["id"], team_id))]


def set_queue(conn: sqlite3.Connection, league_id: int, user_id: int, team_id: int, player_ids: list[int]) -> list[dict]:
    """Replace a team's queue (its ordered wish list; the auto-pick takes the first player still available)."""
    role = require_member(conn, league_id, user_id)
    team = team_row(conn, league_id, team_id)
    if role != "commissioner" and team["user_id"] != user_id:
        raise LeagueError("you can only edit your own queue", 403)
    with transaction(conn):
        d = _draft(conn, league_id)
        if d["status"] == "complete":
            raise LeagueError("the draft is over", 409)
        if len(set(player_ids)) != len(player_ids) or len(player_ids) > 300:
            raise LeagueError("a player appears twice (or the queue is too long)", 422)
        known = {r[0] for r in conn.execute(f"SELECT p.id FROM players p WHERE {POOL_SQL}")}
        if set(player_ids) - known:
            raise LeagueError("some players aren't in the draft pool", 422)
        conn.execute("DELETE FROM draft_queue WHERE draft_id = ? AND team_id = ?", (d["id"], team_id))
        conn.executemany("INSERT INTO draft_queue VALUES (?, ?, ?, ?)", [(d["id"], team_id, pid, i) for i, pid in enumerate(player_ids, 1)])
    return get_queue(conn, league_id, team_id)


# -- reading ----------------------------------------------------------------------------------------------------------------------------


def available_players(conn: sqlite3.Connection, league_id: int, *, q: str | None = None, position: str | None = None,
                      limit: int = 50, offset: int = 0) -> list[dict]:
    """Undrafted players, best-ranked first, with last season's points and their career (2011 on) per season and per game,
    all under this league's rules."""
    d = _draft(conn, league_id)
    history.ensure_league(conn, league_id)
    prev = _league(conn, league_id)["season"] - 1
    where, args = [POOL_SQL, TAKEN], [d["id"], league_id]
    if q:
        where.append("p.name LIKE ? ESCAPE '\\'")
        args.append("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    if position:
        where.append("p.position = ?")
        args.append(position.upper())
    rows = conn.execute(
        f"""SELECT p.id AS player_id, p.name, p.position, p.nfl_team, p.injury_status, COALESCE(k.score, 0) AS score,
                   k.points, k.games, k.overall_rank, k.pos_rank, h.points AS last_points, h.games AS last_games,
                   c.seasons, c.points AS career_points, c.games AS career_games
            FROM players p LEFT JOIN draft_ranks k ON k.draft_id = ? AND k.player_id = p.id
                 LEFT JOIN player_season_points h ON h.league_id = ? AND h.player_id = p.id AND h.season = ?
                 LEFT JOIN (SELECT player_id, COUNT(*) AS seasons, SUM(points) AS points, SUM(games) AS games
                            FROM player_season_points WHERE league_id = ? GROUP BY player_id) c ON c.player_id = p.id
            WHERE {' AND '.join(where)} ORDER BY k.overall_rank IS NULL, k.overall_rank, p.name, p.id LIMIT ? OFFSET ?""",
        (d["id"], league_id, prev, league_id, *args, limit, offset))
    out = []
    for r in rows:
        x = dict(r)
        x["last_season"] = prev
        x["last_avg"] = round(x["last_points"] / x["last_games"], 2) if x["last_games"] else None
        n, g = x["seasons"] or 0, x["career_games"] or 0
        x["seasons"] = n
        x["pts_per_season"] = round(x["career_points"] / n, 2) if n else None       # career: points a season
        x["avg_per_game"] = round(x["career_points"] / g, 2) if g else None         # career: points a game
        x["games_per_season"] = round(g / n, 2) if n else None                      # career: games a season
        out.append(x)
    return out


def view(conn: sqlite3.Connection, league_id: int, user_id: int, now: datetime) -> dict:
    """The whole draft board in one payload (what the draft room polls). Starts a draft whose time has come and runs the clock first."""
    start_if_due(conn, league_id, now)
    advance(conn, league_id, now)
    require_member(conn, league_id, user_id)
    d = _draft(conn, league_id)
    teams = {r["id"]: dict(r) for r in conn.execute(
        "SELECT id, name, abbrev, logo, owner_name, user_id FROM teams WHERE league_id = ?", (league_id,))}
    picks = conn.execute(
        """SELECT k.pick_no, k.round, k.team_id, k.player_id, k.picked_at, k.auto, p.name, p.position, p.nfl_team
           FROM draft_picks k LEFT JOIN players p ON p.id = k.player_id WHERE k.draft_id = ? ORDER BY k.pick_no""", (d["id"],)).fetchall()
    mine = next((t["id"] for t in teams.values() if t["user_id"] == user_id), None)
    on_clock = next((p for p in picks if p["pick_no"] == d["current_pick"]), None)
    left = None
    if d["status"] == "live":
        left = max((parse_iso(d["pick_deadline"]) - now).total_seconds(), 0.0)
    elif d["status"] == "paused":
        left = d["paused_remaining"]
    return {
        "status": d["status"], "rounds": d["rounds"], "seconds_per_pick": d["seconds_per_pick"], "scheduled_at": d["scheduled_at"],
        "server_time": iso(now), "my_team_id": mine,
        "order": [{**{k: teams[t][k] for k in ("name", "abbrev", "logo", "owner_name")}, "team_id": t} for t in json.loads(d["order_json"])],
        "on_the_clock": None if d["status"] in ("setup", "complete") or on_clock is None else {
            "pick_no": on_clock["pick_no"], "round": on_clock["round"], "team_id": on_clock["team_id"],
            "deadline": d["pick_deadline"], "seconds_left": None if left is None else round(left, 1)},
        "picks": [{"pick_no": p["pick_no"], "round": p["round"], "team_id": p["team_id"], "auto": bool(p["auto"]), "picked_at": p["picked_at"],
                   "player": None if p["player_id"] is None else {"player_id": p["player_id"], "name": p["name"],
                                                                    "position": p["position"], "nfl_team": p["nfl_team"]}} for p in picks],
        "my_queue": get_queue(conn, league_id, mine) if mine else [],
        "slots": _counts(conn, league_id),
        "position_limits": position_limits(conn, league_id),
        "rosters": _rosters(conn, league_id),
        "my_auto_pick": _auto_preview(conn, d, mine),
        "autodraft": autodraft_teams(conn, d["id"]),
    }


def _rosters(conn: sqlite3.Connection, league_id: int) -> dict[str, list[dict]]:
    """{team id: [{player_id, slot, position}]}: where each drafted player sits in his team's lineup right now."""
    out: dict[str, list[dict]] = {}
    for r in conn.execute("""SELECT e.team_id, e.player_id, e.slot, p.position FROM roster_entries e JOIN players p ON p.id = e.player_id
                             WHERE e.league_id = ?""", (league_id,)):
        out.setdefault(str(r["team_id"]), []).append({"player_id": r["player_id"], "slot": r["slot"], "position": r["position"]})
    return out


def _auto_preview(conn: sqlite3.Connection, d: sqlite3.Row, team_id: int | None) -> dict | None:
    """Who the clock would pick for this team right now (queue first, then the best legal player)."""
    if team_id is None or d["status"] not in ("setup", "live", "paused"):
        return None
    pid = choose_auto(conn, d, team_id)
    if pid is None:
        return None
    p = conn.execute("SELECT id AS player_id, name, position, nfl_team FROM players WHERE id = ?", (pid,)).fetchone()
    return dict(p)


# -- the first lineup -----------------------------------------------------------------------------------------------------------------------


def auto_lineup(conn: sqlite3.Connection, league_id: int, team_id: int, draft_id: int | None = None) -> dict:
    """Put each player in the best slot: highest-ranked eligible players start, the rest sit. Ranks come from the draft's
    last-season points (players with none rank equal, by name). Runs after every pick so slots are always a legal fit."""
    if draft_id is None:
        d = conn.execute("SELECT id FROM drafts WHERE league_id = ?", (league_id,)).fetchone()
        draft_id = d["id"] if d else None
    entries = team_roster(conn, league_id, team_id)
    assigned = assign_slots(entries, _counts(conn, league_id), _scores(conn, draft_id) if draft_id else {}, eligibility(conn, league_id))
    if assigned is None:
        raise LeagueError("this roster doesn't fit the lineup slots", 409)
    for pid, slot in assigned.items():
        conn.execute("UPDATE roster_entries SET slot = ? WHERE league_id = ? AND player_id = ?", (slot, league_id, pid))
    return {"starters": sum(1 for s in assigned.values() if s != "BE")}


# -- the clock loop ------------------------------------------------------------------------------------------------------------------------


def tick(db_path, now: datetime) -> int:
    """Start every draft whose scheduled time has come, then run the pick clock for every live draft. One short-lived
    connection per call. Returns the picks made."""
    from ..db import connect
    conn = connect(db_path)
    try:
        for r in conn.execute("SELECT league_id FROM drafts WHERE status = 'setup' AND scheduled_at IS NOT NULL").fetchall():
            start_if_due(conn, r["league_id"], now)
        return sum(advance(conn, r["league_id"], now) for r in conn.execute("SELECT league_id FROM drafts WHERE status = 'live'").fetchall())
    finally:
        conn.close()


async def run_draft_clock(db_path, clock, interval: float = 2.0) -> None:
    import asyncio
    import logging
    log = logging.getLogger("draft")
    while True:
        try:
            made = await asyncio.to_thread(tick, db_path, clock())
            if made:
                log.info("draft clock made %s auto-pick(s)", made)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("draft clock tick failed; will retry")
        await asyncio.sleep(interval)
