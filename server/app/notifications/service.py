"""Notifications: written when something happens that a manager should know about, read by the bell in the site header.

`notify_teams` is called from inside the transaction that made the change, so a notification exists exactly when the
change does. Unclaimed teams (no manager yet) are skipped.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

KEEP_DAYS = 90          # read notifications older than this are cleared out
LIST_LIMIT = 50


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def notify_users(conn: sqlite3.Connection, league_id: int | None, user_ids, kind: str, title: str,
                 body: str | None = None, link: str | None = None) -> int:
    ids = sorted({u for u in user_ids if u})
    conn.executemany("INSERT INTO notifications (user_id, league_id, kind, title, body, link) VALUES (?, ?, ?, ?, ?, ?)",
                     [(u, league_id, kind, title[:200], (body or None) and body[:500], link) for u in ids])
    return len(ids)


def notify_teams(conn: sqlite3.Connection, league_id: int, team_ids, kind: str, title: str,
                 body: str | None = None, link: str | None = None, exclude_user: int | None = None) -> int:
    team_ids = sorted({t for t in team_ids if t})
    if not team_ids:
        return 0
    users = [r[0] for r in conn.execute("SELECT user_id FROM teams WHERE league_id = ? AND id IN (%s) AND user_id IS NOT NULL"
                                        % ",".join("?" * len(team_ids)), (league_id, *team_ids))]
    return notify_users(conn, league_id, [u for u in users if u != exclude_user], kind, title, body, link)


def summary(conn: sqlite3.Connection, user_id: int) -> dict:
    """What the bell polls: how many are unread and the newest id (so the page knows when to reload the list)."""
    r = conn.execute("SELECT COUNT(*) FILTER (WHERE read_at IS NULL), MAX(id) FROM notifications WHERE user_id = ?", (user_id,)).fetchone()
    return {"unread": r[0] or 0, "latest_id": r[1] or 0}


def listing(conn: sqlite3.Connection, user_id: int, limit: int = LIST_LIMIT, after: int = 0) -> dict:
    """The newest `limit` notifications; `after`: only those newer than that id (the phone app's background check)."""
    rows = conn.execute(
        """SELECT n.id, n.league_id, l.name AS league_name, n.kind, n.title, n.body, n.link, n.created_at, n.read_at
           FROM notifications n LEFT JOIN leagues l ON l.id = n.league_id
           WHERE n.user_id = ? AND n.id > ? ORDER BY n.id DESC LIMIT ?""", (user_id, after, limit)).fetchall()
    return {**summary(conn, user_id), "items": [{**dict(r), "read": r["read_at"] is not None} for r in rows]}


def mark_read(conn: sqlite3.Connection, user_id: int, ids: list[int] | None) -> dict:
    """Mark these (or, with ids None, all) of the person's notifications as read. Other people's ids are ignored."""
    now = _now()
    with conn:
        if ids is None:
            conn.execute("UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL", (now, user_id))
        elif ids:
            conn.execute("UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL AND id IN (%s)" % ",".join("?" * len(ids)),
                         (now, user_id, *ids))
        conn.execute("DELETE FROM notifications WHERE user_id = ? AND read_at IS NOT NULL AND created_at < strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)",
                     (user_id, f"-{KEEP_DAYS} days"))
    return summary(conn, user_id)
