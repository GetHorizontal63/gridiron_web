"""Roster moves: the pool of available players, what a roster may hold, and adding/dropping players.

Everything that changes who is on a team (add/drop, a waiver win, a trade) goes through the helpers here, so the same
rules apply everywhere: total roster size, per-position limits, individual-game locks, and where a new player lands.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import datetime

from ..db import transaction
from ..leagues.service import LeagueError, require_member
from ..rosters.service import SLOT_ELIGIBILITY, eligibility, flex_positions, is_locked, roster as team_roster, slot_counts, team_row
from .times import iso, waiver_available_at

# Positions a roster may hold (ESPN position names in players.position).
HOLDABLE_POSITIONS = {"QB", "RB", "WR", "TE", "K", "P", "D/ST", "HC"}


# -- league settings and roster rules -------------------------------------------------------------------------------------------


def league_row(conn: sqlite3.Connection, league_id: int) -> sqlite3.Row:
    lg = conn.execute("SELECT * FROM leagues WHERE id = ?", (league_id,)).fetchone()
    if lg is None:
        raise LeagueError("league not found", 404)
    return lg


def require_in_season(lg: sqlite3.Row) -> None:
    """Roster moves open once the draft is done (before that the draft is the only way onto a roster)."""
    if lg["status"] != "in_season":
        raise LeagueError("roster moves aren't open until the draft is finished" if lg["status"] in ("predraft", "drafting", "setup")
                          else "this season is over; rosters are closed", 409)


def position_limits(conn: sqlite3.Connection, league_id: int) -> dict[str, int]:
    return {r["position"]: r["max_count"] for r in conn.execute(
        "SELECT position, max_count FROM position_limits WHERE league_id = ?", (league_id,))}


def roster_capacity(conn: sqlite3.Connection, league_id: int) -> int:
    return sum(slot_counts(conn, league_id).values())


def roster_problems(entries: list[dict], counts: dict[str, int], limits: dict[str, int],
                    before: list[dict] | None = None) -> list[str]:
    """Why this set of players isn't a legal roster (empty list if it is): too many players for the slots, or too many at
    one position. If `before` (the roster as it is now) is given, a position over its limit only counts when this change
    made it worse: a roster that was already over a limit isn't blocked from unrelated moves, or from swapping like for like."""
    problems = []
    if len(entries) > sum(counts.values()):
        problems.append(f"roster would have {len(entries)} players but there are only {sum(counts.values())} spots")
    was = Counter(e["position"] for e in before) if before is not None else Counter()
    for pos, n in sorted(Counter(e["position"] for e in entries).items(), key=lambda kv: kv[0] or ""):   # a player can have no position
        limit = limits.get(pos or "")
        if pos and limit is not None and n > limit and (before is None or n > was[pos]):
            problems.append(f"at most {limit} {pos} allowed (would have {n})")
    return problems


def place_player(entries: list[dict], player: dict, counts: dict[str, int], prefer_slot: str | None = None,
                 elig: dict[str, set[str] | None] | None = None) -> str | None:
    """Where a newly acquired player should sit: the bench if there is room, otherwise the slot he replaces (if he can
    play it), otherwise any open slot he is eligible for. None if the roster is full."""
    used = Counter(e["slot"] for e in entries)
    free = lambda slot: used[slot] < counts.get(slot, 0)
    if free("BE"):
        return "BE"
    elig = elig or SLOT_ELIGIBILITY
    order = ([prefer_slot] if prefer_slot else []) + [s for s in elig if s not in ("BE", "IR")]
    for slot in order:
        allowed = elig.get(slot)
        if slot and free(slot) and allowed is not None and player["position"] in allowed:
            return slot
    return None


# -- the player pool -----------------------------------------------------------------------------------------------------------------


def availability(conn: sqlite3.Connection, league_id: int, player_id: int) -> dict:
    """{'state': 'rostered'|'waivers'|'free', 'team_id'?, 'available_at'?} for a player in this league."""
    r = conn.execute("SELECT team_id FROM roster_entries WHERE league_id = ? AND player_id = ?", (league_id, player_id)).fetchone()
    if r:
        return {"state": "rostered", "team_id": r["team_id"]}
    w = conn.execute("SELECT available_at FROM waiver_players WHERE league_id = ? AND player_id = ?", (league_id, player_id)).fetchone()
    if w:
        return {"state": "waivers", "available_at": w["available_at"]}
    return {"state": "free"}


def search_players(
    conn: sqlite3.Connection, league_id: int, *, q: str | None = None, position: str | None = None, team: str | None = None,
    state: str = "available", limit: int = 50, offset: int = 0, ids: list[int] | None = None,
) -> list[dict]:
    """The player finder. `state`: 'available' (free agents and players on waivers), 'free', 'waivers', 'rostered', 'all'.
    `position` 'FLEX' means the league's FLEX positions (RB, WR or TE unless the commissioner changed them). `ids` limits the search to those players and keeps their order (the apps rank
    the pool by season points and ask for the best of it)."""
    where, args = ["p.position IN (%s)" % ",".join("?" * len(HOLDABLE_POSITIONS))], list(sorted(HOLDABLE_POSITIONS))
    where.append("p.nfl_team IS NOT NULL")  # players with no NFL team aren't in the pool
    where.append("(p.status IS NULL OR p.status NOT IN ('Inactive', 'Retired'))")
    if q:
        where.append("p.name LIKE ? ESCAPE '\\'")
        args.append("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    if position and position.upper() == "FLEX":
        flex = flex_positions(conn, league_id)
        where.append("p.position IN (%s)" % ",".join("?" * len(flex)))
        args.extend(flex)
    elif position:
        where.append("p.position = ?")
        args.append(position.upper())
    if ids is not None:
        if not ids:
            return []
        where.append("p.id IN (%s)" % ",".join("?" * len(ids)))
        args.extend(ids)
    if team:
        where.append("p.nfl_team = ?")
        args.append(team.upper())
    rows = conn.execute(
        f"""SELECT p.id AS player_id, p.name, p.position, p.nfl_team, p.injury_status,
                   e.team_id AS rostered_by, w.available_at
            FROM players p
            LEFT JOIN roster_entries e ON e.player_id = p.id AND e.league_id = ?
            LEFT JOIN waiver_players w ON w.player_id = p.id AND w.league_id = ?
            WHERE {' AND '.join(where)}
            ORDER BY p.name, p.id""", (league_id, league_id, *args)).fetchall()
    out = []
    for r in rows:
        st = "rostered" if r["rostered_by"] else "waivers" if r["available_at"] else "free"
        if state == "available" and st == "rostered" or state in ("free", "waivers", "rostered") and st != state:
            continue
        out.append({"player_id": r["player_id"], "name": r["name"], "position": r["position"], "nfl_team": r["nfl_team"],
                    "injury_status": r["injury_status"], "state": st, "team_id": r["rostered_by"],
                    "available_at": r["available_at"]})
    if ids is not None:
        order = {pid: i for i, pid in enumerate(ids)}
        out.sort(key=lambda p: order.get(p["player_id"], len(order)))
    return out[offset: offset + limit]


# -- logging and waivers -----------------------------------------------------------------------------------------------------------------


def _tag(player) -> dict:
    """Position and NFL team for the activity log, when the row has them (older log entries don't)."""
    keys = player.keys()
    return {k: player[k] for k in ("position", "nfl_team") if k in keys}


def log_transaction(conn: sqlite3.Connection, league_id: int, now: datetime, kind: str, team_id: int | None,
                    user_id: int | None, detail: dict) -> None:
    conn.execute("INSERT INTO transactions (league_id, at, kind, team_id, user_id, detail) VALUES (?, ?, ?, ?, ?, ?)",
                 (league_id, iso(now), kind, team_id, user_id, json.dumps(detail)))


def put_on_waivers(conn: sqlite3.Connection, lg: sqlite3.Row, player_id: int, now: datetime) -> str:
    """A dropped player clears waivers at the first run after the waiver period. Returns that time."""
    at = iso(waiver_available_at(now, lg["waiver_hours"], json.loads(lg["waiver_process_days"]),
                                 lg["waiver_process_hour"], lg["timezone"]))
    conn.execute("INSERT OR REPLACE INTO waiver_players (league_id, player_id, available_at) VALUES (?, ?, ?)",
                 (lg["id"], player_id, at))
    return at


def move_to_back_of_waiver_order(conn: sqlite3.Connection, league_id: int, team_id: int) -> None:
    ordered = [r["id"] for r in conn.execute(
        "SELECT id FROM teams WHERE league_id = ? ORDER BY COALESCE(waiver_priority, 9999), id", (league_id,)) if r["id"] != team_id]
    for i, tid in enumerate(ordered + [team_id], 1):
        conn.execute("UPDATE teams SET waiver_priority = ? WHERE id = ?", (i, tid))


# -- add / drop ------------------------------------------------------------------------------------------------------------------------------


def _player(conn: sqlite3.Connection, player_id: int) -> dict:
    r = conn.execute("SELECT id AS player_id, name, position, nfl_team, injury_status FROM players WHERE id = ?", (player_id,)).fetchone()
    if r is None:
        raise LeagueError(f"player {player_id} not found", 404)
    return dict(r)


def apply_add_drop(
    conn: sqlite3.Connection, lg: sqlite3.Row, team_id: int, add_id: int | None, drop_id: int | None, now: datetime,
    *, via: str, user_id: int | None, locks: dict[str, bool] | None, check_availability: bool = True,
) -> dict:
    """Validate and apply an add and/or a drop for one team. Caller holds the transaction. Raises LeagueError with a reason
    if any rule is broken; nothing is changed in that case."""
    if add_id is None and drop_id is None:
        raise LeagueError("choose a player to add or drop", 422)
    if add_id is not None and add_id == drop_id:
        raise LeagueError("can't add and drop the same player", 422)
    require_in_season(lg)
    league_id = lg["id"]
    entries = team_roster(conn, league_id, team_id)
    mine = {e["player_id"]: e for e in entries}
    dropped = None
    if drop_id is not None:
        if drop_id not in mine:
            raise LeagueError("you can only drop players on your roster", 422)
        dropped = mine[drop_id]
        if locks is not None and is_locked(dropped, locks):
            raise LeagueError(f"{dropped['name']} is locked (game already started)", 409)
    added = None
    if add_id is not None:
        added = _player(conn, add_id)
        if added["position"] not in HOLDABLE_POSITIONS or added["nfl_team"] is None:
            raise LeagueError(f"{added['name']} isn't available to add", 422)
        if check_availability:
            st = availability(conn, league_id, add_id)
            if st["state"] == "rostered":
                raise LeagueError(f"{added['name']} is already on a roster", 409)
            if st["state"] == "waivers":
                raise LeagueError(f"{added['name']} is on waivers until {st['available_at']}; submit a waiver claim", 409)
        if locks is not None and is_locked(added, locks):
            raise LeagueError(f"{added['name']} is locked (game already started)", 409)
    remaining = [e for e in entries if e["player_id"] != drop_id]
    counts = slot_counts(conn, league_id)
    slot = None
    if added is not None:
        slot = place_player(remaining, added, counts, prefer_slot=dropped["slot"] if dropped else None, elig=eligibility(conn, league_id))
        if slot is None:
            if dropped:
                raise LeagueError(f"{added['name']} ({added['position']}) has no open spot after dropping {dropped['name']}: the bench is "
                                  f"full and the {dropped['slot']} slot can't hold him. Drop a bench player or one at his position instead", 409)
            raise LeagueError("your roster is full: drop a player to make room", 409)
        problems = roster_problems(remaining + [{**added, "slot": slot}], counts, position_limits(conn, league_id), before=entries)
        if problems:
            raise LeagueError("; ".join(problems), 409)
    if dropped is not None:
        conn.execute("DELETE FROM roster_entries WHERE league_id = ? AND player_id = ?", (league_id, drop_id))
        put_on_waivers(conn, lg, drop_id, now)
    if added is not None:
        conn.execute("DELETE FROM waiver_players WHERE league_id = ? AND player_id = ?", (league_id, add_id))
        conn.execute("INSERT INTO roster_entries (league_id, team_id, player_id, slot, acquired_via, acquired_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (league_id, team_id, add_id, slot, via, iso(now)))
    log_transaction(conn, league_id, now, via, team_id, user_id,
                    {"add": added and {"player_id": add_id, "name": added["name"], "slot": slot, **_tag(added)},
                     "drop": dropped and {"player_id": drop_id, "name": dropped["name"], **_tag(dropped)}})
    return {"added": add_id, "dropped": drop_id, "slot": slot}


def add_drop(
    conn: sqlite3.Connection, league_id: int, user_id: int, team_id: int, add_id: int | None, drop_id: int | None,
    now: datetime, locks: dict[str, bool],
) -> dict:
    """A manager (or the commissioner) adds a free agent and/or drops a player, immediately."""
    role = require_member(conn, league_id, user_id)
    team = team_row(conn, league_id, team_id)
    if role != "commissioner" and team["user_id"] != user_id:
        raise LeagueError("you can only change your own roster", 403)
    with transaction(conn):
        lg = league_row(conn, league_id)
        return apply_add_drop(conn, lg, team_id, add_id, drop_id, now, via="add_drop" if role != "commissioner" or team["user_id"] == user_id else "commissioner",
                              user_id=user_id, locks=locks)
