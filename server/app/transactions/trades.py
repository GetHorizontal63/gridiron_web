"""Trades between two or more teams: propose, accept, review period with veto votes, execution.

Life of a trade: proposed -> (every other team accepts) accepted -> review period (members not in the trade may vote to
veto; enough votes cancels it) -> executed. It can also be declined (by any team in it), cancelled by the proposer,
vetoed, or fail if rosters stopped being legal. A team can also drop players as part of the trade, to make room for what
it receives: the proposer names its drops with the offer and every other team names its own when it accepts; they go
to waivers when the trade goes through. Each player in a trade goes from one team in it to another, so a
three-team deal can send a player from A to B, one from B to C and one from C to A. Legality is checked at every step
because rosters change while a trade is waiting.

A player can be in any number of open offers. Once one trade is accepted by every team in it, every other open trade
that involves any of its players (traded or dropped) is cancelled, and those players can't be put in a new offer until
that trade is done (executed, vetoed or failed).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from ..db import transaction
from ..leagues.service import LeagueError, require_commissioner, require_member, role_in
from ..rosters.service import eligibility, is_locked, roster as team_roster, slot_counts, team_row
from . import moves
from .moves import league_row, log_transaction, place_player, position_limits, put_on_waivers, roster_problems
from .times import iso, parse_iso
from ..notifications.service import notify_teams

MAX_TEAMS = 6   # teams in one trade


# -- notifications ----------------------------------------------------------------------------------------------------------------


def _link(league_id: int) -> str:
    return f"/pages/members/trades.html?league={league_id}"


def _names(conn: sqlite3.Connection, league_id: int) -> dict[int, str]:
    return {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM teams WHERE league_id = ?", (league_id,))}


def _for_team(items: list[dict], team_id: int) -> str:
    """'You get A, B · you give C' for one team in a trade."""
    gets = [i["name"] for i in items if i["to_team_id"] == team_id]
    gives = [i["name"] for i in items if i["from_team_id"] == team_id]
    return "You get " + (", ".join(gets) or "nothing") + " · you give " + (", ".join(gives) or "nothing")


def _tell(conn: sqlite3.Connection, league_id: int, trade_id: int, teams, kind: str, title: str, exclude_user: int | None = None,
          body: str | None = None) -> None:
    """Notify each team's manager; without a `body`, each gets their own side of the trade."""
    items = _items(conn, trade_id)
    for t in teams:
        notify_teams(conn, league_id, [t], kind, title, body if body is not None else _for_team(items, t), _link(league_id), exclude_user)


def _trade(conn: sqlite3.Connection, league_id: int, trade_id: int) -> sqlite3.Row:
    t = conn.execute("SELECT * FROM trades WHERE id = ? AND league_id = ?", (trade_id, league_id)).fetchone()
    if t is None:
        raise LeagueError("trade not found", 404)
    return t


def _items(conn: sqlite3.Connection, trade_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT i.player_id, p.name, p.position, p.nfl_team, i.from_team_id, i.to_team_id FROM trade_items i "
        "JOIN players p ON p.id = i.player_id WHERE i.trade_id = ? ORDER BY i.from_team_id, p.name", (trade_id,))]


def _drops(conn: sqlite3.Connection, trade_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT d.team_id, d.player_id, p.name, p.position, p.nfl_team FROM trade_drops d JOIN players p ON p.id = d.player_id "
        "WHERE d.trade_id = ? ORDER BY d.team_id, p.name", (trade_id,))]


def _set_drops(conn: sqlite3.Connection, league_id: int, trade_id: int, team_id: int, drops: list[int] | None) -> None:
    """Replace one team's drops for a trade. Each must be on that team's roster and not already in the trade."""
    drops = list(dict.fromkeys(int(d) for d in (drops or [])))
    owned = {e["player_id"] for e in team_roster(conn, league_id, team_id)}
    traded = {i["player_id"] for i in _items(conn, trade_id)}
    for pid in drops:
        if pid not in owned:
            raise LeagueError("you can only drop players on your own roster", 422)
        if pid in traded:
            raise LeagueError("a player in the trade can't also be dropped", 422)
    conn.execute("DELETE FROM trade_drops WHERE trade_id = ? AND team_id = ?", (trade_id, team_id))
    conn.executemany("INSERT INTO trade_drops (trade_id, team_id, player_id) VALUES (?, ?, ?)", [(trade_id, team_id, d) for d in drops])


def _players_in(conn: sqlite3.Connection, trade_id: int) -> dict[int, str]:
    """{player id: name} for everyone a trade moves or drops."""
    out = {i["player_id"]: i["name"] for i in _items(conn, trade_id)}
    out.update({d["player_id"]: d["name"] for d in _drops(conn, trade_id)})
    return out


def _check_not_committed(conn: sqlite3.Connection, league_id: int, trade_id: int) -> None:
    """Refuse a trade that involves a player already in an accepted trade (one in its review period)."""
    players = _players_in(conn, trade_id)
    if not players:
        return
    marks = ",".join("?" * len(players))
    row = conn.execute(
        f"""SELECT x.player_id FROM (SELECT trade_id, player_id FROM trade_items UNION ALL SELECT trade_id, player_id FROM trade_drops) x
            JOIN trades t ON t.id = x.trade_id
            WHERE t.league_id = ? AND t.status = 'accepted' AND t.id <> ? AND x.player_id IN ({marks}) LIMIT 1""",
        (league_id, trade_id, *players)).fetchone()
    if row:
        raise LeagueError(f"{players[row['player_id']]} is already in an accepted trade that's waiting to go through", 409)


def _cancel_conflicts(conn: sqlite3.Connection, league_id: int, trade_id: int, now: datetime) -> list[int]:
    """This trade was accepted by everyone: cancel every other open trade involving any of its players."""
    players = _players_in(conn, trade_id)
    if not players:
        return []
    marks = ",".join("?" * len(players))
    rows = conn.execute(
        f"""SELECT DISTINCT t.id, x.player_id FROM (SELECT trade_id, player_id FROM trade_items UNION ALL SELECT trade_id, player_id FROM trade_drops) x
            JOIN trades t ON t.id = x.trade_id
            WHERE t.league_id = ? AND t.status IN ('proposed', 'accepted') AND t.id <> ? AND x.player_id IN ({marks})""",
        (league_id, trade_id, *players)).fetchall()
    hit: dict[int, list[str]] = {}
    for r in rows:
        hit.setdefault(r["id"], []).append(players[r["player_id"]])
    names = _names(conn, league_id)
    accepted = " ⇄ ".join(names[p] for p in party_ids(conn, trade_id))
    for other, who in hit.items():
        who = sorted(set(who))
        reason = f"{', '.join(who)} {'is' if len(who) == 1 else 'are'} in another trade that was accepted ({accepted})"
        conn.execute("UPDATE trades SET status = 'cancelled', reason = ?, responded_at = ? WHERE id = ?", (reason, iso(now), other))
        _tell(conn, league_id, other, party_ids(conn, other), "trade_cancelled", "Trade cancelled: " + ", ".join(who) + " went in another deal",
              body=reason)
    return sorted(hit)


def _parties(conn: sqlite3.Connection, trade_id: int) -> list[dict]:
    """Every team in the trade, proposer first, with its answer so far."""
    return [dict(r) for r in conn.execute(
        """SELECT team_id, response, responded_at FROM trade_parties WHERE trade_id = ?
           ORDER BY response <> 'proposer', rowid""", (trade_id,))]


def party_ids(conn: sqlite3.Connection, trade_id: int) -> list[int]:
    return [p["team_id"] for p in _parties(conn, trade_id)]


def view_trade(conn: sqlite3.Connection, t: sqlite3.Row) -> dict:
    votes = conn.execute("SELECT COUNT(*) FROM trade_votes WHERE trade_id = ?", (t["id"],)).fetchone()[0]
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM teams WHERE league_id = ?", (t["league_id"],))}
    parties = [{**p, "name": names.get(p["team_id"])} for p in _parties(conn, t["id"])]
    return {**{k: t[k] for k in ("id", "status", "note", "reason", "proposed_at", "responded_at", "review_ends_at", "executed_at")},
            "proposer": {"team_id": t["proposer_team_id"], "name": names.get(t["proposer_team_id"])},
            "recipient": {"team_id": t["recipient_team_id"], "name": names.get(t["recipient_team_id"])},
            "parties": parties, "items": _items(conn, t["id"]), "drops": _drops(conn, t["id"]), "veto_votes": votes}


def list_trades(conn: sqlite3.Connection, league_id: int, status: str | None = None, team_id: int | None = None) -> list[dict]:
    q, args = "SELECT * FROM trades WHERE league_id = ?", [league_id]
    if status:
        q += " AND status = ?"
        args.append(status)
    if team_id:
        q += " AND id IN (SELECT trade_id FROM trade_parties WHERE team_id = ?)"
        args.append(team_id)
    return [view_trade(conn, t) for t in conn.execute(q + " ORDER BY id DESC", args)]


def _legal(conn: sqlite3.Connection, lg: sqlite3.Row, trade: sqlite3.Row, items: list[dict], locks: dict[str, bool] | None,
           *, for_execution: bool, room_for: set[int] | None = None) -> list[str]:
    """Everything that must still be true for the trade to go through. Empty list = fine. `room_for` limits the roster
    size / position checks to those teams: a team that hasn't answered yet can still make room with drops when it accepts."""
    problems: list[str] = []
    counts, limits = slot_counts(conn, lg["id"]), position_limits(conn, lg["id"])
    teams = party_ids(conn, trade["id"])
    rosters = {t: {e["player_id"]: e for e in team_roster(conn, lg["id"], t)} for t in teams}
    drops = _drops(conn, trade["id"])
    for it in items:
        if it["player_id"] not in rosters[it["from_team_id"]]:
            problems.append(f"{it['name']} is no longer on that roster")
        elif for_execution and locks is not None and is_locked(rosters[it["from_team_id"]][it["player_id"]], locks):
            problems.append(f"{it['name']} is locked (game already started)")
    for d in drops:
        if d["player_id"] not in rosters.get(d["team_id"], {}):
            problems.append(f"{d['name']} (to be dropped) is no longer on that roster")
        elif for_execution and locks is not None and is_locked(rosters[d["team_id"]][d["player_id"]], locks):
            problems.append(f"{d['name']} (to be dropped) is locked (game already started)")
    if problems:
        return problems
    for t in teams:
        if room_for is not None and t not in room_for:
            continue
        out = {i["player_id"] for i in items if i["from_team_id"] == t} | {d["player_id"] for d in drops if d["team_id"] == t}
        incoming = [i for i in items if i["to_team_id"] == t]
        after = [e for pid, e in rosters[t].items() if pid not in out]
        for it in incoming:
            slot = place_player(after, {"position": it["position"]}, counts, elig=eligibility(conn, lg["id"]))
            if slot is None:
                problems.append(f"{team_row(conn, lg['id'], t)['name']} wouldn't have room for {it['name']} (drop a player to make room)")
                break
            after = after + [{"player_id": it["player_id"], "position": it["position"], "slot": slot}]
        else:
            problems += [f"{team_row(conn, lg['id'], t)['name']}: {p}"
                         for p in roster_problems(after, counts, limits, before=list(rosters[t].values()))]
    return problems


def propose(
    conn: sqlite3.Connection, league_id: int, user_id: int, from_team: int, to_team: int, give: list[int], get: list[int],
    note: str | None, now: datetime, locks: dict[str, bool] | None = None, drops: list[int] | None = None,
    counter_of: int | None = None,
) -> dict:
    """A two-team offer: `from_team` sends `give` to `to_team` and receives `get`."""
    if from_team == to_team:
        raise LeagueError("pick a different team to trade with", 422)
    if not give and not get:
        raise LeagueError("a trade needs at least one player", 422)
    if len(set(give)) != len(give) or len(set(get)) != len(get):
        raise LeagueError("a player appears twice", 422)
    items = [{"player_id": p, "from_team_id": from_team, "to_team_id": to_team} for p in give] + \
            [{"player_id": p, "from_team_id": to_team, "to_team_id": from_team} for p in get]
    return propose_items(conn, league_id, user_id, from_team, items, note, now, locks, drops, counter_of)


def propose_items(
    conn: sqlite3.Connection, league_id: int, user_id: int, proposer: int, items: list[dict], note: str | None,
    now: datetime, locks: dict[str, bool] | None = None, drops: list[int] | None = None, counter_of: int | None = None,
) -> dict:
    """`counter_of`: the offer made to the proposer that this one answers; it ends (declined) and its teams hear it was countered.
    An offer between any number of teams. `drops`: players the proposer releases when it goes through. `items`: [{player_id, from_team_id, to_team_id}]. The teams in the trade are
    every team that sends or receives a player; the proposer must be one of them."""
    role = require_member(conn, league_id, user_id)
    mine = team_row(conn, league_id, proposer)
    if role != "commissioner" and mine["user_id"] != user_id:
        raise LeagueError("you can only propose trades for your own team", 403)
    moves.require_in_season(league_row(conn, league_id))
    if not items:
        raise LeagueError("a trade needs at least one player", 422)
    pids = [int(i["player_id"]) for i in items]
    if len(set(pids)) != len(pids):
        raise LeagueError("a player appears twice", 422)
    if any(i["from_team_id"] == i["to_team_id"] for i in items):
        raise LeagueError("a player has to go to a different team", 422)
    involved = {t for i in items for t in (i["from_team_id"], i["to_team_id"])}
    if proposer not in involved:
        raise LeagueError("your team has to send or receive a player in the trade", 422)
    parties = [proposer] + sorted(involved - {proposer})
    if len(parties) > MAX_TEAMS:
        raise LeagueError(f"a trade can have at most {MAX_TEAMS} teams", 422)
    with transaction(conn):
        lg = league_row(conn, league_id)
        if lg["trade_deadline"] and now > parse_iso(lg["trade_deadline"]):
            raise LeagueError("the trade deadline has passed", 409)
        if counter_of is not None:
            orig = _trade(conn, league_id, counter_of)
            if orig["status"] != "proposed":
                raise LeagueError(f"that offer is already {orig['status']}", 409)
            if proposer not in {p["team_id"] for p in _parties(conn, counter_of) if p["response"] == "pending"}:
                raise LeagueError("you can only counter an offer made to your team", 409)
        names, owned = {}, {}
        for t in parties:
            names[t] = team_row(conn, league_id, t)["name"]                 # 404 for a team outside this league
            owned[t] = {e["player_id"] for e in team_roster(conn, league_id, t)}
        for i in items:
            if int(i["player_id"]) not in owned[i["from_team_id"]]:
                raise LeagueError("you can only offer players on your roster" if i["from_team_id"] == proposer
                                  else f"you can only ask for players on {names[i['from_team_id']]}'s roster", 422)
        tid = conn.execute(
            "INSERT INTO trades (league_id, proposer_team_id, recipient_team_id, note, proposed_at) VALUES (?, ?, ?, ?, ?)",
            (league_id, proposer, parties[1], (note or "").strip()[:300] or None, iso(now))).lastrowid
        conn.execute("INSERT INTO trade_parties (trade_id, team_id, response, responded_at) VALUES (?, ?, 'proposer', ?)",
                     (tid, proposer, iso(now)))
        for t in parties[1:]:
            conn.execute("INSERT INTO trade_parties (trade_id, team_id) VALUES (?, ?)", (tid, t))
        for i in items:
            conn.execute("INSERT INTO trade_items VALUES (?, ?, ?, ?)", (tid, int(i["player_id"]), i["from_team_id"], i["to_team_id"]))
        _set_drops(conn, league_id, tid, proposer, drops)
        _check_not_committed(conn, league_id, tid)
        problems = _legal(conn, lg, _trade(conn, league_id, tid), _items(conn, tid), locks, for_execution=False, room_for={proposer})
        if problems:
            raise LeagueError("; ".join(problems), 409)  # rolls back the inserts above
        told: set[int] = set()
        if counter_of is not None:
            conn.execute("UPDATE trade_parties SET response = 'declined', responded_at = ? WHERE trade_id = ? AND team_id = ?",
                         (iso(now), counter_of, proposer))
            conn.execute("UPDATE trades SET status = 'declined', responded_at = ? WHERE id = ?", (iso(now), counter_of))
            before = [p for p in party_ids(conn, counter_of) if p != proposer]
            told = {p for p in before if p in parties}
            # the teams in the new offer see their side of it; anyone left out just hears the old offer ended
            _tell(conn, league_id, tid, sorted(told), "trade_countered", f"{names[proposer]} countered your trade offer")
            _tell(conn, league_id, counter_of, [p for p in before if p not in told], "trade_countered",
                  f"{team_row(conn, league_id, proposer)['name']} countered the trade offer",
                  body="The offer you were part of ended; they sent a different one.")
        others = " and ".join(names[t] for t in parties[1:])
        _tell(conn, league_id, tid, [p for p in parties[1:] if p not in told], "trade_offer",
              f"Trade offer from {names[proposer]}" + (f" (with {others})" if len(parties) > 2 else ""))
    return {"trade_id": tid, "teams": parties, "countered": counter_of}


def respond(conn: sqlite3.Connection, league_id: int, user_id: int, trade_id: int, accept: bool, now: datetime,
            locks: dict[str, bool] | None = None, team_id: int | None = None, drops: list[int] | None = None) -> dict:
    """A team being offered the trade accepts or declines (the commissioner may answer for any of them; `team_id` says
    which). One decline ends the trade; once every team has accepted, the review period starts."""
    with transaction(conn):
        t, lg = _trade(conn, league_id, trade_id), league_row(conn, league_id)
        role = require_member(conn, league_id, user_id)
        if t["status"] != "proposed":
            raise LeagueError(f"this trade is already {t['status']}", 409)
        pending = [p["team_id"] for p in _parties(conn, trade_id) if p["response"] == "pending"]
        owners = {tid: team_row(conn, league_id, tid)["user_id"] for tid in pending}
        if team_id is not None:
            if team_id not in pending:
                raise LeagueError("that team has nothing to answer on this trade", 409)
            if role != "commissioner" and owners[team_id] != user_id:
                raise LeagueError("only the team being offered the trade can respond", 403)
            who = team_id
        else:
            who = next((tid for tid in pending if owners[tid] == user_id), None)
            if who is None and role == "commissioner" and pending:
                who = pending[0]
            if who is None:
                raise LeagueError("only the team being offered the trade can respond", 403)
        if not accept:
            conn.execute("UPDATE trade_parties SET response = 'declined', responded_at = ? WHERE trade_id = ? AND team_id = ?",
                         (iso(now), trade_id, who))
            conn.execute("UPDATE trades SET status = 'declined', responded_at = ? WHERE id = ?", (iso(now), trade_id))
            names = _names(conn, league_id)
            _tell(conn, league_id, trade_id, [p for p in party_ids(conn, trade_id) if p != who], "trade_declined",
                  f"{names[who]} declined the trade")
            return {"status": "declined"}
        if lg["trade_deadline"] and now > parse_iso(lg["trade_deadline"]):
            raise LeagueError("the trade deadline has passed", 409)
        if drops is not None:
            _set_drops(conn, league_id, trade_id, who, drops)
        _check_not_committed(conn, league_id, trade_id)
        answered = {p["team_id"] for p in _parties(conn, trade_id) if p["response"] in ("proposer", "accepted")} | {who}
        problems = _legal(conn, lg, t, _items(conn, trade_id), locks, for_execution=False, room_for=answered)
        if problems:
            raise LeagueError("; ".join(problems), 409)              # rolls back the drops just set
        conn.execute("UPDATE trade_parties SET response = 'accepted', responded_at = ? WHERE trade_id = ? AND team_id = ?",
                     (iso(now), trade_id, who))
        waiting = [tid for tid in pending if tid != who]
        names = _names(conn, league_id)
        if waiting:
            _tell(conn, league_id, trade_id, [p for p in party_ids(conn, trade_id) if p != who], "trade_accepted",
                  f"{names[who]} accepted the trade", body="Still waiting on " + ", ".join(names[w] for w in waiting))
            return {"status": "proposed", "waiting_on": waiting}
        ends = now + timedelta(hours=lg["trade_review_hours"])
        conn.execute("UPDATE trades SET status = 'accepted', responded_at = ?, review_ends_at = ? WHERE id = ?",
                     (iso(now), iso(ends), trade_id))
        cancelled = _cancel_conflicts(conn, league_id, trade_id, now)
        parties = party_ids(conn, trade_id)
        title = " ⇄ ".join(names[p] for p in parties)
        if lg["trade_review_hours"] > 0:
            _tell(conn, league_id, trade_id, parties, "trade_review", "Trade accepted: " + title,
                  body=f"Every team agreed. It goes through after the {lg['trade_review_hours']}-hour review.")
            others = [r["id"] for r in conn.execute("SELECT id FROM teams WHERE league_id = ?", (league_id,)) if r["id"] not in parties]
            notify_teams(conn, league_id, others, "trade_vote", "Trade up for review: " + title,
                         f"Vote to veto within {lg['trade_review_hours']} hours if it isn't fair.", _link(league_id))
        if lg["trade_review_hours"] == 0:
            return {**_execute(conn, lg, _trade(conn, league_id, trade_id), now, locks, user_id), "cancelled_trades": cancelled}
    return {"status": "accepted", "review_ends_at": iso(ends), "cancelled_trades": cancelled}


def cancel(conn: sqlite3.Connection, league_id: int, user_id: int, trade_id: int, now: datetime) -> dict:
    """The proposer withdraws a proposal that hasn't been accepted by everyone."""
    with transaction(conn):
        t = _trade(conn, league_id, trade_id)
        role = require_member(conn, league_id, user_id)
        if role != "commissioner" and team_row(conn, league_id, t["proposer_team_id"])["user_id"] != user_id:
            raise LeagueError("only the proposing team can cancel", 403)
        if t["status"] != "proposed":
            raise LeagueError(f"this trade is already {t['status']}", 409)
        conn.execute("UPDATE trades SET status = 'cancelled', responded_at = ? WHERE id = ?", (iso(now), trade_id))
        _tell(conn, league_id, trade_id, [p for p in party_ids(conn, trade_id) if p != t["proposer_team_id"]], "trade_cancelled",
              f"{_names(conn, league_id)[t['proposer_team_id']]} withdrew their trade offer")
    return {"status": "cancelled"}


def vote_veto(conn: sqlite3.Connection, league_id: int, user_id: int, trade_id: int, now: datetime) -> dict:
    """A league member (not one of the managers in the trade) votes to veto during the review period. Enough votes cancel it."""
    with transaction(conn):
        t, lg = _trade(conn, league_id, trade_id), league_row(conn, league_id)
        require_member(conn, league_id, user_id)
        parties = {team_row(conn, league_id, p)["user_id"] for p in party_ids(conn, trade_id)}
        if user_id in parties:
            raise LeagueError("the managers in a trade can't vote on it", 403)
        if t["status"] != "accepted" or now >= parse_iso(t["review_ends_at"]):
            raise LeagueError("this trade isn't in its review period", 409)
        if conn.execute("SELECT 1 FROM trade_votes WHERE trade_id = ? AND user_id = ?", (trade_id, user_id)).fetchone():
            raise LeagueError("you already voted on this trade", 409)
        conn.execute("INSERT INTO trade_votes VALUES (?, ?, ?)", (trade_id, user_id, iso(now)))
        votes = conn.execute("SELECT COUNT(*) FROM trade_votes WHERE trade_id = ?", (trade_id,)).fetchone()[0]
        if votes >= lg["trade_veto_votes"]:
            conn.execute("UPDATE trades SET status = 'vetoed', reason = ? WHERE id = ?",
                         (f"vetoed by a league vote ({votes} of {lg['trade_veto_votes']} needed)", trade_id))
            log_transaction(conn, league_id, now, "trade_vetoed", None, None, {"trade_id": trade_id, "votes": votes})
            _tell(conn, league_id, trade_id, party_ids(conn, trade_id), "trade_vetoed", "Your trade was vetoed by a league vote")
            return {"status": "vetoed", "votes": votes}
    return {"status": "accepted", "votes": votes, "needed": lg["trade_veto_votes"]}


def commissioner_decide(conn: sqlite3.Connection, league_id: int, user_id: int, trade_id: int, approve: bool, now: datetime,
                        locks: dict[str, bool] | None = None) -> dict:
    """Commissioner override: push an accepted trade through now, or void a pending one."""
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        t, lg = _trade(conn, league_id, trade_id), league_row(conn, league_id)
        if t["status"] not in ("proposed", "accepted"):
            raise LeagueError(f"this trade is already {t['status']}", 409)
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'trade.commissioner', ?)",
                     (league_id, user_id, f"{trade_id}: {'approve' if approve else 'veto'}"))
        if not approve:
            conn.execute("UPDATE trades SET status = 'vetoed', reason = 'vetoed by the commissioner', responded_at = ? WHERE id = ?",
                         (iso(now), trade_id))
            log_transaction(conn, league_id, now, "trade_vetoed", None, user_id, {"trade_id": trade_id, "by": "commissioner"})
            _tell(conn, league_id, trade_id, party_ids(conn, trade_id), "trade_vetoed", "Your trade was vetoed by the commissioner")
            return {"status": "vetoed"}
        if t["status"] != "accepted":
            raise LeagueError("not every team has accepted yet", 409)
        # approved: skip the rest of the review. If players are locked it waits, and goes through at the first run after
        # their games are over (the review end is now, so nothing else holds it)
        conn.execute("UPDATE trades SET review_ends_at = ? WHERE id = ?", (iso(now), trade_id))
        return _execute(conn, lg, _trade(conn, league_id, trade_id), now, locks, user_id)


def _execute(conn: sqlite3.Connection, lg: sqlite3.Row, t: sqlite3.Row, now: datetime, locks: dict[str, bool] | None,
             user_id: int | None) -> dict:
    """Move the players. Caller holds the transaction. A trade that is no longer legal is marked failed."""
    items = _items(conn, t["id"])
    problems = _legal(conn, lg, t, items, locks, for_execution=True)
    if problems:
        if any("locked" in p for p in problems) and not any("no longer" in p or "room" in p or "at most" in p for p in problems):
            waiting = "; ".join(problems) + ". It goes through once their games are over."
            conn.execute("UPDATE trades SET reason = ? WHERE id = ?", (waiting, t["id"]))   # shown on the trade until then
            return {"status": "accepted", "waiting": waiting}
        conn.execute("UPDATE trades SET status = 'failed', reason = ? WHERE id = ?", ("; ".join(problems), t["id"]))
        _tell(conn, lg["id"], t["id"], party_ids(conn, t["id"]), "trade_failed", "Your trade couldn't go through", body="; ".join(problems))
        return {"status": "failed", "reason": "; ".join(problems)}
    counts = slot_counts(conn, lg["id"])
    drops = _drops(conn, t["id"])
    for d in drops:  # released to waivers before anyone arrives, to make room
        conn.execute("DELETE FROM roster_entries WHERE league_id = ? AND player_id = ?", (lg["id"], d["player_id"]))
        put_on_waivers(conn, lg, d["player_id"], now)
        log_transaction(conn, lg["id"], now, "add_drop", d["team_id"], user_id,
                        {"drop": {"player_id": d["player_id"], "name": d["name"], "position": d["position"], "nfl_team": d["nfl_team"]},
                         "add": None, "trade_id": t["id"]})
    for it in items:  # everyone leaves first: a player can only be on one roster, so arrivals must wait until departures are done
        conn.execute("DELETE FROM roster_entries WHERE league_id = ? AND player_id = ?", (lg["id"], it["player_id"]))
    parties = party_ids(conn, t["id"])
    for team_id in parties:
        for it in [i for i in items if i["to_team_id"] == team_id]:
            entries = team_roster(conn, lg["id"], team_id)
            slot = place_player(entries, {"position": it["position"]}, counts, elig=eligibility(conn, lg["id"]))
            conn.execute("INSERT INTO roster_entries (league_id, team_id, player_id, slot, acquired_via, acquired_at) VALUES (?, ?, ?, ?, 'trade', ?)",
                         (lg["id"], team_id, it["player_id"], slot, iso(now)))
    conn.execute("UPDATE trades SET status = 'executed', executed_at = ?, reason = NULL WHERE id = ?", (iso(now), t["id"]))
    _tell(conn, lg["id"], t["id"], parties, "trade_executed", "Trade complete: your new players are on your roster")
    log_transaction(conn, lg["id"], now, "trade", t["proposer_team_id"], user_id,
                    {"trade_id": t["id"], "with_team_id": t["recipient_team_id"], "teams": parties,
                     "items": [{"player_id": i["player_id"], "name": i["name"], "from": i["from_team_id"], "to": i["to_team_id"]} for i in items]})
    return {"status": "executed"}


def process_trades(conn: sqlite3.Connection, league_id: int, now: datetime, locks: dict[str, bool] | None) -> dict:
    """Execute every accepted trade whose review period is over. Trades held up only by locked players wait for the next run."""
    lg = league_row(conn, league_id)
    executed = failed = waiting = 0
    for t in conn.execute("SELECT * FROM trades WHERE league_id = ? AND status = 'accepted' AND review_ends_at <= ? ORDER BY id",
                          (league_id, iso(now))).fetchall():
        with transaction(conn):
            out = _execute(conn, lg, _trade(conn, league_id, t["id"]), now, locks, None)
        executed += out["status"] == "executed"
        failed += out["status"] == "failed"
        waiting += out["status"] == "accepted"
    return {"executed": executed, "failed": failed, "waiting": waiting}
