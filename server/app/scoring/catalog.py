"""Every scoring rule a league can configure, with ESPN's stat id and the league's real default.

Defaults are the league's actual ESPN scoring, verified against ESPN's own recorded points: ESPN's
per-player stat counts times these weights reproduce every scored player-game for 2022-2025 (and 2026
weeks 1-2), so the *values* are exact. `support` says how well *this app* can recompute the underlying
stat from public NFL game data:

  exact        matches ESPN's own stat count on essentially every game
  approx       computed from box score/play text and usually right, sometimes off by one event
  unsupported  ESPN counts it but we can't derive it from game data yet; listed so nothing is hidden,
               ignored by the engine

Keys are "group.Name" so they read naturally in the settings UI. A rule must be listed here to be
editable, which stops a typo from creating a rule that silently never scores anything.
"""

from __future__ import annotations

from dataclasses import dataclass

GROUPS = ("passing", "rushing", "receiving", "kicking", "punting", "defense", "coach", "misc")


@dataclass(frozen=True)
class Rule:
    key: str
    default: float
    kind: str = "points"  # 'points' (per event / tier) or 'per_unit' (points per yard)
    support: str = "exact"
    espn_stat: int | None = None
    note: str = ""


def _tiers(prefix: str, labels: list[str], values: list[float], stats: list[int | None], support: str, note: str, sep: str = " "):
    return [Rule(f"{prefix}{sep}{lab}", v, "points", support, s, note) for lab, v, s in zip(labels, values, stats)]


_PA = ["0", "1-6", "7-13", "14-17", "18-21", "22-27", "28-34", "35-45", "46+"]
_YA = ["0-99", "100-199", "200-299", "300-349", "350-399", "400-449", "450-499", "500-549", "550+"]
_MARGIN = ["Win by 25+", "Win by 20-24", "Win by 15-19", "Win by 10-14", "Win by 5-9", "Win by 1-4",
           "Loss by 1-4", "Loss by 5-9", "Loss by 10-14", "Loss by 15-19", "Loss by 20-24", "Loss by 25+"]

RULES: list[Rule] = [
    Rule("passing.Pass Yards", 0.07, "per_unit", espn_stat=3),
    Rule("passing.Pass TD", 6, espn_stat=4),
    Rule("passing.Interception", -1, espn_stat=20),
    Rule("passing.2PT Pass", 2, espn_stat=19),
    Rule("rushing.Rush Yards", 0.1, "per_unit", espn_stat=24),
    Rule("rushing.Rush TD", 6, espn_stat=25),
    Rule("rushing.2PT Rush", 2, espn_stat=26),
    Rule("receiving.Rec Yards", 0.1, "per_unit", espn_stat=42),
    Rule("receiving.Rec TD", 6, espn_stat=43),
    Rule("receiving.2PT Rec", 2, espn_stat=44),
    Rule("receiving.Reception", 1, espn_stat=53),
    Rule("kicking.FG Made 0-39", 3, espn_stat=80),
    Rule("kicking.FG Made 40-49", 4, espn_stat=77),
    Rule("kicking.FG Made 50+", 5, espn_stat=198, note="ESPN splits this into 50-59 (198) and 60+ (201), both worth 5"),
    Rule("kicking.FG Missed", -1, espn_stat=85),
    Rule("kicking.PAT Made", 1, espn_stat=86),
    Rule("kicking.PAT Missed", 0, espn_stat=88),
    Rule("punting.Punt", 0.5, espn_stat=138, note="per punt"),
    Rule("punting.Punt Inside 20", 2, espn_stat=141),
    Rule("punting.Punt Inside 10", 3, support="approx", espn_stat=140,
         note="ESPN uses the ball's final spot; we read it from play text, right about 85-90% of games"),
    Rule("punting.Fair Catch", 1, espn_stat=146),
    Rule("punting.Gross Average 44+", 3, espn_stat=148, note="one band per game, by the punter's gross average: 44.0 or more"),
    Rule("punting.Gross Average 42-44", 2, espn_stat=149, note="gross average from 42.0 up to 44.0"),
    Rule("punting.Gross Average 40-42", 1, espn_stat=150, note="gross average from 40.0 up to 42.0"),
    Rule("punting.Blocked Punt", -2, support="approx", espn_stat=142),
    Rule("defense.Sack", 1, support="approx", espn_stat=99),
    Rule("defense.Interception", 2, espn_stat=95),
    Rule("defense.Fumble Recovery", 2, support="approx", espn_stat=96),
    Rule("defense.Forced Fumble", 1, support="approx", espn_stat=106, note="read from play text; misses some"),
    Rule("defense.Blocked Kick", 2, support="approx", espn_stat=97),
    Rule("defense.Safety", 2, espn_stat=98),
    Rule("defense.Interception Return TD", 6, espn_stat=103),
    Rule("defense.Fumble Return TD", 6, support="approx", espn_stat=104),
    Rule("defense.Blocked Kick Return TD", 6, support="unsupported", espn_stat=93),
    Rule("defense.Kick Return Yards per 25", 1, espn_stat=117, note="1 point per full 25 kick-return yards by the team"),
    Rule("defense.Punt Return Yards per 25", 1, espn_stat=119, note="1 point per full 25 punt-return yards by the team"),
    *_tiers("defense.Points Allowed", _PA, [5, 4, 3, 1, 0, 0, -1, -3, -5],
            [89, 90, 91, 92, None, None, 123, 124, 125], "approx",
            "excludes points the opposing defense/special teams scored; right in ~97% of games"),
    *_tiers("defense.Yards Allowed", _YA, [5, 3, 2, 0, -1, -3, -5, -6, -7],
            [128, 129, 130, 131, 132, 133, 134, 135, 136], "exact", "total yards allowed"),
    *_tiers("coach", _MARGIN, [3, 3, 2, 2, 1, 1, -1, -1, -2, -2, -3, -3],
            [161, 162, 163, 164, 165, 166, 167, 168, 169, 170, 171, 172], "exact",
            "2026 values (ESPN's 2022-2025 coach rules were different); 25+ tiers assumed to match 20-24", sep="."),
    Rule("misc.Fumble Lost", -2, espn_stat=72),
    Rule("misc.Return TD", 6, espn_stat=101, note="kick or punt return TD; ESPN stats 101/102. Also scores for the returner's D/ST"),
    Rule("misc.Fumble Recovery TD", 6, support="unsupported", espn_stat=63),
    # not an ESPN or Sleeper rule: off (0) until a commissioner sets it; negative takes points away
    Rule("misc.Penalty", 0, support="approx", note="each accepted penalty called on the player (play-by-play)"),
    Rule("misc.Penalty Yards", 0, "per_unit", support="approx",
         note="points per yard of accepted penalties called on the player, e.g. -0.1: a 10-yard holding costs 1 point"),
    Rule("defense.Penalty", 0, support="approx", note="each accepted penalty on the team's defense or special teams"),
    Rule("defense.Penalty Yards", 0, "per_unit", support="approx",
         note="points per yard of accepted penalties on the team's defense or special teams, e.g. -0.1"),
]
NEGATIVE_PER_UNIT = frozenset({"misc.Penalty Yards", "defense.Penalty Yards"})   # per-yard rules that take points away

BY_KEY: dict[str, Rule] = {r.key: r for r in RULES}
CATEGORIES: frozenset[str] = frozenset(BY_KEY)
DEFAULTS: dict[str, float] = {r.key: float(r.default) for r in RULES}

MAX_POINTS = 200.0  # sanity bound on any single points rule
MAX_PER_UNIT = 1.0  # points per yard


def kind(category: str) -> str:
    return BY_KEY[category].kind if category in BY_KEY else "points"


def split(category: str) -> tuple[str, str]:
    group, _, name = category.partition(".")
    return group, name


def validate_points(category: str, points: float) -> str | None:
    """Returns an error message, or None if `points` is acceptable for `category`."""
    if category not in CATEGORIES:
        return f"unknown scoring category {category!r}"
    if isinstance(points, bool) or not isinstance(points, (int, float)) or points != points or points in (
        float("inf"), float("-inf")
    ):
        return f"{category}: points must be a finite number"
    if category in NEGATIVE_PER_UNIT:
        if not -MAX_PER_UNIT <= points <= 0:
            return f"{category}: points per yard must be between -{MAX_PER_UNIT:g} and 0"
    elif kind(category) == "per_unit":
        if not 0 <= points <= MAX_PER_UNIT:
            return f"{category}: points per yard must be between 0 and {MAX_PER_UNIT:g}"
    elif abs(points) > MAX_POINTS:
        return f"{category}: points must be between -{MAX_POINTS:g} and {MAX_POINTS:g}"
    if round(points, 2) != points:
        return f"{category}: use at most 2 decimal places"
    return None
