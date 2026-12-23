"""Building and storing the regular-season schedule.

The league's history is a double round-robin inside each division: every team plays each of its 7 division
rivals twice over 14 weeks, 4 games per division per week and no cross-division games. `generate_pairings`
produces exactly that, filling only the weeks that aren't already decided so played weeks never change.
"""

from __future__ import annotations

import itertools
import json
import random
import sqlite3
from collections import Counter, defaultdict

from ..db import transaction
from ..leagues.service import LeagueError, require_commissioner
from . import formats

MAX_SEARCH_NODES = 400_000


class ScheduleError(LeagueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message, status)


def pair(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def _perfect_matching(free: list[int], usable, rng: random.Random) -> list[tuple[int, int]] | None:
    """A random way to split `free` into pairs using only pairs for which `usable(a, b)` is true, or None."""
    if not free:
        return []
    first, rest = free[0], free[1:]
    partners = rest[:]
    rng.shuffle(partners)
    for p in partners:
        if usable(first, p):
            tail = _perfect_matching([t for t in rest if t != p], usable, rng)
            if tail is not None:
                return [pair(first, p)] + tail
    return None


def generate_pairings(
    teams: list[int], weeks: int, fixed: dict[int, list[tuple[int, int]]], rng: random.Random, meetings: int = 2,
) -> dict[int, list[tuple[int, int]]]:
    """Fill every week in 1..weeks not already in `fixed` so every team plays once each week and each pair of `teams`
    meets `meetings` times, counting the fixed weeks. If the season is shorter than that needs (a 13-week season for 8
    teams, who would need 14 rounds), each team instead skips one rival's second meeting: the pairs that meet once form
    a perfect matching, chosen at random among pairs not already used up by the fixed weeks. Raises ScheduleError if
    the fixed weeks make a valid schedule impossible."""
    n = len(teams)
    if n % 2:
        raise ScheduleError("a division needs an even number of teams")
    per_team_missing = meetings * (n - 1) - weeks  # games each team would play too many in a full round-robin
    if not 0 <= per_team_missing <= n - 1:
        raise ScheduleError(f"{weeks} weeks cannot hold {meetings} meetings between {n} teams")
    capacity = {pair(a, b): meetings for a, b in itertools.combinations(teams, 2)}
    used = defaultdict(int)
    for week, games in fixed.items():
        seen = set()
        for a, b in games:
            if a in seen or b in seen:
                raise ScheduleError(f"a team plays twice in week {week}")
            seen.update((a, b))
            if used[pair(a, b)] >= meetings:
                raise ScheduleError(f"{a} and {b} would meet more than {meetings} times")
            used[pair(a, b)] += 1
    reduced: set[tuple[int, int]] = set()
    for _ in range(per_team_missing):  # one perfect matching of once-only pairs per missing game
        matching = _perfect_matching(list(teams), lambda a, b: pair(a, b) not in reduced
                                     and used[pair(a, b)] < capacity[pair(a, b)], rng)
        if matching is None:
            raise ScheduleError("the weeks already fixed leave no room to shorten the schedule")
        for p in matching:
            capacity[p] -= 1
            reduced.add(p)
    for p, u in used.items():
        capacity[p] -= u
    open_weeks = [w for w in range(1, weeks + 1) if w not in fixed]
    result: dict[int, list[tuple[int, int]]] = {}
    nodes = 0

    def matchings(free: list[int]):
        """Every way to split `free` into pairs that still have meetings left, in randomized order. While a
        matching is yielded its pairs stay deducted from `capacity`, so the search into later weeks sees them
        as used; the deduction is undone when the generator resumes to try the next matching."""
        if not free:
            yield []
            return
        first, rest = free[0], free[1:]
        partners = rest[:]
        rng.shuffle(partners)
        for p in partners:
            if capacity[pair(first, p)] > 0:
                capacity[pair(first, p)] -= 1
                for tail in matchings([t for t in rest if t != p]):
                    yield [pair(first, p)] + tail
                capacity[pair(first, p)] += 1

    def solve(i: int) -> bool:
        nonlocal nodes
        if i == len(open_weeks):
            return True
        for m in matchings(list(teams)):
            nodes += 1
            if nodes > MAX_SEARCH_NODES:
                raise ScheduleError("could not complete the schedule around the weeks already fixed")
            result[open_weeks[i]] = m
            if solve(i + 1):
                return True
        result.pop(open_weeks[i], None)
        return False

    if not solve(0):
        raise ScheduleError("no valid schedule exists around the weeks already fixed")
    return result


def division_teams(conn: sqlite3.Connection, league_id: int) -> dict[int, list[int]]:
    groups: dict[int, list[int]] = defaultdict(list)
    for r in conn.execute("SELECT id, division_id FROM teams WHERE league_id = ? ORDER BY id", (league_id,)):
        if r["division_id"] is None:
            raise ScheduleError("every team must be in a division before a schedule can be built")
        groups[r["division_id"]].append(r["id"])
    return groups


def stored_weeks(conn: sqlite3.Connection, league_id: int) -> dict[int, list[tuple[int, int]]]:
    out: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for r in conn.execute("SELECT week, home_team_id, away_team_id FROM matchups WHERE league_id = ? AND phase = 'regular'",
                          (league_id,)):
        out[r["week"]].append((r["home_team_id"], r["away_team_id"]))
    return out


def fill_schedule(conn: sqlite3.Connection, league_id: int, weeks: int, seed: int, keep_through: int = 0) -> int:
    """Generate every regular-season week after `keep_through` (weeks up to it are kept as stored). Returns games
    written. Caller holds the transaction."""
    conn.execute("DELETE FROM matchups WHERE league_id = ? AND phase = 'regular' AND week > ?", (league_id, keep_through))
    fixed_all = stored_weeks(conn, league_id)
    rng = random.Random(seed)
    planned: dict[int, list[tuple[int, int]]] = defaultdict(list)
    fmt = conn.execute("SELECT schedule_format FROM leagues WHERE id = ?", (league_id,)).fetchone()["schedule_format"]
    if fmt != "auto":
        rows = conn.execute("SELECT id, division_id FROM teams WHERE league_id = ? ORDER BY id", (league_id,)).fetchall()
        div_of = {r["id"]: r["division_id"] or 0 for r in rows}
        problem = formats.check(fmt, list(Counter(div_of.values()).values()), weeks)
        if problem:
            raise ScheduleError(f"{formats_name(fmt)}: {problem}")
        planned = formats.build(list(div_of), div_of, weeks, list(range(keep_through + 1, weeks + 1)), fixed_all, fmt, rng)
        return _write(conn, league_id, planned, keep_through)
    try:
        # each division plays a double round-robin inside itself (the classic layout, when the divisions fit it)
        for division, teams in division_teams(conn, league_id).items():
            in_div = set(teams)
            fixed = {w: [g for g in games if g[0] in in_div] for w, games in fixed_all.items()}
            fixed = {w: g for w, g in fixed.items() if g}
            for week, games in generate_pairings(teams, weeks, fixed, rng).items():
                planned[week].extend(games)
    except (ScheduleError, KeyError):
        # any other shape (odd-sized divisions, short seasons, no divisions, weeks already played across divisions):
        # everyone plays everyone in turn
        planned = league_wide_pairings([r["id"] for r in conn.execute("SELECT id FROM teams WHERE league_id = ? ORDER BY id", (league_id,))],
                                       [w for w in range(keep_through + 1, weeks + 1)], rng)
    return _write(conn, league_id, planned, keep_through)


def formats_name(fmt: str) -> str:
    return next((f["name"] for f in formats.FORMATS if f["key"] == fmt), fmt)


def _write(conn: sqlite3.Connection, league_id: int, planned: dict[int, list[tuple[int, int]]], keep_through: int) -> int:
    written = 0
    for week, games in sorted(planned.items()):
        if week <= keep_through:
            continue
        for a, b in games:
            home, away = pair(a, b)
            conn.execute("INSERT INTO matchups (league_id, week, home_team_id, away_team_id) VALUES (?, ?, ?, ?)",
                         (league_id, week, home, away))
            written += 1
    return written


def league_wide_pairings(teams: list[int], weeks: list[int], rng: random.Random) -> dict[int, list[tuple[int, int]]]:
    """A round-robin over the whole league (the circle method), repeated as often as the season needs, every team
    playing once a week. With an odd number of teams one team sits out each week (a bye)."""
    if len(teams) < 2:
        raise ScheduleError("a schedule needs at least two teams")
    order = teams[:]
    rng.shuffle(order)
    if len(order) % 2:
        order.append(None)                                           # the bye
    n = len(order)
    rounds = []
    for r in range(n - 1):
        games = [(order[i], order[n - 1 - i]) for i in range(n // 2)]
        rounds.append([g for g in games if None not in g])
        order = [order[0]] + [order[-1]] + order[1:-1]               # rotate everyone but the first
    rng.shuffle(rounds)
    return {week: rounds[i % len(rounds)] for i, week in enumerate(weeks)}


def validate_weeks(conn: sqlite3.Connection, league_id: int, payload: dict[int, list[tuple[int, int]]], total_weeks: int) -> None:
    team_ids = {r["id"] for r in conn.execute("SELECT id FROM teams WHERE league_id = ?", (league_id,))}
    for week, games in sorted(payload.items()):
        if not 1 <= week <= total_weeks:
            raise ScheduleError(f"week {week} is outside the {total_weeks}-week regular season")
        seen: list[int] = []
        for a, b in games:
            if a == b:
                raise ScheduleError(f"week {week}: a team cannot play itself")
            for t in (a, b):
                if t not in team_ids:
                    raise ScheduleError(f"week {week}: team {t} is not in this league")
            seen += [a, b]
        if len(seen) != len(set(seen)):
            raise ScheduleError(f"week {week}: a team plays twice")
        if set(seen) != team_ids:
            missing = sorted(team_ids - set(seen))
            raise ScheduleError(f"week {week}: every team must play (missing team ids {missing})")


def import_schedule(
    conn: sqlite3.Connection, league_id: int, user_id: int, payload: dict[int, list[tuple[int, int]]],
) -> dict:
    """Commissioner: replace the schedule for the given weeks (e.g. paste the real one from ESPN). Weeks that have
    started can't be changed."""
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        lg = conn.execute("SELECT locked_week, regular_season_weeks FROM leagues WHERE id = ?", (league_id,)).fetchone()
        started = sorted(w for w in payload if w <= lg["locked_week"])
        if started:
            raise ScheduleError(f"week(s) {started} have already started and can't be changed", 409)
        validate_weeks(conn, league_id, payload, lg["regular_season_weeks"])
        conn.execute("DELETE FROM matchups WHERE league_id = ? AND phase = 'regular' AND week IN (%s)"
                     % ",".join("?" * len(payload)), (league_id, *payload))
        for week, games in payload.items():
            for a, b in games:
                home, away = pair(a, b)
                conn.execute("INSERT INTO matchups (league_id, week, home_team_id, away_team_id) VALUES (?, ?, ?, ?)",
                             (league_id, week, home, away))
        conn.execute("UPDATE leagues SET schedule_source = 'imported' WHERE id = ?", (league_id,))
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'schedule.import', ?)",
                     (league_id, user_id, json.dumps({"weeks": sorted(payload)})))
    return {"weeks": sorted(payload), "games": sum(len(g) for g in payload.values())}


def regenerate_schedule(conn: sqlite3.Connection, league_id: int, user_id: int, seed: int, fmt: str | None = None) -> dict:
    """Commissioner: rebuild every week that hasn't started, keeping played weeks exactly as they are. `fmt` switches
    the league to another schedule format first."""
    require_commissioner(conn, league_id, user_id)
    if fmt is not None and fmt not in formats.KEYS:
        raise ScheduleError(f"unknown schedule format {fmt!r}")
    with transaction(conn):
        lg = conn.execute("SELECT locked_week, regular_season_weeks FROM leagues WHERE id = ?", (league_id,)).fetchone()
        if fmt is not None:
            conn.execute("UPDATE leagues SET schedule_format = ? WHERE id = ?", (fmt, league_id))
        written = fill_schedule(conn, league_id, lg["regular_season_weeks"], seed, keep_through=lg["locked_week"])
        conn.execute("UPDATE leagues SET schedule_source = 'generated' WHERE id = ?", (league_id,))
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'schedule.generate', ?)",
                     (league_id, user_id, json.dumps({"seed": seed, "from_week": lg["locked_week"] + 1})))
    return {"from_week": lg["locked_week"] + 1, "games": written}
