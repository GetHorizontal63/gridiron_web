"""Bracket templates: turn "these entrants, these weeks" into a list of games.

A game is a plain dict:
  {"key", "round", "round_name", "slot", "weeks": [..], "a": source, "b": source, "only_if": None | {...}}

Sources say where an entrant comes from:
  {"kind": "team", "team_id": n}                          a fixed team
  {"kind": "division_rank", "division_id": d, "rank": r}  r-th in a division's regular-season standings
  {"kind": "overall_rank", "rank": r}                     r-th in the whole league
  {"kind": "winner", "game": key} / {"kind": "loser", "game": key}
  {"kind": "bye"}

Entrant order matters: the FIRST entrant is the higher seed and wins a tied score. Everything here is pure, so
it is easy to test and the results can be edited game by game afterwards.
"""

from __future__ import annotations

import math

BYE = {"kind": "bye"}


class BracketError(ValueError):
    pass


def winner(key: str) -> dict:
    return {"kind": "winner", "game": key}


def loser(key: str) -> dict:
    return {"kind": "loser", "game": key}


def division_rank(division_id: int, rank: int) -> dict:
    return {"kind": "division_rank", "division_id": division_id, "rank": rank}


def team(team_id: int) -> dict:
    return {"kind": "team", "team_id": team_id}


def standard_order(size: int) -> list[int]:
    """Seed positions for a bracket of `size` (a power of two): [1, 8, 4, 5, 2, 7, 3, 6] for 8, so seeds 1 and 2
    can only meet in the final."""
    order = [1]
    while len(order) < size:
        n = len(order) * 2
        order = [x for s in order for x in (s, n + 1 - s)]
    return order


def _size(n: int) -> tuple[int, int]:
    if n < 2:
        raise BracketError("a bracket needs at least 2 entrants")
    rounds = math.ceil(math.log2(n))
    return 2 ** rounds, rounds


def _game(key, rnd, name, slot, weeks, a, b, only_if=None) -> dict:
    return {"key": key, "round": rnd, "round_name": name, "slot": slot, "weeks": list(weeks), "a": a, "b": b,
            "only_if": only_if}


def _round_name(r: int, total: int) -> str:
    return {0: "Final", 1: "Semifinals", 2: "Quarterfinals"}.get(total - r, f"Round {r}")


def _check_weeks(label: str, weeks_by_round: list, rounds: int) -> None:
    if len(weeks_by_round) != rounds:
        raise BracketError(f"{label}: {rounds} round(s) need {rounds} week list(s), got {len(weeks_by_round)}")
    for i, w in enumerate(weeks_by_round, 1):
        if not w or list(w) != sorted(set(w)):
            raise BracketError(f"{label} round {i}: weeks must be a non-empty increasing list, got {w}")


def single_elimination(
    prefix: str, entrants: list[dict], weeks_by_round: list[list[int]], third_place: bool = False,
    third_place_weeks: list[int] | None = None,
) -> list[dict]:
    """Seeded single elimination. Entrants are in seed order (best first). Byes go to the top seeds when the
    field isn't a power of two. `weeks_by_round[r]` is the list of weeks round r spans (e.g. [[15], [16], [17, 18]])."""
    size, rounds = _size(len(entrants))
    _check_weeks("single elimination", weeks_by_round, rounds)
    seeded = entrants + [BYE] * (size - len(entrants))
    order = standard_order(size)
    games = []
    for i in range(size // 2):
        a, b = seeded[order[2 * i] - 1], seeded[order[2 * i + 1] - 1]
        games.append(_game(f"{prefix}.r1.g{i + 1}", 1, _round_name(1, rounds), i + 1, weeks_by_round[0], a, b))
    for r in range(2, rounds + 1):
        for j in range(size // 2 ** r):
            games.append(_game(f"{prefix}.r{r}.g{j + 1}", r, _round_name(r, rounds), j + 1, weeks_by_round[r - 1],
                               winner(f"{prefix}.r{r - 1}.g{2 * j + 1}"), winner(f"{prefix}.r{r - 1}.g{2 * j + 2}")))
    if third_place:
        if rounds < 2:
            raise BracketError("a third-place game needs at least a semifinal round")
        weeks = third_place_weeks or weeks_by_round[-1]
        games.append(_game(f"{prefix}.third", rounds, "Third place", 2, weeks,
                           loser(f"{prefix}.r{rounds - 1}.g1"), loser(f"{prefix}.r{rounds - 1}.g2")))
    return games


def double_elimination(
    prefix: str, entrants: list[dict], winners_weeks: list[list[int]], losers_weeks: list[list[int]],
    final_weeks: list[int], reset: bool = True, reset_weeks: list[int] | None = None,
) -> list[dict]:
    """Double elimination: a winners bracket, a losers bracket that takes each round's losers, and a grand final
    (with an optional reset game that is played only if the losers-bracket champion wins the first one)."""
    size, rounds = _size(len(entrants))
    if rounds < 2:
        raise BracketError("double elimination needs at least 3 entrants")
    lb_rounds = 2 * (rounds - 1)
    _check_weeks("winners bracket", winners_weeks, rounds)
    _check_weeks("losers bracket", losers_weeks, lb_rounds)
    if not final_weeks or list(final_weeks) != sorted(set(final_weeks)):
        raise BracketError("grand final: weeks must be a non-empty increasing list")
    if reset and not reset_weeks:
        raise BracketError("a grand-final reset needs its own weeks (or pass reset=False)")

    wb = single_elimination(f"{prefix}.w", entrants, winners_weeks)
    for g in wb:
        g["round_name"] = "Winners " + (g["round_name"] if g["round"] < rounds else "Final")
    games = list(wb)

    def wkey(r, i):
        return f"{prefix}.w.r{r}.g{i}"

    def lkey(r, i):
        return f"{prefix}.l.r{r}.g{i}"

    lb_name = lambda r: f"Losers Round {r}" if r < lb_rounds else "Losers Final"
    # LB round 1: the round-1 losers play each other
    for i in range(size // 4):
        games.append(_game(lkey(1, i + 1), 1, lb_name(1), i + 1, losers_weeks[0],
                           loser(wkey(1, 2 * i + 1)), loser(wkey(1, 2 * i + 2))))
    lr, prev_count = 1, size // 4
    for k in range(2, rounds + 1):
        lr += 1  # drop round: survivors meet the losers dropping out of winners round k
        drops = size // 2 ** k
        for i in range(drops):
            dropped = drops - i if k % 2 == 0 else i + 1  # alternate the order so old rivals don't rematch at once
            games.append(_game(lkey(lr, i + 1), lr, lb_name(lr), i + 1, losers_weeks[lr - 1],
                               winner(lkey(lr - 1, i + 1)), loser(wkey(k, dropped))))
        if k < rounds:
            lr += 1  # consolidation round: survivors play each other
            for j in range(drops // 2):
                games.append(_game(lkey(lr, j + 1), lr, lb_name(lr), j + 1, losers_weeks[lr - 1],
                                   winner(lkey(lr - 1, 2 * j + 1)), winner(lkey(lr - 1, 2 * j + 2))))
    wb_champ, lb_champ = winner(wkey(rounds, 1)), winner(lkey(lb_rounds, 1))
    gf = f"{prefix}.gf"
    games.append(_game(gf, rounds + 1, "Grand Final", 1, final_weeks, wb_champ, lb_champ))
    if reset:
        games.append(_game(f"{prefix}.gf2", rounds + 2, "Grand Final Reset", 1, reset_weeks, wb_champ, lb_champ,
                           only_if={"game": gf, "winner_side": "b"}))
    return games


def play_in(prefix: str, pairs: list[dict]) -> list[dict]:
    """A single round of standalone games. Each pair is {"a": source, "b": source, "weeks": [..], "name": optional}."""
    if not pairs:
        raise BracketError("a play-in round needs at least one game")
    games = []
    for i, p in enumerate(pairs, 1):
        weeks = p.get("weeks")
        if not weeks or list(weeks) != sorted(set(weeks)):
            raise BracketError(f"play-in game {i}: weeks must be a non-empty increasing list")
        games.append(_game(f"{prefix}.g{i}", 1, p.get("name") or "Play-in", i, weeks, p["a"], p["b"]))
    return games
