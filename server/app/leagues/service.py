"""League domain logic: membership, invites, team edits. Pure functions over a sqlite3 connection."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta, timezone

from ..db import transaction
from ..security import new_token, token_hash

ABBREV_RE = re.compile(r"^[A-Z0-9]{2,5}$")
LOGO_RE = re.compile(r"^assets/icons/ffl-logos/[a-z0-9_-]+\.png$")
UPLOADED_LOGO_RE = re.compile(r"^team-logos/[0-9]+-[0-9a-f]{12}\.(png|jpg|webp)$")     # a manager's own upload


class LeagueError(Exception):
    """A rule violation; `status` is the HTTP status the API maps it to."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# -- membership ---------------------------------------------------------------


def role_in(conn: sqlite3.Connection, league_id: int, user_id: int) -> str | None:
    row = conn.execute(
        "SELECT role FROM league_members WHERE league_id = ? AND user_id = ?", (league_id, user_id)
    ).fetchone()
    return row["role"] if row else None


def require_member(conn: sqlite3.Connection, league_id: int, user_id: int) -> str:
    """Non-members get a 404 so league ids can't be probed."""
    role = role_in(conn, league_id, user_id)
    if role is None:
        raise LeagueError("league not found", 404)
    return role


def require_commissioner(conn: sqlite3.Connection, league_id: int, user_id: int) -> None:
    if require_member(conn, league_id, user_id) != "commissioner":
        raise LeagueError("commissioner only", 403)


def memberships(conn: sqlite3.Connection, user_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT l.id AS league_id, l.name AS league_name, l.season, m.role, t.id AS team_id, t.name AS team_name
           FROM league_members m JOIN leagues l ON l.id = m.league_id
           LEFT JOIN teams t ON t.league_id = l.id AND t.user_id = m.user_id
           WHERE m.user_id = ? ORDER BY l.season DESC, l.name""",
        (user_id,),
    )
    return [dict(r) for r in rows]


# -- invites ------------------------------------------------------------------


def create_invite(
    conn: sqlite3.Connection, league_id: int, team_id: int, role: str, days: int
) -> tuple[int, str]:
    """Returns (invite_id, raw_token). The raw token is shown once and never stored."""
    team = conn.execute("SELECT user_id FROM teams WHERE id = ? AND league_id = ?", (team_id, league_id)).fetchone()
    if team is None:
        raise LeagueError("team not found in this league", 404)
    if team["user_id"] is not None:
        raise LeagueError("team is already claimed", 409)
    token = new_token()
    cur = conn.execute(
        "INSERT INTO invites (league_id, team_id, role, token_hash, expires_at) VALUES (?, ?, ?, ?, ?)",
        (league_id, team_id, role, token_hash(token), _iso(_now() + timedelta(days=days))),
    )
    return cur.lastrowid, token


def preview_invite(conn: sqlite3.Connection, token: str) -> dict:
    row = conn.execute(
        """SELECT i.role, i.expires_at, i.used_by, l.name AS league_name, l.season, t.name AS team_name, t.owner_name
           FROM invites i JOIN leagues l ON l.id = i.league_id JOIN teams t ON t.id = i.team_id
           WHERE i.token_hash = ?""",
        (token_hash(token),),
    ).fetchone()
    if row is None or row["used_by"] is not None or row["expires_at"] <= _iso(_now()):
        raise LeagueError("invite is invalid or expired", 404)  # one message for every failure
    return {k: row[k] for k in ("league_name", "season", "team_name", "owner_name", "role")}


def claim_invite(conn: sqlite3.Connection, user_id: int, token: str) -> dict:
    """Claim the invite's team for `user_id`. Caller must hold a transaction (see `accept_invite`)."""
    inv = conn.execute(
        "SELECT id, league_id, team_id, role, expires_at, used_by FROM invites WHERE token_hash = ?",
        (token_hash(token),),
    ).fetchone()
    if inv is None or inv["used_by"] is not None or inv["expires_at"] <= _iso(_now()):
        raise LeagueError("invite is invalid or expired", 404)
    if conn.execute(
        "SELECT 1 FROM teams WHERE league_id = ? AND user_id = ?", (inv["league_id"], user_id)
    ).fetchone():
        raise LeagueError("you already manage a team in this league", 409)
    claimed = conn.execute(
        "UPDATE teams SET user_id = ? WHERE id = ? AND user_id IS NULL", (user_id, inv["team_id"])
    )
    if claimed.rowcount != 1:
        raise LeagueError("team is already claimed", 409)
    conn.execute(
        """INSERT INTO league_members (league_id, user_id, role) VALUES (?, ?, ?)
           ON CONFLICT (league_id, user_id) DO UPDATE SET role =
             CASE WHEN excluded.role = 'commissioner' THEN 'commissioner' ELSE role END""",
        (inv["league_id"], user_id, inv["role"]),
    )
    conn.execute("UPDATE invites SET used_by = ?, used_at = ? WHERE id = ?", (user_id, _iso(_now()), inv["id"]))
    if inv["role"] == "commissioner" and conn.execute("SELECT public_history FROM leagues WHERE id = ?", (inv["league_id"],)).fetchone()[0]:
        # the commissioner of the install's own league (set up from its history, e.g. by `cli seed`) runs the site
        conn.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (user_id,))
    return {"league_id": inv["league_id"], "team_id": inv["team_id"], "role": inv["role"]}


def accept_invite(conn: sqlite3.Connection, user_id: int, token: str) -> dict:
    with transaction(conn):
        return claim_invite(conn, user_id, token)


def list_invites(conn: sqlite3.Connection, league_id: int) -> list[dict]:
    now = _iso(_now())
    rows = conn.execute(
        """SELECT i.id, i.team_id, t.name AS team_name, t.owner_name, i.role, i.created_at, i.expires_at, i.used_at
           FROM invites i JOIN teams t ON t.id = i.team_id WHERE i.league_id = ? ORDER BY i.id""",
        (league_id,),
    )
    out = []
    for r in rows:
        d = dict(r)
        d["status"] = "used" if r["used_at"] else "expired" if r["expires_at"] <= now else "pending"
        out.append(d)
    return out


def revoke_invite(conn: sqlite3.Connection, league_id: int, invite_id: int) -> None:
    cur = conn.execute(
        "DELETE FROM invites WHERE id = ? AND league_id = ? AND used_by IS NULL", (invite_id, league_id)
    )
    if cur.rowcount != 1:
        raise LeagueError("no pending invite with that id", 404)


# -- teams --------------------------------------------------------------------


def update_team(
    conn: sqlite3.Connection, league_id: int, team_id: int, user_id: int, changes: dict
) -> dict:
    role = require_member(conn, league_id, user_id)
    team = conn.execute("SELECT * FROM teams WHERE id = ? AND league_id = ?", (team_id, league_id)).fetchone()
    if team is None:
        raise LeagueError("team not found", 404)
    if role != "commissioner" and team["user_id"] != user_id:
        raise LeagueError("you can only edit your own team", 403)

    fields: dict[str, str] = {}
    if (name := changes.get("name")) is not None:
        name = name.strip()
        if not 1 <= len(name) <= 40:
            raise LeagueError("team name must be 1-40 characters", 422)
        fields["name"] = name
    if (abbrev := changes.get("abbrev")) is not None:
        abbrev = abbrev.strip().upper()
        if not ABBREV_RE.match(abbrev):
            raise LeagueError("abbreviation must be 2-5 letters or digits", 422)
        fields["abbrev"] = abbrev
    if (owner := changes.get("owner_name")) is not None:
        owner = " ".join(owner.split())
        if not 1 <= len(owner) <= 40:
            raise LeagueError("manager name must be 1-40 characters", 422)
        fields["owner_name"] = owner
    if changes.get("logo") == "":
        fields["logo"] = None                               # no logo: the team's initials
    elif (logo := changes.get("logo")) is not None:
        if not (LOGO_RE.match(logo) or (UPLOADED_LOGO_RE.match(logo) and logo.startswith(f"team-logos/{team_id}-"))):
            raise LeagueError("logo must be a league logo under assets/icons/ffl-logos/, or the team's own upload", 422)
        fields["logo"] = logo
    if not fields:
        raise LeagueError("nothing to change", 422)
    if "owner_name" in fields and conn.execute("SELECT 1 FROM teams WHERE league_id = ? AND id != ? AND lower(owner_name) = lower(?)",
                                               (league_id, team_id, fields["owner_name"])).fetchone():
        raise LeagueError("another manager in this league already goes by that name", 409)

    sets = ", ".join(f"{k} = ?" for k in fields)  # keys come from the fixed set above
    try:
        conn.execute(f"UPDATE teams SET {sets} WHERE id = ?", (*fields.values(), team_id))
    except sqlite3.IntegrityError:
        raise LeagueError("that abbreviation is taken in this league", 409)
    conn.execute(
        "INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'team.update', ?)",
        (league_id, user_id, f"team {team_id}: {sorted(fields)}"),
    )
    return dict(conn.execute("SELECT * FROM teams WHERE id = ?", (team_id,)).fetchone())


def save_team_logo(conn: sqlite3.Connection, data_dir, league_id: int, team_id: int, user_id: int, filename: str, data_b64: str) -> dict:
    """A manager's own logo (PNG, JPEG or WebP, 2 MB at most): saved under <data>/team-logos/ and set as the team's logo.
    The file name carries a content hash, so every page and app picks up a new upload at once (no stale caches)."""
    import hashlib
    from pathlib import Path
    from ..site.service import SiteError, read_image
    try:
        ext, raw = read_image(filename, data_b64)
    except SiteError as e:
        raise LeagueError(str(e), 422)
    name = f"{team_id}-{hashlib.sha1(raw).hexdigest()[:12]}.{ext}"
    folder = Path(data_dir) / "team-logos"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(raw)
    team = update_team(conn, league_id, team_id, user_id, {"logo": f"team-logos/{name}"})
    in_use = {r[0] for r in conn.execute("SELECT logo FROM teams WHERE logo LIKE 'team-logos/%'")}
    for old in folder.glob(f"{team_id}-*"):                 # this team's earlier uploads no season still shows
        if f"team-logos/{old.name}" not in in_use:
            old.unlink()
    return team
