"""Private messages: one thread between each pair of members of a league. The recipient gets a notification per message.

Threads are league-scoped: two people in two leagues together have a separate thread in each.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from ..db import transaction
from ..leagues.service import LeagueError, role_in
from ..notifications.service import notify_users
from . import media
from .service import _clean, _now

PM_MAX = 2000
PM_PER_MINUTE = 20


def _members(conn: sqlite3.Connection, league_id: int) -> list[dict]:
    """Everyone in the league with the team they manage (a commissioner without a team has none)."""
    rows = conn.execute(
        """SELECT m.user_id, u.display_name, m.role, t.id AS team_id, t.name AS team_name, t.abbrev, t.logo, t.owner_name
           FROM league_members m JOIN users u ON u.id = m.user_id
           LEFT JOIN teams t ON t.id = (SELECT id FROM teams WHERE league_id = m.league_id AND user_id = m.user_id ORDER BY id LIMIT 1)
           WHERE m.league_id = ? ORDER BY COALESCE(t.name, u.display_name)""", (league_id,)).fetchall()
    return [{"user_id": r["user_id"], "name": r["display_name"], "role": r["role"],
             "team": None if r["team_id"] is None else {"team_id": r["team_id"], "name": r["team_name"], "abbrev": r["abbrev"],
                                                        "logo": r["logo"], "owner_name": r["owner_name"]}} for r in rows]


def _other(conn: sqlite3.Connection, league_id: int, user_id: int, other_id: int) -> None:
    if other_id == user_id:
        raise LeagueError("you can't message yourself", 422)
    if role_in(conn, league_id, other_id) is None:
        raise LeagueError("that person isn't in this league", 404)


def threads(conn: sqlite3.Connection, league_id: int, user_id: int) -> dict:
    """Every other member of the league, with the last message between you and how many of theirs you haven't read."""
    last = {r["other"]: r for r in conn.execute(
        """SELECT CASE WHEN from_user = :me THEN to_user ELSE from_user END AS other, MAX(id) AS id
           FROM direct_messages WHERE league_id = :lg AND (from_user = :me OR to_user = :me) GROUP BY other""",
        {"me": user_id, "lg": league_id})}
    msgs = {r["id"]: r for r in conn.execute(
        "SELECT id, from_user, body, created_at FROM direct_messages WHERE id IN (%s)" % ",".join("?" * len(last)),
        tuple(r["id"] for r in last.values()))} if last else {}
    unread = {r["from_user"]: r["n"] for r in conn.execute(
        """SELECT from_user, COUNT(*) AS n FROM direct_messages WHERE league_id = ? AND to_user = ? AND read_at IS NULL
           GROUP BY from_user""", (league_id, user_id))}
    out = []
    for m in _members(conn, league_id):
        if m["user_id"] == user_id:
            continue
        lm = msgs.get(last[m["user_id"]]["id"]) if m["user_id"] in last else None
        out.append({**m, "unread": unread.get(m["user_id"], 0),
                    "last": None if lm is None else {"id": lm["id"], "body": lm["body"][:160] or "Attachment", "at": lm["created_at"],
                                                     "mine": lm["from_user"] == user_id}})
    out.sort(key=lambda t: (t["last"] is None, -(t["last"]["id"] if t["last"] else 0)))
    return {"threads": out, "unread": sum(unread.values())}


def thread(conn: sqlite3.Connection, league_id: int, user_id: int, other_id: int, after: int = 0, before: int | None = None,
           limit: int = 50) -> dict:
    """The messages between you and `other_id` (oldest first), newest `limit`; reading them marks theirs read."""
    _other(conn, league_id, user_id, other_id)
    where, args = "league_id = ? AND ((from_user = ? AND to_user = ?) OR (from_user = ? AND to_user = ?))", \
        [league_id, user_id, other_id, other_id, user_id]
    if after:
        where += " AND id > ?"
        args.append(after)
    if before:
        where += " AND id < ?"
        args.append(before)
    rows = conn.execute(f"SELECT id, from_user, body, created_at, read_at, media_id FROM direct_messages WHERE {where} ORDER BY id DESC LIMIT ?",
                        (*args, limit)).fetchall()
    conn.execute("UPDATE direct_messages SET read_at = ? WHERE league_id = ? AND from_user = ? AND to_user = ? AND read_at IS NULL",
                 (_now(), league_id, other_id, user_id))
    who = next((m for m in _members(conn, league_id) if m["user_id"] == other_id), None)
    return {"with": who, "more": len(rows) == limit,
            "messages": [{"id": r["id"], "body": r["body"], "at": r["created_at"], "mine": r["from_user"] == user_id,
                          "read": r["read_at"] is not None, "media": media.by_id(conn, r["media_id"])} for r in reversed(rows)]}


def send(conn: sqlite3.Connection, league_id: int, user_id: int, other_id: int, body: str, media_id: int | None = None) -> dict:
    _other(conn, league_id, user_id, other_id)
    att = media.attachable(conn, league_id, user_id, media_id)
    text = (body or "").strip() if att else _clean(body, PM_MAX, "message")
    if len(text) > PM_MAX:
        raise LeagueError(f"message is too long (at most {PM_MAX} characters)", 422)
    since = (datetime.now(timezone.utc) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S")
    if conn.execute("SELECT COUNT(*) FROM direct_messages WHERE from_user = ? AND created_at >= ?", (user_id, since)).fetchone()[0] >= PM_PER_MINUTE:
        raise LeagueError("slow down: too many messages in the last minute", 429)
    me = next((m for m in _members(conn, league_id) if m["user_id"] == user_id), None) or {"name": "A member", "team": None}
    sender = me["team"]["name"] if me["team"] else me["name"]
    with transaction(conn):
        mid = conn.execute("INSERT INTO direct_messages (league_id, from_user, to_user, body, created_at, media_id) VALUES (?, ?, ?, ?, ?, ?)",
                           (league_id, user_id, other_id, text, _now(), att)).lastrowid
        att_view = media.by_id(conn, att)
        preview = text[:200] or {"image": "Sent a picture", "gif": "Sent a GIF", "video": "Sent a video"}[att_view["kind"]]
        notify_users(conn, league_id, [other_id], "pm", f"Message from {sender}", preview,
                     f"/pages/my-team.html#/roster/messages?with={user_id}")
    return {"id": mid, "body": text, "at": _now(), "mine": True, "read": False, "media": att_view}
