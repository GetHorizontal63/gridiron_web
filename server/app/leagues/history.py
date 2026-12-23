"""A league's own history: past seasons imported from ESPN or Sleeper, plus every season it has played on Gridiron.

Files live in <data>/leagues/<key>/, where key is the league's history_key (its first Gridiron season's id; carried over
on rollover, so every season of the league shares one history):
  league.db         the imported seasons (the schema the history pages read)
  team_names.json   {owner: {season: team name}} from the import
  history.json      what was imported: source, seasons, when
  export.db         league.db with the league's Gridiron seasons written over it (what members download; rebuilt
                    when something changes)
Each Gridiron team is linked to its manager in the imported history (teams.history_owner_id), so a manager's record
runs straight through from the old platform to this one. Links are made by name after an import and can be changed
by the commissioner.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .service import LeagueError


def key_of(conn: sqlite3.Connection, league_id: int) -> int:
    row = conn.execute("SELECT history_key FROM leagues WHERE id = ?", (league_id,)).fetchone()
    if row is None:
        raise LeagueError("league not found", 404)
    return row["history_key"] or league_id


def folder(data_dir: Path, key: int) -> Path:
    return Path(data_dir) / "leagues" / str(int(key))


def seasons_of(conn: sqlite3.Connection, key: int) -> list[int]:
    """The Gridiron leagues (one per season) that share this history."""
    return [r[0] for r in conn.execute("SELECT id FROM leagues WHERE COALESCE(history_key, id) = ? ORDER BY season", (key,))]


def claim_key(conn: sqlite3.Connection, league_id: int) -> int:
    """Fix the league's history key (so a later rollover carries it) and return it."""
    key = key_of(conn, league_id)
    conn.execute("UPDATE leagues SET history_key = ? WHERE id = ? AND history_key IS NULL", (key, league_id))
    return key


def meta(data_dir: Path, key: int) -> dict | None:
    f = folder(data_dir, key) / "history.json"
    if not f.exists() or not (folder(data_dir, key) / "league.db").exists():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except ValueError:
        return None


def write_meta(data_dir: Path, key: int, source: str, ref: str, result: dict) -> dict:
    doc = {"source": source, "ref": str(ref), "seasons": result.get("seasons") or [], "latest": result.get("latest"),
           "league_name": result.get("league_name"), "imported_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (folder(data_dir, key) / "history.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
    return doc


def _history(data_dir: Path, key: int) -> sqlite3.Connection | None:
    f = folder(data_dir, key) / "league.db"
    if not f.exists():
        return None
    db = sqlite3.connect(f)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only = 1")
    return db


def imported_owners(data_dir: Path, key: int) -> list[dict]:
    """[{owner_id, name, seasons, first, last, team}] from the imported history, most recent managers first."""
    db = _history(data_dir, key)
    if db is None:
        return []
    try:
        rows = db.execute("""SELECT o.owner_id, o.display_name AS name, COUNT(DISTINCT r.season) AS seasons,
                                    MIN(r.season) AS first, MAX(r.season) AS last
                             FROM owners o LEFT JOIN fantasy_rosters r ON r.owner_id = o.owner_id
                             GROUP BY o.owner_id ORDER BY last DESC, name""").fetchall()
        return [dict(r) for r in rows]
    finally:
        db.close()


def owner_names(data_dir: Path, key: int) -> dict[int, str]:
    return {o["owner_id"]: o["name"] for o in imported_owners(data_dir, key)}


def _norm(s: str | None) -> str:
    return " ".join((s or "").lower().replace(".", " ").split())


def auto_link(conn: sqlite3.Connection, data_dir: Path, key: int) -> int:
    """Link every unlinked team (in all the league's seasons) to the imported manager of the same name (or the same first
    name, when only one manager has it). Returns how many teams were linked."""
    owners = imported_owners(data_dir, key)
    if not owners:
        return 0
    full = {_norm(o["name"]): o["owner_id"] for o in owners}
    first: dict[str, list[int]] = {}
    for o in owners:
        first.setdefault(_norm(o["name"]).split(" ")[0] if o["name"] else "", []).append(o["owner_id"])
    ids = seasons_of(conn, key)
    n = 0
    for t in conn.execute(f"SELECT id, owner_name FROM teams WHERE history_owner_id IS NULL AND league_id IN ({','.join('?' * len(ids))})", ids).fetchall():
        name = _norm(t["owner_name"])
        oid = full.get(name)
        if oid is None:
            cands = first.get(name.split(" ")[0] if name else "", [])
            oid = cands[0] if len(cands) == 1 else None
        if oid is not None:
            conn.execute("UPDATE teams SET history_owner_id = ? WHERE id = ?", (oid, t["id"]))
            n += 1
    return n


def links(conn: sqlite3.Connection, data_dir: Path, league_id: int) -> dict:
    key = key_of(conn, league_id)
    teams = [dict(r) for r in conn.execute("SELECT id AS team_id, owner_name, name, history_owner_id AS owner_id FROM teams "
                                           "WHERE league_id = ? ORDER BY id", (league_id,))]
    return {"teams": teams, "owners": imported_owners(data_dir, key)}


def set_links(conn: sqlite3.Connection, data_dir: Path, league_id: int, pairs: dict[int, int | None]) -> dict:
    """Commissioner: link this season's teams to imported managers ({team_id: owner_id or None}). The link follows
    the same manager's team in the league's other seasons."""
    key = key_of(conn, league_id)
    valid = {o["owner_id"] for o in imported_owners(data_dir, key)}
    teams = {r["id"]: r for r in conn.execute("SELECT id, user_id, owner_name FROM teams WHERE league_id = ?", (league_id,))}
    used = [o for o in pairs.values() if o is not None]
    if len(used) != len(set(used)):
        raise LeagueError("each imported manager can be linked to one team", 422)
    for tid, oid in pairs.items():
        if tid not in teams:
            raise LeagueError(f"team {tid} isn't in this league", 422)
        if oid is not None and oid not in valid:
            raise LeagueError(f"there's no manager {oid} in the imported history", 422)
    ids = seasons_of(conn, key)
    marks = ",".join("?" * len(ids))
    for tid, oid in pairs.items():
        t = teams[tid]
        conn.execute("UPDATE teams SET history_owner_id = ? WHERE id = ?", (oid, tid))
        # the same manager in the league's other seasons (by account, else by name)
        if t["user_id"]:
            conn.execute(f"UPDATE teams SET history_owner_id = ? WHERE user_id = ? AND league_id IN ({marks}) AND id != ?",
                         (oid, t["user_id"], *ids, tid))
        else:
            conn.execute(f"UPDATE teams SET history_owner_id = ? WHERE user_id IS NULL AND owner_name = ? AND league_id IN ({marks}) AND id != ?",
                         (oid, t["owner_name"], *ids, tid))
    return links(conn, data_dir, league_id)
