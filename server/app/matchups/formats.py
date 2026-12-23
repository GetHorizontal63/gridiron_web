"""Regular-season schedule formats: how often each pair of teams meets, given the league's divisions.

Every format except `auto` works the same way. It sets a target number of meetings for each pair of teams, then builds
the season one week at a time. Each week is a pairing of every team, chosen to cut the biggest shortfalls against the
targets. A pair already at its target, or one that met the week before, is avoided. That copes with any layout: 1 to 8
or more divisions, divisions of different sizes, any season length. Played weeks count towards the targets, so
rebuilding mid-season carries on from where the season is. Pure: no database.
"""

from __future__ import annotations

import itertools
import math
import random
from collections import Counter

FORMATS = [
    {"key": "auto", "name": "Classic",
     "about": "A double round-robin inside each division when the divisions allow it; otherwise everyone plays everyone in turn."},
    {"key": "balanced", "name": "Balanced",
     "about": "Everyone plays everyone as evenly as the season allows. Divisions only decide playoff places."},
    {"key": "division_only", "name": "Division only",
     "about": "Teams play only their own division, as many times as the season needs."},
    {"key": "division_double", "name": "Division twice",
     "about": "Division rivals twice. The other weeks are spread evenly over the rest of the league."},
    {"key": "division_triple", "name": "Division three times",
     "about": "Division rivals three times, for small divisions. The other weeks are spread over the rest of the league."},
    {"key": "rivalry_finish", "name": "Rivalry finish",
     "about": "Division rivals twice, with every division game saved for the end of the regular season."},
]
KEYS = {f["key"] for f in FORMATS}
_MULTIPLIER = {"division_double": 2, "division_triple": 3, "rivalry_finish": 2}


def pair(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def check(fmt: str, sizes: list[int], weeks: int) -> str | None:
    """Why `fmt` can't be used with divisions of these sizes over `weeks` weeks, or None when it can."""
    if fmt not in KEYS:
        return f"unknown schedule format {fmt!r}"
    if fmt in ("auto", "balanced"):
        return None
    if len(sizes) < 2 and fmt != "division_only":
        return "needs at least two divisions"
    if fmt == "division_only":
        if any(s % 2 or s < 2 for s in sizes):
            return "needs an even number of teams in every division"
        return None
    m = _MULTIPLIER[fmt]
    worst = max(sizes)
    if m * (worst - 1) > weeks:
        return f"a division of {worst} needs {m * (worst - 1)} weeks for its own games; the season has {weeks}"
    return None


def targets(teams: list[int], div_of: dict[int, int], weeks: int, fmt: str) -> dict[tuple[int, int], float]:
    """How many times each pair should meet over the season (fractions are fine: the builder rounds as it goes)."""
    n = len(teams)
    size = Counter(div_of[t] for t in teams)
    out = {}
    for a, b in itertools.combinations(teams, 2):
        same = div_of[a] == div_of[b]
        if fmt in ("auto", "balanced"):
            t = weeks / (n - 1)
        elif fmt == "division_only":
            t = weeks / (size[div_of[a]] - 1) if same else 0.0
        else:
            m = _MULTIPLIER[fmt]
            if same:
                t = float(m)
            else:
                def rate(x):
                    others = n - size[div_of[x]]
                    return max(weeks - m * (size[div_of[x]] - 1), 0) / others if others else 0.0
                t = (rate(a) + rate(b)) / 2
        out[pair(a, b)] = t
    return out


def _matching(teams: list[int], score) -> list[tuple[int, int]]:
    """A pairing of every team with a high total score: greedy, then swap partners between two games while that helps."""
    ranked = sorted(itertools.combinations(teams, 2), key=lambda p: -score(*p))
    free, games = set(teams), []
    for a, b in ranked:
        if a in free and b in free:
            games.append((a, b))
            free -= {a, b}
    improved = True
    while improved:
        improved = False
        for i, j in itertools.combinations(range(len(games)), 2):
            (a, b), (c, d) = games[i], games[j]
            now = score(a, b) + score(c, d)
            alt = max(((a, c), (b, d)), ((a, d), (b, c)), key=lambda o: score(*o[0]) + score(*o[1]))
            if score(*alt[0]) + score(*alt[1]) > now + 1e-9:
                games[i], games[j] = alt
                improved = True
    return [pair(a, b) for a, b in games]


def build(teams: list[int], div_of: dict[int, int], total_weeks: int, open_weeks: list[int],
          played: dict[int, list[tuple[int, int]]], fmt: str, rng: random.Random) -> dict[int, list[tuple[int, int]]]:
    """Pairings for every week in `open_weeks`. `played` holds the weeks already fixed (they count towards the targets)."""
    if len(teams) % 2:
        raise ValueError("a schedule needs an even number of teams")
    want = targets(teams, div_of, total_weeks, "balanced" if fmt == "auto" else fmt)
    used: Counter = Counter()
    for games in played.values():
        for a, b in games:
            used[pair(a, b)] += 1
    size = Counter(div_of[t] for t in teams)
    # rivalry finish: each team's division games fill the last weeks of the season
    finish = {t: total_weeks - _MULTIPLIER.get(fmt, 0) * (size[div_of[t]] - 1) for t in teams}
    noise = {p: rng.random() * 0.01 for p in want}
    out: dict[int, list[tuple[int, int]]] = {}
    last = set(played.get(min(open_weeks) - 1, [])) if open_weeks else set()
    for week in sorted(open_weeks):
        def score(a, b, week=week):
            p = pair(a, b)
            s = want[p] - used[p] + noise[p]
            if used[p] >= math.ceil(want[p] - 1e-9):
                s -= 5                                    # already met as often as planned
            if p in last:
                s -= 0.75                                 # no rematch the very next week
            same = div_of[a] == div_of[b]
            if fmt == "division_only" and not same:
                s -= 100
            if fmt == "rivalry_finish":
                late = week > finish[a] and week > finish[b]
                if same != late:
                    s -= 10
            return s
        games = _matching(teams, score)
        for p in games:
            used[p] += 1
        out[week] = games
        last = set(games)
    return out
