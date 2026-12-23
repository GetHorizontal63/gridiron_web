"""Rosters and lineups: who is on a team, who starts, what is locked, and the commissioner's slot editor.

Pure functions over a sqlite3 connection. Nothing here talks to the network: callers pass in `locks`
(which NFL teams' games have started) so the rules are testable and fail closed when game data is down.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter

from ..db import transaction
from ..leagues.service import LeagueError, require_commissioner, require_member

# Which player positions may sit in which lineup slot. BE takes anyone; IR is gated on injury status below.
SLOT_ELIGIBILITY: dict[str, set[str] | None] = {
    "QB": {"QB"}, "RB": {"RB"}, "WR": {"WR"}, "TE": {"TE"}, "FLEX": {"RB", "WR", "TE"},
    "D/ST": {"D/ST"}, "K": {"K"}, "P": {"P"}, "HC": {"HC"}, "BE": None, "IR": None,
}
SLOT_ORDER = ["QB", "RB", "WR", "TE", "FLEX", "D/ST", "K", "P", "HC", "BE", "IR"]
NON_STARTING = {"BE", "IR"}
IR_ELIGIBLE_STATUSES = {"OUT", "IR", "INJURY_RESERVE", "INJURED_RESERVE", "SUSPENSION"}  # ESPN says INJURY_RESERVE
MAX_SLOT_COUNT = 30
FLEXABLE = ("QB", "RB", "WR", "TE", "K", "P", "D/ST", "HC")   # positions a commissioner may make FLEX-eligible
DEFAULT_FLEX = ("RB", "WR", "TE")
LAST_WEEK = 18


def normalize_status(status: str | None) -> str | None:
    return status.strip().upper().replace(" ", "_") if status else None


# -- reading -------------------------------------------------------------------------------------------------


def slot_counts(conn: sqlite3.Connection, league_id: int) -> dict[str, int]:
    return {r["slot"]: r["count"] for r in conn.execute(
        "SELECT slot, count FROM roster_slots WHERE league_id = ? ORDER BY position", (league_id,))}


def flex_positions(conn: sqlite3.Connection, league_id: int) -> tuple[str, ...]:
    """The positions this league's FLEX slots take (RB, WR and TE unless the commissioner changed it)."""
    r = conn.execute("SELECT flex_positions FROM leagues WHERE id = ?", (league_id,)).fetchone()
    got = tuple(p for p in FLEXABLE if r and r["flex_positions"] and p in r["flex_positions"].split(","))
    return got or DEFAULT_FLEX


def eligibility(conn: sqlite3.Connection, league_id: int) -> dict[str, set[str] | None]:
    """SLOT_ELIGIBILITY with this league's FLEX positions."""
    return {**SLOT_ELIGIBILITY, "FLEX": set(flex_positions(conn, league_id))}


def team_row(conn: sqlite3.Connection, league_id: int, team_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM teams WHERE id = ? AND league_id = ?", (team_id, league_id)).fetchone()
    if row is None:
        raise LeagueError("team not found", 404)
    return row


def roster(conn: sqlite3.Connection, league_id: int, team_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT p.id AS player_id, p.name, p.position, p.nfl_team, p.injury_status, e.slot, e.acquired_via
           FROM roster_entries e JOIN players p ON p.id = e.player_id
           WHERE e.league_id = ? AND e.team_id = ?""", (league_id, team_id))
    order = {s: i for i, s in enumerate(SLOT_ORDER)}
    return sorted((dict(r) for r in rows), key=lambda r: (order.get(r["slot"], 99), r["name"]))


def locked_teams(games) -> dict[str, bool]:
    """{nfl team abbr: has its game started?} from a scoreboard. Teams on a bye are absent = unlocked."""
    out: dict[str, bool] = {}
    for g in games:
        started = g.status.state != "pre"
        out[g.home.team.abbr] = out[g.away.team.abbr] = started
    return out


def is_locked(player: dict, locks: dict[str, bool]) -> bool:
    return bool(locks.get(player.get("nfl_team") or "", False))


# -- lineup validation -----------------------------------------------------------------------------------------


def validate_lineup(entries: dict[int, dict], assignments: dict[int, str], counts: dict[str, int],
                    elig: dict[str, set[str] | None] | None = None) -> list[str]:
    """Structural rules only (who may sit where, slot sizes). Returns human-readable problems."""
    elig = elig or SLOT_ELIGIBILITY
    problems: list[str] = []
    if set(assignments) != set(entries):
        missing = [entries[p]["name"] for p in entries if p not in assignments]
        extra = [p for p in assignments if p not in entries]
        if missing:
            problems.append(f"every rostered player needs a slot; missing: {', '.join(sorted(missing))}")
        if extra:
            problems.append(f"players not on this roster: {extra}")
        return problems
    used = Counter(assignments.values())
    for slot, n in used.items():
        if slot not in SLOT_ELIGIBILITY:
            problems.append(f"unknown slot {slot!r}")
        elif n > counts.get(slot, 0):
            problems.append(f"too many players in {slot}: {n} (this league allows {counts.get(slot, 0)})")
    for pid, slot in assignments.items():
        p = entries[pid]
        allowed = elig.get(slot)
        if slot in elig and allowed is not None and p["position"] not in allowed:
            problems.append(f"{p['name']} ({p['position'] or 'position unknown'}) cannot play {slot}")
        # Only a player being moved INTO IR must be injured: ESPN lets a healed player stay there, and real
        # lineups do (e.g. a QUESTIONABLE player still on IR).
        if slot == "IR" and p["slot"] != "IR" and normalize_status(p["injury_status"]) not in IR_ELIGIBLE_STATUSES:
            problems.append(f"{p['name']} is not injured enough for IR ({p['injury_status'] or 'healthy'})")
    return problems


# -- writing ------------------------------------------------------------------------------------------------------


def set_lineup(
    conn: sqlite3.Connection, league_id: int, team_id: int, user_id: int,
    assignments: dict[int, str], locks: dict[str, bool],
) -> dict:
    """Replace a team's lineup. Only the team's manager or the commissioner may; a player whose NFL game has
    started cannot change slot, and neither can anyone swapping into or out of a slot he holds."""
    role = require_member(conn, league_id, user_id)
    team = team_row(conn, league_id, team_id)
    if role != "commissioner" and team["user_id"] != user_id:
        raise LeagueError("you can only set your own lineup", 403)
    with transaction(conn):
        current = {e["player_id"]: e for e in roster(conn, league_id, team_id)}
        problems = validate_lineup(current, assignments, slot_counts(conn, league_id), eligibility(conn, league_id))
        if problems:
            raise LeagueError("; ".join(problems), 422)
        moved = [pid for pid, slot in assignments.items() if current[pid]["slot"] != slot]
        stuck = [current[pid]["name"] for pid in moved if is_locked(current[pid], locks)]
        if stuck:
            raise LeagueError(f"locked (game already started): {', '.join(sorted(stuck))}", 409)
        for pid in moved:
            conn.execute("UPDATE roster_entries SET slot = ? WHERE league_id = ? AND player_id = ?",
                         (assignments[pid], league_id, pid))
        if moved:
            conn.execute(
                "INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'lineup.set', ?)",
                (league_id, user_id, json.dumps({"team_id": team_id, "moved": len(moved)})))
    return {"moved": len(moved)}


def finalize_week(conn: sqlite3.Connection, league_id: int, week: int) -> bool:
    """Freeze this week's lineups into lineup_history and advance the league to the next week.
    Idempotent: returns False (and changes nothing) if the week is already final."""
    with transaction(conn):
        lg = conn.execute("SELECT finalized_week, current_week FROM leagues WHERE id = ?", (league_id,)).fetchone()
        if lg is None or week <= lg["finalized_week"]:
            return False
        conn.execute(
            """INSERT OR IGNORE INTO lineup_history (league_id, team_id, week, player_id, slot)
               SELECT league_id, team_id, ?, player_id, slot FROM roster_entries WHERE league_id = ?""",
            (week, league_id))
        nxt = min(week + 1, LAST_WEEK)
        conn.execute(
            "UPDATE leagues SET finalized_week = ?, current_week = ?, locked_week = MAX(locked_week, ?), "
            "status = CASE WHEN ? >= ? THEN 'complete' ELSE status END WHERE id = ?",
            (week, nxt if week < LAST_WEEK else week, week, week, LAST_WEEK, league_id))
        conn.execute("INSERT INTO audit_log (league_id, action, detail) VALUES (?, 'week.finalize', ?)",
                     (league_id, json.dumps({"week": week})))
    return True


def lock_week(conn: sqlite3.Connection, league_id: int, week: int) -> bool:
    """Record that `week` has started (no more scoring-rule changes for it). Idempotent."""
    cur = conn.execute("UPDATE leagues SET locked_week = ? WHERE id = ? AND locked_week < ?", (week, league_id, week))
    return cur.rowcount == 1


# -- commissioner: lineup slot structure ------------------------------------------------------------------------------


def update_slot_counts(
    conn: sqlite3.Connection, league_id: int, user_id: int, new_counts: dict[str, int], move_extras_to_bench: bool = False,
    flex: list[str] | None = None,
) -> dict:
    """Change how many of each lineup slot every team has. Refuses while a week is in progress, and refuses to
    strand players: if a team holds more players than the new slots, or too many in a shrinking slot, the
    commissioner must either fix it or opt in to moving the extras to the bench."""
    require_commissioner(conn, league_id, user_id)
    bad = [s for s in new_counts if s not in SLOT_ELIGIBILITY]
    if bad:
        raise LeagueError(f"unknown slots: {', '.join(sorted(bad))}", 422)
    if any(isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= MAX_SLOT_COUNT for n in new_counts.values()):
        raise LeagueError(f"each slot count must be a whole number from 0 to {MAX_SLOT_COUNT}", 422)
    if flex is not None:
        wrong = [p for p in flex if p not in FLEXABLE]
        if wrong or not flex:
            raise LeagueError(f"FLEX positions must be one or more of {', '.join(FLEXABLE)}", 422)
        flex_set = set(flex)
    with transaction(conn):
        lg = conn.execute("SELECT locked_week, current_week FROM leagues WHERE id = ?", (league_id,)).fetchone()
        if lg["locked_week"] >= lg["current_week"]:
            raise LeagueError("week %d is in progress; change lineup slots after it finishes" % lg["current_week"], 409)
        counts = {**slot_counts(conn, league_id), **new_counts}
        counts = {s: n for s, n in counts.items() if n > 0}
        capacity = sum(counts.values())
        problems, moves = [], []
        teams = conn.execute("SELECT id, name FROM teams WHERE league_id = ?", (league_id,)).fetchall()
        for t in teams:
            entries = roster(conn, league_id, t["id"])
            if len(entries) > capacity:
                problems.append(f"{t['name']} has {len(entries)} players but the new slots hold {capacity}")
                continue
            per_slot = Counter(e["slot"] for e in entries)
            over = {s: n - counts.get(s, 0) for s, n in per_slot.items() if n > counts.get(s, 0)}
            # players in FLEX who can't play it any more go to the bench too
            unfit = [e for e in entries if flex is not None and e["slot"] == "FLEX" and e["position"] not in flex_set]
            if unfit:
                if not move_extras_to_bench:
                    problems.append(f"{t['name']} has {', '.join(e['name'] for e in unfit)} in FLEX")
                    continue
                if per_slot.get("BE", 0) + len(unfit) + sum(n for s, n in over.items() if s != "BE") > counts.get("BE", 0):
                    problems.append(f"{t['name']} has no bench room for its displaced players")
                    continue
                moves += [(t["id"], e["player_id"]) for e in unfit]
                per_slot["FLEX"] -= len(unfit)
                over = {s: n - counts.get(s, 0) for s, n in per_slot.items() if n > counts.get(s, 0)}
            if not over:
                continue
            if not move_extras_to_bench:
                problems.append(f"{t['name']} has too many players in {', '.join(sorted(over))}")
                continue
            displaced = [(s, n) for s, n in over.items() if s != "BE"]
            if per_slot.get("BE", 0) + sum(n for _, n in displaced) > counts.get("BE", 0):
                problems.append(f"{t['name']} has no bench room for its displaced players")
                continue
            for slot, n in displaced:  # keep the first players in roster order, bench the rest
                in_slot = [e for e in entries if e["slot"] == slot]
                moves += [(t["id"], e["player_id"]) for e in in_slot[counts.get(slot, 0):]]
        if problems:
            raise LeagueError("; ".join(problems), 409)
        for team_id, pid in moves:
            conn.execute("UPDATE roster_entries SET slot = 'BE' WHERE league_id = ? AND player_id = ?", (league_id, pid))
        conn.execute("DELETE FROM roster_slots WHERE league_id = ?", (league_id,))
        for i, slot in enumerate(sorted(counts, key=SLOT_ORDER.index)):
            conn.execute("INSERT INTO roster_slots (league_id, slot, count, position) VALUES (?, ?, ?, ?)",
                         (league_id, slot, counts[slot], i))
        if flex is not None:
            conn.execute("UPDATE leagues SET flex_positions = ? WHERE id = ?", (",".join(p for p in FLEXABLE if p in flex_set), league_id))
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'slots.update', ?)",
                     (league_id, user_id, json.dumps({"counts": counts, "flex": list(flex_positions(conn, league_id)),
                                                      "players_moved_to_bench": len(moves)})))
    return {"slots": counts, "flex_positions": list(flex_positions(conn, league_id)), "players_moved_to_bench": len(moves)}
