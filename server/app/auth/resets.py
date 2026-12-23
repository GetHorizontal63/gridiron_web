"""Password resets made by a league's commissioner.

Gridiron sends no email, so a commissioner makes a one-time link for a manager in their league and passes it on (text,
group chat...), the way invites work. Opening the link lets the manager choose a new password; that signs them out
everywhere else. Rules:
  - only for a manager whose team is in the commissioner's league
  - never for a commissioner of any league (one commissioner can't take over another's account), nor for yourself
  - one live link per person: a new link cancels the old one; links expire after RESET_HOURS and work once
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from ..db import transaction
from ..leagues.service import LeagueError, require_commissioner
from ..security import hash_password, new_token, token_hash
from .service import AuthError, _iso, validate_password

RESET_HOURS = 24


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_reset(conn: sqlite3.Connection, league_id: int, commissioner_id: int, team_id: int) -> dict:
    require_commissioner(conn, league_id, commissioner_id)
    team = conn.execute("SELECT id, name, user_id FROM teams WHERE id = ? AND league_id = ?", (team_id, league_id)).fetchone()
    if team is None:
        raise LeagueError("team not found", 404)
    if team["user_id"] is None:
        raise LeagueError("nobody has claimed this team yet; send an invite instead", 409)
    if team["user_id"] == commissioner_id:
        raise LeagueError("that's you; sign out and back in, or ask another commissioner", 409)
    if conn.execute("SELECT 1 FROM league_members WHERE user_id = ? AND role = 'commissioner'", (team["user_id"],)).fetchone():
        raise LeagueError("commissioners can't reset another commissioner's password", 403)
    user = conn.execute("SELECT id, display_name FROM users WHERE id = ?", (team["user_id"],)).fetchone()
    token = new_token()
    expires = _now() + timedelta(hours=RESET_HOURS)
    with transaction(conn):
        conn.execute("UPDATE password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL", (_iso(_now()), user["id"]))
        conn.execute("INSERT INTO password_resets (user_id, league_id, token_hash, created_by, expires_at) VALUES (?, ?, ?, ?, ?)",
                     (user["id"], league_id, token_hash(token), commissioner_id, _iso(expires)))
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'password.reset_link', ?)",
                     (league_id, commissioner_id, json.dumps({"team_id": team_id, "for_user": user["id"]})))
    return {"reset_path": "/reset?token=" + token, "expires_at": _iso(expires), "display_name": user["display_name"], "team": team["name"]}


def _live(conn: sqlite3.Connection, token: str) -> sqlite3.Row:
    row = conn.execute(
        """SELECT r.id, r.user_id, u.display_name, u.email FROM password_resets r JOIN users u ON u.id = r.user_id
           WHERE r.token_hash = ? AND r.used_at IS NULL AND r.expires_at > ?""", (token_hash(token), _iso(_now()))).fetchone()
    if row is None:
        raise AuthError("this reset link is invalid, expired or already used; ask your commissioner for a new one", 404)
    return row


def preview(conn: sqlite3.Connection, token: str) -> dict:
    row = _live(conn, token)
    name, _, domain = row["email"].partition("@")
    return {"display_name": row["display_name"], "email": name[:1] + "•••@" + domain}


def use_reset(conn: sqlite3.Connection, token: str, password: str) -> int:
    """Set the new password, sign the person out everywhere, and burn the link. Returns the user id."""
    validate_password(password)
    with transaction(conn):
        row = _live(conn, token)
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), row["user_id"]))
        conn.execute("UPDATE password_resets SET used_at = ? WHERE id = ?", (_iso(_now()), row["id"]))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (row["user_id"],))
    return row["user_id"]
