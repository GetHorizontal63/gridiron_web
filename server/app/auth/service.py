"""Users and sessions."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta, timezone

from ..security import MIN_PASSWORD_LENGTH, hash_password, new_token, token_hash

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
COOKIE_NAME = "ffl_session"


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def normalize_email(email: str) -> str:
    email = email.strip().lower()
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise AuthError("enter a valid email address", 422)
    return email


def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"password must be at least {MIN_PASSWORD_LENGTH} characters", 422)
    if len(password) > 200:  # bound scrypt input
        raise AuthError("password is too long", 422)


def create_user(conn: sqlite3.Connection, email: str, display_name: str, password: str) -> int:
    """Caller must hold a transaction when combining this with other writes."""
    email = normalize_email(email)
    validate_password(password)
    display_name = display_name.strip()
    if not 1 <= len(display_name) <= 40:
        raise AuthError("display name must be 1-40 characters", 422)
    try:
        cur = conn.execute(
            "INSERT INTO users (email, display_name, password_hash) VALUES (?, ?, ?)",
            (email, display_name, hash_password(password)),
        )
    except sqlite3.IntegrityError:
        raise AuthError("an account with this email already exists; log in and accept the invite instead", 409)
    return cur.lastrowid


def create_session(conn: sqlite3.Connection, user_id: int, days: int) -> str:
    token = new_token()
    conn.execute(
        "INSERT INTO sessions (user_id, token_hash, expires_at) VALUES (?, ?, ?)",
        (user_id, token_hash(token), _iso(datetime.now(timezone.utc) + timedelta(days=days))),
    )
    return token


def user_for_token(conn: sqlite3.Connection, token: str | None) -> sqlite3.Row | None:
    if not token:
        return None
    row = conn.execute(
        """SELECT u.id, u.email, u.display_name FROM sessions s JOIN users u ON u.id = s.user_id
           WHERE s.token_hash = ? AND s.expires_at > ?""",
        (token_hash(token), _iso(datetime.now(timezone.utc))),
    ).fetchone()
    return row


def delete_session(conn: sqlite3.Connection, token: str | None) -> None:
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))


def purge_expired_sessions(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (_iso(datetime.now(timezone.utc)),))
