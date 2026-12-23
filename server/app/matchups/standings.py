"""League standings and playoff positions. Pure functions: no database, no network.

Tiebreak order (ported from the site's js/league-db.js `rankByTiebreak`, so the server and the history
pages rank teams identically):
  1. record (wins + half a win per tie)
  2. head-to-head among just the teams tied on record: a mini-league over the games those teams played
     against each other; teams that never met count as .500
  3. point differential
  4. points for
"""

from __future__ import annotations

from collections import defaultdict


def _record(t: dict) -> float:
    return t["wins"] + 0.5 * t["ties"]


TIEBREAKS = ("h2h_diff_pf", "h2h_pf_diff", "diff_pf")


def rank_by_tiebreak(teams: list[dict], h2h, tiebreak: str = "h2h_diff_pf") -> list[dict]:
    """`h2h(a_id, b_id)` -> (wins, losses, ties) for a against b over the regular season. `tiebreak` picks how
    teams level on record are ordered (see migration 004)."""
    if tiebreak not in TIEBREAKS:
        raise ValueError(f"unknown tiebreak {tiebreak!r}")
    ordered: list[dict] = []
    for level in sorted({_record(t) for t in teams}, reverse=True):
        group = [t for t in teams if _record(t) == level]
        if len(group) > 1:
            # Computed BEFORE sorting: list.sort() empties the list while it runs, so a key function that
            # iterates `group` would see no rivals and rate everyone .500.
            pct = {}
            for t in group:
                w = l = tied = 0
                for other in group:
                    if other is not t:
                        rw, rl, rt = h2h(t["team_id"], other["team_id"])
                        w, l, tied = w + rw, l + rl, tied + rt
                games = w + l + tied
                pct[t["team_id"]] = (w + 0.5 * tied) / games if games else 0.5

            def diff(t):
                return t["points_for"] - t["points_against"]

            if tiebreak == "diff_pf":
                group.sort(key=lambda t: (-diff(t), -t["points_for"]))
            elif tiebreak == "h2h_pf_diff":
                group.sort(key=lambda t: (-pct[t["team_id"]], -t["points_for"], -diff(t)))
            else:
                group.sort(key=lambda t: (-pct[t["team_id"]], -diff(t), -t["points_for"]))
        ordered.extend(group)
    return ordered


def compute_standings(teams: list[dict], games: list[dict], tiebreak: str = "h2h_diff_pf") -> dict:
    """`teams`: [{team_id, division_id, ...}], `games`: completed regular-season games
    [{home_team_id, away_team_id, home_score, away_score, week}]. Returns
    {"divisions": {division_id: [row, ...]}, "overall": [row, ...]} where each row is a team dict extended
    with wins/losses/ties/points_for/points_against/diff/pct/streak/rank/overall_rank."""
    rows = {t["team_id"]: {**t, "wins": 0, "losses": 0, "ties": 0, "points_for": 0.0, "points_against": 0.0,
                           "results": []} for t in teams}
    meetings: dict[tuple[int, int], list[int]] = defaultdict(lambda: [0, 0, 0])  # (a, b) -> [a wins, a losses, ties]
    for g in sorted(games, key=lambda g: g["week"]):
        for me, opp, mine, theirs in (
            (g["home_team_id"], g["away_team_id"], g["home_score"], g["away_score"]),
            (g["away_team_id"], g["home_team_id"], g["away_score"], g["home_score"]),
        ):
            r = rows[me]
            r["points_for"] += mine
            r["points_against"] += theirs
            outcome = "W" if mine > theirs else "L" if mine < theirs else "T"
            r["results"].append(outcome)
            r["wins" if outcome == "W" else "losses" if outcome == "L" else "ties"] += 1
            meetings[(me, opp)][{"W": 0, "L": 1, "T": 2}[outcome]] += 1

    def h2h(a, b):
        return tuple(meetings.get((a, b), (0, 0, 0)))

    for r in rows.values():
        r["points_for"], r["points_against"] = round(r["points_for"], 2), round(r["points_against"], 2)
        r["diff"] = round(r["points_for"] - r["points_against"], 2)
        played = r["wins"] + r["losses"] + r["ties"]
        r["pct"] = round((r["wins"] + 0.5 * r["ties"]) / played, 3) if played else 0.0
        r["streak"] = _streak(r.pop("results"))

    divisions: dict = defaultdict(list)
    for r in rows.values():
        divisions[r["division_id"]].append(r)
    out_divs = {}
    for div_id, members in divisions.items():
        ranked = rank_by_tiebreak(members, h2h, tiebreak)
        for i, r in enumerate(ranked, 1):
            r["rank"] = i
        out_divs[div_id] = ranked
    overall = rank_by_tiebreak(list(rows.values()), h2h, tiebreak)
    for i, r in enumerate(overall, 1):
        r["overall_rank"] = i
    return {"divisions": out_divs, "overall": overall}


def _streak(results: list[str]) -> str:
    if not results:
        return ""
    last, n = results[-1], 0
    for r in reversed(results):
        if r != last:
            break
        n += 1
    return f"{last}{n}"


def playoff_position(rank: int, auto: int, playin: int) -> str:
    """Where a division rank lands: straight to the championship bracket, the play-in round, or the Gulag."""
    if rank <= auto:
        return "championship"
    if rank <= auto + playin:
        return "play_in"
    return "gulag"
