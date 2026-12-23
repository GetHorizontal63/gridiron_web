"""Hosting more than one league on one install.

The site admin makes host links (`/host?token=...`). Whoever redeems one (signing up, or with the account they already
have) may start one league here and is its commissioner. A link works once and expires; only its hash is stored.
Leagues started this way are private to their members: only the league family set up from the install's history
(`leagues.public_history`) goes into the public league.db.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from ..security import new_token, token_hash
from ..site import service as site


class HostError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _now() -> str:
    return _iso(datetime.now(timezone.utc))


def create_link(conn: sqlite3.Connection, admin_id: int, days: int, note: str | None) -> dict:
    site.require_admin(conn, admin_id)
    if not 1 <= days <= 60:
        raise HostError("a host link lasts 1 to 60 days", 422)
    token = new_token()
    expires = _iso(datetime.now(timezone.utc) + timedelta(days=days))
    link_id = conn.execute("INSERT INTO host_invites (token_hash, note, created_by, expires_at) VALUES (?, ?, ?, ?)",
                           (token_hash(token), (note or "").strip()[:80] or None, admin_id, expires)).lastrowid
    return {"id": link_id, "token": token, "expires_at": expires, "note": (note or "").strip()[:80] or None}


def list_links(conn: sqlite3.Connection, admin_id: int) -> list[dict]:
    site.require_admin(conn, admin_id)
    now = _now()
    out = []
    for r in conn.execute("""SELECT h.id, h.note, h.created_at, h.expires_at, h.used_at, h.league_id, u.display_name AS used_by_name,
                                    l.name AS league_name, l.season
                             FROM host_invites h LEFT JOIN users u ON u.id = h.used_by LEFT JOIN leagues l ON l.id = h.league_id
                             ORDER BY h.id DESC"""):
        status = "league" if r["league_id"] else "redeemed" if r["used_at"] else "expired" if r["expires_at"] <= now else "pending"
        out.append({**dict(r), "status": status})
    return out


def revoke_link(conn: sqlite3.Connection, admin_id: int, link_id: int) -> None:
    site.require_admin(conn, admin_id)
    row = conn.execute("SELECT used_at FROM host_invites WHERE id = ?", (link_id,)).fetchone()
    if row is None:
        raise HostError("host link not found", 404)
    if row["used_at"]:
        raise HostError("that link was already used", 409)
    conn.execute("DELETE FROM host_invites WHERE id = ?", (link_id,))


def preview(conn: sqlite3.Connection, token: str) -> dict:
    row = conn.execute("SELECT expires_at, used_at FROM host_invites WHERE token_hash = ?", (token_hash(token),)).fetchone()
    if row is None or row["used_at"] or row["expires_at"] <= _now():
        raise HostError("host link is invalid or expired", 404)      # one message for every failure
    return {"site_name": site.get(conn, "site_name", site.DEFAULT_NAME) or site.DEFAULT_NAME, "expires_at": row["expires_at"]}


def redeem(conn: sqlite3.Connection, user_id: int, token: str) -> None:
    """Give `user_id` the right to start one league. Caller holds the transaction."""
    row = conn.execute("SELECT id, expires_at, used_at FROM host_invites WHERE token_hash = ?", (token_hash(token),)).fetchone()
    if row is None or row["used_at"] or row["expires_at"] <= _now():
        raise HostError("host link is invalid or expired", 404)
    conn.execute("UPDATE host_invites SET used_by = ?, used_at = ? WHERE id = ?", (user_id, _now(), row["id"]))


def open_grant(conn: sqlite3.Connection, user_id: int) -> int | None:
    """The id of a redeemed host link this user hasn't started a league with yet."""
    row = conn.execute("SELECT id FROM host_invites WHERE used_by = ? AND league_id IS NULL ORDER BY id LIMIT 1", (user_id,)).fetchone()
    return row["id"] if row else None


def can_create_league(conn: sqlite3.Connection, user_id: int) -> bool:
    return site.is_admin(conn, user_id) or open_grant(conn, user_id) is not None
