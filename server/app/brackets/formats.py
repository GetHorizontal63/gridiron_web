"""Playoff formats: the commissioner picks a format and options, and this builds every bracket the league plays.

A format is a plain dict (stored as JSON on the league):

  format        top_half | wild_card | play_in | wild_card_play_in | double_elim
  teams         playoff field size (top_half, wild_card, double_elim); for wild_card_play_in, the teams straight in
  auto_per_division, play_in_per_division, pairing ("division" | "cross")    play_in only
  play_in       wild_card_play_in: how many wild cards play in (an even number)
  final_weeks   1 or 2: how many weeks the final lasts
  reset         double_elim: play a second grand final if the losers-bracket champion wins the first
  placement     none | third | all: a third-place game, or a game for every place
  consolation   true: teams outside the playoffs play their own bracket (the winner advances)
  punishment    true: teams outside the playoffs play a bracket where the LOSER advances, to a last place
  consolation_name, punishment_name   what those brackets are called

`layout()` turns a format into brackets: [(key, name, kind, role, games)]. Entrants are named by place ("#2 in a
division", "the 3rd-best division winner"), so a layout can be built before the regular season ends and resolves
once the standings are final. Pure: no database.
"""

from __future__ import annotations

import math

from . import generators as gen
from .engine import BYE, Context, resolve, source_team

LAST_WEEK = 18

FORMATS = [
    {"key": "top_half", "name": "Top half",
     "about": "The best teams by record, seeded 1 to N. The top seeds get byes when the field isn't 2, 4, 8 or 16."},
    {"key": "wild_card", "name": "Division winners and wild cards",
     "about": "Every division winner is in and seeded first. The best of the rest fill the wild-card places."},
    {"key": "play_in", "name": "Division play-in",
     "about": "In each division the top teams go straight in, and the next ones play in, best against worst. "
              "Play-in losers drop to the consolation or punishment bracket."},
    {"key": "wild_card_play_in", "name": "Wild-card play-in",
     "about": "Division winners and the best wild cards go straight in. The next wild cards play in, best against worst."},
    {"key": "double_elim", "name": "Double elimination",
     "about": "A winners and a losers bracket: a team is out only after its second loss."},
]
KEYS = {f["key"] for f in FORMATS}
PLACEMENT = ("none", "third", "all")


class FormatError(ValueError):
    pass


def ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def default(teams: int, divisions: int, auto: int, playin: int) -> dict:
    """The format a league has before the commissioner picks one, from its older playoff settings."""
    base = {"final_weeks": 1, "placement": "none", "consolation": False, "punishment": False,
            "consolation_name": "Consolation", "punishment_name": "Punishment"}
    if divisions == 2 and auto == 2 and playin == 4 and teams == 16:
        return {**base, "format": "play_in", "auto_per_division": 2, "play_in_per_division": 4, "pairing": "cross",
                "placement": "all", "punishment": True, "punishment_name": "Gulag"}
    if auto or playin:
        return {**base, "format": "play_in", "auto_per_division": auto, "play_in_per_division": playin, "pairing": "division"}
    return {**base, "format": "top_half", "teams": max(2, teams // 2)}


def normalize(fmt: dict, teams: int, divisions: int) -> dict:
    """A complete, checked copy of `fmt`. Raises FormatError with a plain explanation."""
    if not isinstance(fmt, dict) or fmt.get("format") not in KEYS:
        raise FormatError("choose a playoff format")
    f = {"final_weeks": 1, "placement": "none", "consolation": False, "punishment": False, "reset": False,
         "consolation_name": "Consolation", "punishment_name": "Punishment", **fmt}
    kind = f["format"]

    def whole(key, lo, hi, what):
        v = f.get(key)
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise FormatError(f"{what} must be a whole number from {lo} to {hi}")
        return v

    whole("final_weeks", 1, 2, "the final's length in weeks")
    if f["placement"] not in PLACEMENT:
        raise FormatError("placement must be none, third or all")
    for k in ("consolation_name", "punishment_name"):
        f[k] = str(f[k] or "").strip()[:30] or {"consolation_name": "Consolation", "punishment_name": "Punishment"}[k]
    f["consolation"], f["punishment"], f["reset"] = bool(f["consolation"]), bool(f["punishment"]), bool(f["reset"])
    if kind in ("top_half", "double_elim"):
        whole("teams", 2 if kind == "top_half" else 3, teams, "the number of playoff teams")
    elif kind == "wild_card":
        if divisions < 2:
            raise FormatError("division winners and wild cards needs at least two divisions")
        whole("teams", divisions, teams, "the number of playoff teams")
    elif kind == "wild_card_play_in":
        if divisions < 2:
            raise FormatError("a wild-card play-in needs at least two divisions")
        whole("teams", divisions, teams, "the number of teams straight in")
        pi = whole("play_in", 2, teams - f["teams"], "the number of play-in teams")
        if pi % 2:
            raise FormatError("the number of play-in teams must be even")
    elif kind == "play_in":
        per = teams // max(divisions, 1)
        a = whole("auto_per_division", 0, per, "teams straight in per division")
        p = whole("play_in_per_division", 0, per - a, "play-in teams per division")
        if p % 2:
            raise FormatError("play-in teams per division must be even")
        if a * divisions + (p // 2) * divisions < 2:
            raise FormatError("the playoffs need at least two teams")
        f["pairing"] = f.get("pairing") if f.get("pairing") in ("division", "cross") else "division"
        if f["pairing"] == "cross" and not (divisions == 2 and a == 2 and p == 4):
            raise FormatError("cross-division play-in pairing needs two divisions, 2 straight in and 4 playing in")
    if kind == "double_elim" and f["placement"] != "none":
        f["placement"] = "none"                                    # the losers bracket already orders the field
    return f


# -- building --------------------------------------------------------------------------------------------------------


def _weeks(start: int, rounds: int, final_weeks: int) -> list[list[int]]:
    out = [[start + i] for i in range(rounds)]
    if rounds and final_weeks == 2:
        out[-1] = [start + rounds - 1, start + rounds]
    return out


def _rounds(n: int) -> int:
    return math.ceil(math.log2(n)) if n > 1 else 0


def _rename_places(games: list[dict], first: int, size: int) -> None:
    """Round names for a placement group playing for places first .. first+size-1."""
    rounds = max(g["round"] for g in games)
    for g in games:
        if g["round"] == rounds:
            g["round_name"] = f"{ordinal(first)} place"
        else:
            g["round_name"] = f"{ordinal(first)}–{ordinal(first + size - 1)} place, round {g['round']}"


def _places(prefix: str, entrants: list[dict], first: int, weeks: list[list[int]]) -> list[dict]:
    """Games for places first .. first+len(entrants)-1: a bracket among the entrants, then the same again for the
    losers of each of its rounds."""
    if len(entrants) < 2:
        return []
    size, rounds = 2 ** _rounds(len(entrants)), _rounds(len(entrants))
    games = gen.single_elimination(prefix, entrants, weeks[:rounds])
    _rename_places(games, first, size)
    out = list(games)
    for r in range(1, rounds):
        losers = [gen.loser(g["key"]) for g in games if g["round"] == r]
        out += _places(f"{prefix}.p{r}", losers, first + size // 2 ** r, weeks[r:])
    return out


def _placement_for(prefix: str, games: list[dict], first: int, weeks: list[list[int]], mode: str) -> list[dict]:
    """Placement games for the teams knocked out of a winner-advances bracket in each round but the last."""
    if mode == "none" or not games:
        return []
    rounds = max(g["round"] for g in games if g["key"].startswith(prefix))
    size = 2 ** rounds
    out = []
    for r in range(1, rounds):
        if mode == "third" and r != rounds - 1:
            continue
        losers = [gen.loser(g["key"]) for g in games if g["round"] == r and g["key"].startswith(prefix)]
        out += _places(f"{prefix}.place{r}", losers, first + size // 2 ** r, weeks[r:])
    return out


def _punishment(prefix: str, pool: list[dict], weeks: list[list[int]], name: str) -> list[dict]:
    """The loser advances. Only the worst teams play (a power of two), so the better ones are safe rather than given byes."""
    p = 2 ** int(math.log2(len(pool)))
    field = pool[-p:]
    rounds = _rounds(p)
    order = gen.standard_order(p)
    games = []
    for i in range(p // 2):
        games.append(gen._game(f"{prefix}.r1.g{i + 1}", 1, "Round 1", i + 1, weeks[0], field[order[2 * i] - 1], field[order[2 * i + 1] - 1]))
    for r in range(2, rounds + 1):
        for j in range(p // 2 ** r):
            games.append(gen._game(f"{prefix}.r{r}.g{j + 1}", r, f"{name} Final" if r == rounds else f"Round {r}", j + 1,
                                   weeks[r - 1], gen.loser(f"{prefix}.r{r - 1}.g{2 * j + 1}"), gen.loser(f"{prefix}.r{r - 1}.g{2 * j + 2}")))
    if rounds == 1:
        games[0]["round_name"] = f"{name} Final"
    return games


def layout(fmt: dict, division_ids: list[int], teams: int, regular_weeks: int) -> list[tuple]:
    """Every bracket for a normalized format: [(key, name, kind, role, games)]. Raises FormatError when it doesn't fit."""
    kind, D = fmt["format"], len(division_ids)
    start = regular_weeks + 1
    rank = gen.division_rank
    out: list[tuple] = []
    pool: list[dict] = []           # teams outside the playoffs, best first (sources)
    pool_after_week = start         # first week every pool team is known

    if kind == "double_elim":
        n = fmt["teams"]
        R = _rounds(n)
        wb = [[start + k] for k in range(R)]
        lb = [[start + 1 + j] for j in range(2 * (R - 1))]
        final = [start + 2 * R - 1] if R > 1 else [start + 1]
        if fmt["final_weeks"] == 2:
            final = [final[0], final[0] + 1]
        reset = [final[-1] + 1] if fmt["reset"] else None
        try:
            games = gen.double_elimination("champ", [{"kind": "overall_rank", "rank": i} for i in range(1, n + 1)],
                                           wb, lb, final, reset=fmt["reset"], reset_weeks=reset)
        except gen.BracketError as e:
            raise FormatError(str(e)) from e
        out.append(("champ", "Championship", "double_elim", "championship", games))
        champ_weeks = [[start + k] for k in range((reset or final)[-1] - start + 1)]
        pool = [{"kind": "overall_rank", "rank": i} for i in range(n + 1, teams + 1)]
    else:
        playin_games: list[dict] = []
        if kind == "top_half":
            entrants = [{"kind": "overall_rank", "rank": i} for i in range(1, fmt["teams"] + 1)]
            pool = [{"kind": "overall_rank", "rank": i} for i in range(fmt["teams"] + 1, teams + 1)]
        elif kind == "wild_card":
            wc = fmt["teams"] - D
            entrants = [{"kind": "seed", "group": "winners", "rank": i} for i in range(1, D + 1)] + \
                       [{"kind": "seed", "group": "others", "rank": i} for i in range(1, wc + 1)]
            pool = [{"kind": "seed", "group": "others", "rank": i} for i in range(wc + 1, teams - D + 1)]
        elif kind == "wild_card_play_in":
            direct, pi = fmt["teams"], fmt["play_in"]
            wc = direct - D
            entrants = [{"kind": "seed", "group": "winners", "rank": i} for i in range(1, D + 1)] + \
                       [{"kind": "seed", "group": "others", "rank": i} for i in range(1, wc + 1)]
            seeds = [{"kind": "seed", "group": "others", "rank": i} for i in range(wc + 1, wc + pi + 1)]
            pairs = [{"a": seeds[i], "b": seeds[-1 - i], "weeks": [start],
                      "name": f"Play-in (wild cards {wc + i + 1} v {wc + pi - i})"} for i in range(pi // 2)]
            playin_games = gen.play_in("playin", pairs)
            entrants += [gen.winner(g["key"]) for g in playin_games]
            pool = [gen.loser(g["key"]) for g in playin_games] + \
                   [{"kind": "seed", "group": "others", "rank": i} for i in range(wc + pi + 1, teams - D + 1)]
        else:  # play_in
            a, p = fmt["auto_per_division"], fmt["play_in_per_division"]
            per = teams // D
            if fmt["pairing"] == "cross":
                A, B = division_ids
                g = gen.play_in("playin", [
                    {"a": rank(B, 4), "b": rank(A, 5), "weeks": [start], "name": "Play-in"},
                    {"a": rank(A, 3), "b": rank(B, 6), "weeks": [start], "name": "Play-in"},
                    {"a": rank(A, 4), "b": rank(B, 5), "weeks": [start], "name": "Play-in"},
                    {"a": rank(B, 3), "b": rank(A, 6), "weeks": [start], "name": "Play-in"}])
                playin_games = g
                k = [x["key"] for x in g]
                entrants = [rank(A, 1), rank(B, 1), rank(A, 2), rank(B, 2),
                            gen.winner(k[1]), gen.winner(k[3]), gen.winner(k[2]), gen.winner(k[0])]
                # the order the punishment bracket pairs them in: 8A v loser 3, 7B v loser 4, 8B v loser 1, 7A v loser 2
                pool = [rank(A, 8), rank(B, 8), rank(A, 7), rank(B, 7),
                        gen.loser(k[3]), gen.loser(k[1]), gen.loser(k[0]), gen.loser(k[2])]
                pool += [rank(d, r) for r in range(9, per + 1) for d in division_ids]
            else:
                entrants = [rank(d, r) for r in range(1, a + 1) for d in division_ids]
                pairs = []
                for i in range(p // 2):
                    for d in division_ids:
                        hi, lo = a + 1 + i, a + p - i
                        pairs.append({"a": rank(d, hi), "b": rank(d, lo), "weeks": [start], "name": "Play-in"})
                if pairs:
                    playin_games = gen.play_in("playin", pairs)
                    entrants += [gen.winner(g["key"]) for g in playin_games]
                pool = [gen.loser(g["key"]) for g in playin_games] + \
                       [rank(d, r) for r in range(a + p + 1, per + 1) for d in division_ids]
        if playin_games:
            out.append(("playin", "Play-In", "play_in", "play_in", playin_games))
            start += 1
            pool_after_week = start
        if len(entrants) < 2:
            raise FormatError("the playoffs need at least two teams")
        R = _rounds(len(entrants))
        champ_weeks = _weeks(start, R, fmt["final_weeks"])
        games = gen.single_elimination("champ", entrants, champ_weeks)
        out.append(("champ", "Championship", "single_elim", "championship", games))
        place = _placement_for("champ", games, 1, champ_weeks, fmt["placement"])
        if place:
            out.append(("place", "Placement", "single_elim", "placement", place))

    # teams outside the playoffs: a consolation bracket, a punishment bracket, or the top half of them in one and the
    # bottom half in the other. Both end in the championship's final week.
    sides = [s for s in ("consolation", "punishment") if fmt[s]]
    if sides:
        if len(pool) < 2 * len(sides):
            raise FormatError(f"not enough teams outside the playoffs for a {' and a '.join(sides)} bracket")
        halves = [pool] if len(sides) == 1 else [pool[:len(pool) // 2], pool[len(pool) // 2:]]
        avail = [w for w in champ_weeks if w[0] >= pool_after_week]
        for side, group in zip(sides, halves):
            name = fmt[f"{side}_name"]
            if not avail:
                raise FormatError(f"there is no week left for a {name} bracket")
            cap = 2 ** len(avail)          # as many teams as the playoff weeks can fit: the best (consolation) or worst (punishment)
            if side == "consolation":
                group = group[:cap]
                r = _rounds(len(group))
                weeks = avail[-r:]
                games = gen.single_elimination("cons", group, weeks)
                for g in games:
                    if g["round"] == r:
                        g["round_name"] = f"{name} Final"
                first = teams - len(pool) + 1
                games += _placement_for("cons", games, first, weeks, fmt["placement"])
                out.append(("cons", name, "single_elim", "consolation", games))
            else:
                p = min(2 ** int(math.log2(len(group))), cap)
                group = group[-p:]
                r = _rounds(p)
                weeks = avail[-r:]
                games = _punishment("pun", group, weeks, name)
                if fmt["placement"] == "all":
                    # the teams that won their way out of it play for the places above last
                    first = teams - p + 1
                    for rr in range(1, r):
                        safe = [gen.winner(g["key"]) for g in games if g["round"] == rr and g["key"].startswith("pun.r")]
                        games += _places(f"pun.safe{rr}", safe, first, weeks[rr:])
                        first += len(safe)
                out.append(("pun", name, "single_elim", "punishment", games))

    last = max(w for _, _, _, _, games in out for g in games for w in g["weeks"])
    if last > LAST_WEEK:
        latest = LAST_WEEK - (last - regular_weeks)
        raise FormatError(f"this format runs to week {last}, but the NFL season ends after week {LAST_WEEK}. "
                          + (f"Shorten the regular season to {latest} weeks or fewer, or choose a smaller format."
                             if latest >= 1 else "Choose a smaller format."))
    return out


# -- what the standings show --------------------------------------------------------------------------------------------


def context(divisions: list[dict], overall: list[dict]) -> Context:
    """Seeds from standings: divisions [{division_id, teams: [{team_id, rank}]}], overall [{team_id, overall_rank}]."""
    ctx = Context()
    for d in divisions:
        for t in d["teams"]:
            ctx.division_rank[(d["division_id"], t["rank"])] = t["team_id"]
    order = [o["team_id"] for o in sorted(overall, key=lambda o: o["overall_rank"])]
    for i, t in enumerate(order, 1):
        ctx.overall_rank[i] = t
    winners = {d["teams"][0]["team_id"] for d in divisions if d["teams"]}
    ctx.groups = {"winners": [t for t in order if t in winners], "others": [t for t in order if t not in winners]}
    return ctx


TAGS = {"bye": "Playoffs, bye", "playoffs": "Playoffs", "play_in": "Play-in", "out": "Out"}


def positions(fmt: dict, brackets: list[tuple], ctx: Context) -> dict[int, dict]:
    """Where each team stands if the season ended now: {team_id: {"tag", "label", "seed"}}."""
    games = [g for *_, gs in brackets for g in gs]
    states = resolve(games, ctx)
    out: dict[int, dict] = {}
    for key, name, kind, role, gs in brackets:
        if role == "placement":
            continue
        entrants = []
        for g in gs:
            for side, other in (("a", "b"), ("b", "a")):
                src = g[side]
                if src["kind"] in ("winner", "loser", "bye"):
                    continue
                t = source_team(src, ctx)
                if not isinstance(t, int) or t in out:
                    continue
                entrants.append(t)
                if role == "championship":
                    bye = g[other]["kind"] == "bye" or states[g["key"]].status == "bye"
                    out[t] = {"tag": "bye" if bye else "playoffs", "label": TAGS["bye" if bye else "playoffs"]}
                elif role == "play_in":
                    out[t] = {"tag": "play_in", "label": TAGS["play_in"]}
                else:
                    out[t] = {"tag": role, "label": name}
    for t, seed in seeds(brackets, ctx).items():
        if t in out:
            out[t]["seed"] = seed
    return out


def seeds(brackets: list[tuple], ctx: Context) -> dict[int, int]:
    """Championship seeds: team -> seed (1 is best), for the teams already known to be in it."""
    champ = next((gs for key, _, _, role, gs in brackets if role == "championship"), [])
    champ = [g for g in champ if g["key"].startswith("champ.r") or g["key"].startswith("champ.w.r")]
    seeded: dict[int, int] = {}
    entrants = _entrants(champ)
    for i, src in enumerate(entrants, 1):
        t = source_team(src, ctx)
        if isinstance(t, int):
            seeded[t] = i
    return seeded


def _entrants(games: list[dict]) -> list[dict]:
    """A single-elimination bracket's entrants in seed order, read back from its first round."""
    first = sorted((g for g in games if g["round"] == 1), key=lambda g: g["slot"])
    size = 2 * len(first)
    if not size:
        return []
    order = gen.standard_order(size)
    seeded: list[dict | None] = [None] * size
    for i, g in enumerate(first):
        seeded[order[2 * i] - 1], seeded[order[2 * i + 1] - 1] = g["a"], g["b"]
    return [s for s in seeded if s and s.get("kind") != "bye"]


__all__ = ["FORMATS", "FormatError", "default", "normalize", "layout", "context", "positions", "seeds", "BYE"]
