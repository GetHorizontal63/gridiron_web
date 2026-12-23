"""Fantasy scoring: turn raw stat lines into points using a league's rules.

Pure functions, no I/O. `rules` maps category ("passing.Pass TD") to its value for the week being
scored (see service.rules_at). Each function returns (total, lines) where lines explains the total:
[{"category", "qty", "points"}], so the UI can show a breakdown and disputes can be settled.

Three kinds of scoring entity, matching ESPN's positions:
  player_points  QB/RB/WR/TE/K/P, from a PlayerGameStats.stats dict (categories are applied by
                 which stats are present, so a kicker's field goals score without a position check)
  dst_points     a team defense/special teams, from TeamGameStats.stats
  coach_points   a head coach, from TeamGameStats.stats (scored on margin of victory)

Conventions, each checked against ESPN's recorded points (see tools/validate_scoring.py):
  * "per_unit" rules are points per yard (0.07 x 327 passing yards = 22.89).
  * Tiered rules (points/yards allowed, coach margin) pay exactly one tier.
  * Points are rounded to 2 decimals per line and in total.
  * Categories with no data in `stats`, or missing from `rules`, contribute nothing.
"""

from __future__ import annotations

import re

Line = dict  # {"category": str, "qty": float, "points": float}

_PLAYER_COUNTING: dict[str, tuple[str, ...]] = {
    "passing.Pass TD": ("pass_td",),
    "passing.Interception": ("pass_int",),
    "passing.2PT Pass": ("pass_2pt",),
    "rushing.Rush TD": ("rush_td",),
    "rushing.2PT Rush": ("rush_2pt",),
    "receiving.Rec TD": ("rec_td",),
    "receiving.2PT Rec": ("rec_2pt",),
    "receiving.Reception": ("rec",),
    "kicking.FG Made 0-39": ("fg_0_39",),
    "kicking.FG Made 40-49": ("fg_40_49",),
    "kicking.FG Made 50+": ("fg_50p",),
    "kicking.FG Missed": ("fg_miss",),
    "kicking.PAT Made": ("xpm",),
    "punting.Punt": ("punts",),
    "punting.Punt Inside 20": ("punt_in20",),
    "punting.Punt Inside 10": ("punt_in10",),
    "punting.Fair Catch": ("punt_fc",),
    "punting.Blocked Punt": ("punt_blocked",),
    "misc.Fumble Lost": ("fum_lost",),
    "misc.Return TD": ("kr_td", "pr_td"),
    "misc.Penalty": ("pen",),
}

_PER_UNIT = {  # rule -> stat holding the yardage
    "passing.Pass Yards": "pass_yd",
    "rushing.Rush Yards": "rush_yd",
    "receiving.Rec Yards": "rec_yd",
    "misc.Penalty Yards": "pen_yd",
}

_DST_COUNTING: dict[str, tuple[str, ...]] = {
    "defense.Sack": ("sack",),
    "defense.Interception": ("int",),
    "defense.Fumble Recovery": ("fum_rec",),
    "defense.Forced Fumble": ("ff",),
    "defense.Blocked Kick": ("blk_kick",),
    "defense.Safety": ("safety",),
    "defense.Interception Return TD": ("int_td",),
    "defense.Fumble Return TD": ("fum_td",),
    "misc.Return TD": ("kr_td", "pr_td"),
    "defense.Penalty": ("dst_pen",),
}

_AVERAGE_BANDS = [("punting.Gross Average 44+", 44.0), ("punting.Gross Average 42-44", 42.0),
                  ("punting.Gross Average 40-42", 40.0)]

_RANGE = re.compile(r"(?P<lo>\d+)(?:(?P<plus>\+)|-(?P<hi>\d+))?$")


def _r(x: float) -> float:
    return round(x + 0.0, 2)  # + 0.0 turns -0.0 into 0.0


def _add(lines: list[Line], category: str, qty: float, points: float, *, always: bool = False) -> None:
    if points and (qty or always):
        lines.append({"category": category, "qty": qty, "points": _r(points)})


def _finish(lines: list[Line]) -> tuple[float, list[Line]]:
    return _r(sum(l["points"] for l in lines)), lines


def _in_range(label: str, value: float) -> bool:
    """Does `value` fall in a tier label like '7-13', '46+' or '0'?"""
    m = _RANGE.match(label)
    if not m:
        return False
    lo = int(m["lo"])
    if m["plus"]:
        return value >= lo
    return lo <= value <= int(m["hi"] if m["hi"] else lo)


def _tier(rules: dict[str, float], prefix: str, value: float) -> tuple[str, float] | None:
    for category, points in rules.items():
        if category.startswith(prefix + " ") and _in_range(category[len(prefix) + 1:], value):
            return category, points
    return None


def player_points(stats: dict[str, float], rules: dict[str, float]) -> tuple[float, list[Line]]:
    """Points for one player's game (offense, kicker, punter, returns, fumbles)."""
    lines: list[Line] = []
    for category, stat in _PER_UNIT.items():
        if category in rules:
            _add(lines, category, stats.get(stat, 0), stats.get(stat, 0) * rules[category])
    for category, keys in _PLAYER_COUNTING.items():
        if category in rules:
            qty = sum(stats.get(k, 0) for k in keys)
            _add(lines, category, qty, qty * rules[category])
    if "kicking.PAT Missed" in rules:
        missed = stats.get("xpa", 0) - stats.get("xpm", 0)
        _add(lines, "kicking.PAT Missed", missed, missed * rules["kicking.PAT Missed"])
    if stats.get("punts", 0) > 0:
        average = stats.get("punt_yd", 0) / stats["punts"]
        for category, low in _AVERAGE_BANDS:  # highest band reached pays, once per game
            if average >= low:
                if category in rules:
                    _add(lines, category, 1, rules[category])
                break
    return _finish(lines)


def dst_points(team: dict[str, float], rules: dict[str, float]) -> tuple[float, list[Line]]:
    """Points for a team defense/special teams game (TeamGameStats.stats)."""
    lines: list[Line] = []
    for category, keys in _DST_COUNTING.items():
        if category in rules:
            qty = sum(team.get(k, 0) for k in keys)
            _add(lines, category, qty, qty * rules[category])
    for category, key in (("defense.Kick Return Yards per 25", "kr_yd"), ("defense.Punt Return Yards per 25", "pr_yd")):
        if category in rules:
            blocks = int(team.get(key, 0) / 25)  # whole blocks of 25, truncating toward zero like ESPN
            _add(lines, category, blocks, blocks * rules[category])
    if "defense.Penalty Yards" in rules:
        _add(lines, "defense.Penalty Yards", team.get("dst_pen_yd", 0), team.get("dst_pen_yd", 0) * rules["defense.Penalty Yards"])
    allowed = team.get("points_allowed_adj", team.get("points_allowed"))
    if allowed is not None and (hit := _tier(rules, "defense.Points Allowed", allowed)):
        _add(lines, hit[0], allowed, hit[1], always=True)  # a shutout (0 allowed) still pays
    yards = team.get("yards_allowed")
    if yards is not None and (hit := _tier(rules, "defense.Yards Allowed", yards)):
        _add(lines, hit[0], yards, hit[1], always=True)
    return _finish(lines)


def coach_points(team: dict[str, float], rules: dict[str, float]) -> tuple[float, list[Line]]:
    """Points for a head coach's game: one tier by margin of victory or defeat."""
    lines: list[Line] = []
    margin = team.get("margin")
    if margin is None and "points_scored" in team and "points_allowed" in team:
        margin = team["points_scored"] - team["points_allowed"]
    if margin:
        prefix = "coach." + ("Win by " if margin > 0 else "Loss by ")
        for category, points in rules.items():
            if category.startswith(prefix) and _in_range(category[len(prefix):], abs(margin)):
                _add(lines, category, abs(margin), points)
                break
    return _finish(lines)
