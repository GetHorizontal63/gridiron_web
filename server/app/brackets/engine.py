"""Resolve a bracket: who plays whom, the scores, and who advanced. Pure: no database, no network.

Inputs are the games (see generators.py) and a Context describing what is known. Output is a state per game:

  status  pending  an entrant isn't known yet
          ready    both entrants known, but not every week has been played
          final    decided (all weeks played, or the commissioner overrode the winner)
          bye      one entrant is a bye: the other advances automatically
          void     never played (both entrants byes, or a reset game that wasn't needed)

Multi-week games add each team's weekly scores together. A tie goes to the first-listed (higher-seeded)
entrant, and a manual winner (commissioner override) beats any computed result.
"""

from __future__ import annotations

from dataclasses import dataclass, field

BYE = "BYE"  # internal marker for "this side is a bye"


@dataclass
class Context:
    division_rank: dict[tuple[int, int], int] = field(default_factory=dict)  # (division_id, rank) -> team_id
    overall_rank: dict[int, int] = field(default_factory=dict)              # rank -> team_id
    week_score: dict[tuple[int, int], float] = field(default_factory=dict)  # (team_id, week) -> score
    finalized_week: int = 0                                                 # weeks <= this are fully played
    groups: dict[str, list[int]] = field(default_factory=dict)              # "winners" / "others" -> team ids, best first


@dataclass
class GameState:
    a: int | str | None = None            # team id, BYE, or None (unknown yet)
    b: int | str | None = None
    a_score: float | None = None
    b_score: float | None = None
    winner: int | str | None = None
    loser: int | str | None = None
    status: str = "pending"
    tie_broken: bool = False              # the score was level and the higher seed advanced


def _source(src: dict, ctx: Context, states: dict[str, GameState]):
    kind = src["kind"]
    if kind == "team":
        return src["team_id"]
    if kind == "bye":
        return BYE
    if kind == "division_rank":
        return ctx.division_rank.get((src["division_id"], src["rank"]))
    if kind == "overall_rank":
        return ctx.overall_rank.get(src["rank"])
    if kind == "seed":  # the n-th best division winner ("winners") or the n-th best of everyone else ("others")
        group = ctx.groups.get(src["group"])
        return group[src["rank"] - 1] if group and 0 < src["rank"] <= len(group) else None
    if kind in ("winner", "loser"):
        st = states.get(src["game"])
        if st is None or st.status not in ("final", "bye", "void"):
            return None
        return st.winner if kind == "winner" else st.loser
    raise ValueError(f"unknown source kind {kind!r}")


def source_team(src: dict, ctx: Context):
    """The team a fixed source (a team, a division place, an overall place, a seed) points at, if known."""
    return _source(src, ctx, {}) if src["kind"] not in ("winner", "loser") else None


def _total(team, weeks: list[int], ctx: Context) -> tuple[float | None, bool]:
    """(sum of the weeks played so far, every week is final and scored)"""
    got = [ctx.week_score[(team, w)] for w in weeks if (team, w) in ctx.week_score]
    complete = all(w <= ctx.finalized_week and (team, w) in ctx.week_score for w in weeks)
    return (round(sum(got), 2) if got else None), complete


def evaluate(game: dict, ctx: Context, states: dict[str, GameState], manual_winner: int | None = None) -> GameState:
    a, b = _source(game["a"], ctx, states), _source(game["b"], ctx, states)
    st = GameState(a=a, b=b)
    cond = game.get("only_if")
    if cond:  # e.g. a grand-final reset: only played if the named side won the game it depends on
        dep = states.get(cond["game"])
        if dep is None or dep.status not in ("final", "bye", "void"):
            return st  # can't tell yet
        won_side = "a" if dep.winner == dep.a else "b" if dep.winner == dep.b else None
        if won_side != cond["winner_side"]:
            st.status, st.winner, st.loser = "void", BYE, BYE
            return st
    if a == BYE and b == BYE:
        st.status, st.winner, st.loser = "void", BYE, BYE
        return st
    if a == BYE or b == BYE:
        other = b if a == BYE else a
        if other is None:
            return st  # the real entrant isn't known yet
        st.status, st.winner, st.loser = "bye", other, BYE
        return st
    if a is None or b is None:
        return st
    st.a_score, a_done = _total(a, game["weeks"], ctx)
    st.b_score, b_done = _total(b, game["weeks"], ctx)
    if manual_winner in (a, b):
        st.status, st.winner = "final", manual_winner
    elif a_done and b_done:
        st.status = "final"
        if st.a_score == st.b_score:
            st.winner, st.tie_broken = a, True
        else:
            st.winner = a if st.a_score > st.b_score else b
    else:
        st.status = "ready"
        return st
    st.loser = b if st.winner == a else a
    return st


def resolve(games: list[dict], ctx: Context, manual: dict[str, int | None] | None = None) -> dict[str, GameState]:
    """Evaluate every game to a fixed point (games depend on each other's results, in any listing order)."""
    manual = manual or {}
    states: dict[str, GameState] = {g["key"]: GameState() for g in games}
    for _ in range(len(games) + 2):
        changed = False
        for g in games:
            new = evaluate(g, ctx, states, manual.get(g["key"]))
            if new != states[g["key"]]:
                states[g["key"]] = new
                changed = True
        if not changed:
            return states
    raise RuntimeError("bracket did not settle (circular game references?)")


def validate_structure(games: list[dict]) -> list[str]:
    """Problems with the shape of a set of games: duplicate keys, references to missing games, cycles, and
    games scheduled before the games that feed them."""
    problems: list[str] = []
    keys = [g["key"] for g in games]
    for k in {k for k in keys if keys.count(k) > 1}:
        problems.append(f"duplicate game key {k!r}")
    by_key = {g["key"]: g for g in games}
    deps: dict[str, list[str]] = {}
    for g in games:
        feeders = []
        for side in ("a", "b"):
            src = g[side]
            if src["kind"] in ("winner", "loser"):
                if src["game"] not in by_key:
                    problems.append(f"{g['key']}: {side} refers to unknown game {src['game']!r}")
                elif src["game"] == g["key"]:
                    problems.append(f"{g['key']}: a game cannot depend on itself")
                else:
                    feeders.append(src["game"])
        if g.get("only_if"):
            if g["only_if"]["game"] in by_key:
                feeders.append(g["only_if"]["game"])
            else:
                problems.append(f"{g['key']}: only_if refers to unknown game {g['only_if']['game']!r}")
        deps[g["key"]] = feeders
        if not g["weeks"] or list(g["weeks"]) != sorted(set(g["weeks"])):
            problems.append(f"{g['key']}: weeks must be a non-empty, increasing list")
    # cycles
    state: dict[str, int] = {}

    def visit(k: str, path: list[str]) -> None:
        if state.get(k) == 2:
            return
        if state.get(k) == 1:
            problems.append("circular dependency: " + " -> ".join(path[path.index(k):] + [k]))
            return
        state[k] = 1
        for d in deps.get(k, []):
            visit(d, path + [d]) if d in deps else None
        state[k] = 2

    for k in deps:
        visit(k, [k])
    # a game can't be played before (or in the same week as) a game that feeds it
    for g in games:
        for f in deps.get(g["key"], []):
            if f in by_key and by_key[f]["weeks"] and g["weeks"] and min(g["weeks"]) <= max(by_key[f]["weeks"]):
                problems.append(f"{g['key']} (week {min(g['weeks'])}) is scheduled no later than {f} "
                                f"(week {max(by_key[f]['weeks'])}), which feeds it")
    return problems
