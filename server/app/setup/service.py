"""First-run setup and setting a league up from an ESPN import.

  1. create_admin       the first account (only while the install has none); it becomes the site admin
  2a. new_league        a brand-new league; the admin gets team 1 and is its commissioner
  2b. ESPN import       (espn/importer.py) fills league.db with the league's history, then
      league_from_import sets up a season here from it: with that season's rosters and real schedule when ESPN has
                         them, or ready for a draft when it doesn't; the admin gets their own team and is commissioner
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from ..auth import service as auth
from ..db import transaction
from ..hosting import service as hosting
from ..leagues import service as leagues
from ..leagues.create import CreateError, create_league
from ..leagues.seed import SeedError, seed_league
from ..matchups import schedule_file
from ..scoring import catalog
from ..site import service as site

SLOT_ORDER = ["QB", "RB", "WR", "TE", "FLEX", "D/ST", "K", "P", "HC", "BE", "IR"]


class SetupError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def create_admin(conn: sqlite3.Connection, email: str, display_name: str, password: str, site_name: str | None) -> int:
    with transaction(conn):
        if not site.needs_setup(conn):
            raise SetupError("this site is already set up; sign in instead", 409)
        try:
            user_id = auth.create_user(conn, email, display_name, password)
        except auth.AuthError as e:
            raise SetupError(str(e), e.status)
        conn.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (user_id,))
        if site_name:
            try:
                site.set_name(conn, site_name)
            except site.SiteError as e:
                raise SetupError(str(e), e.status)
    return user_id


def _claim(conn: sqlite3.Connection, user_id: int, invites: list[dict], pick) -> dict:
    """Give the admin the chosen team (and the commissioner role) from the new league's invites."""
    inv = next((i for i in invites if pick(i)), None)
    if inv is None:
        raise SetupError("that team isn't in the league")
    chosen = auth.token_hash(inv["token"])
    league_id = conn.execute("SELECT league_id FROM invites WHERE token_hash = ?", (chosen,)).fetchone()["league_id"]
    # the admin's team is the commissioner's; every other invite is a manager's
    conn.execute("UPDATE invites SET role = CASE WHEN token_hash = ? THEN 'commissioner' ELSE 'manager' END WHERE league_id = ?",
                 (chosen, league_id))
    return leagues.claim_invite(conn, user_id, inv["token"])


def new_league(conn: sqlite3.Connection, user_id: int, *, name: str, season: int, teams: int, divisions: int,
               regular_weeks: int, playoff_per_division: int, invite_days: int, timezone: str, public: bool | None = None) -> dict:
    """The site admin, or someone who redeemed a host link (one league per link). The install's first league is the site's
    own (its seasons go into the public league.db) unless the admin says otherwise; every league after that stays private
    to its members unless the admin marks it public. Host-link leagues are always private."""
    admin = site.is_admin(conn, user_id)
    grant = None if admin else hosting.open_grant(conn, user_id)
    if not admin and grant is None:
        raise SetupError("only the site admin, or someone with a host link, can start a league here", 403)
    try:
        r = create_league(conn, name=name, season=season, teams=teams, divisions=divisions, regular_season_weeks=regular_weeks,
                          playoff_auto_per_division=playoff_per_division, invite_days=invite_days, timezone=timezone)
    except CreateError as e:
        raise SetupError(str(e))
    with transaction(conn):
        _claim(conn, user_id, r["invites"], lambda i: i["role"] == "commissioner")
        if grant is not None:
            conn.execute("UPDATE host_invites SET league_id = ? WHERE id = ?", (r["league_id"], grant))
        elif public if public is not None else not conn.execute("SELECT 1 FROM leagues WHERE public_history = 1 LIMIT 1").fetchone():
            conn.execute("UPDATE leagues SET public_history = 1 WHERE id = ?", (r["league_id"],))
    return {"league_id": r["league_id"], "invites": [i for i in r["invites"] if i["role"] != "commissioner"]}


# -- from an ESPN import -------------------------------------------------------------------------------------------------------


def espn_settings(data_dir: Path, season: int) -> dict | None:
    f = data_dir / "espn" / f"settings_{season}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def scoring_from_espn(items: dict) -> dict[str, float]:
    """This league's rules from ESPN's scoring items ({stat id: points}); a rule ESPN doesn't score is worth 0."""
    items = {int(k): float(v) for k, v in items.items()}
    return {r.key: items.get(r.espn_stat, 0.0) if r.espn_stat is not None else 0.0 for r in catalog.RULES}


def league_from_import(conn: sqlite3.Connection, user_id: int, history: Path, *, season: int, owner: str, name: str,
                       invite_days: int, timezone: str) -> dict:
    """Set up `season` here from the imported history. `owner` is the admin's own manager name in that history."""
    site.require_admin(conn, user_id)
    data_dir = history.parent
    cfg = espn_settings(data_dir, season)
    if cfg is None or not history.exists():
        raise SetupError("import that season from ESPN first")
    hist = sqlite3.connect(history)
    try:
        has_rosters = hist.execute("SELECT 1 FROM fantasy_rosters WHERE season = ? LIMIT 1", (season,)).fetchone() is not None
        owners = {r[0] for r in hist.execute("""SELECT DISTINCT o.display_name FROM fantasy_rosters f JOIN owners o USING (owner_id)
                                                 WHERE f.season = ?""", (season,))}
    finally:
        hist.close()
    divisions = max(1, len(cfg.get("divisions") or []))
    playoff_auto = max(1, (cfg.get("playoff_team_count") or 4) // divisions)
    scoring = scoring_from_espn(cfg.get("scoring_items") or {})
    if has_rosters:
        if owner not in owners:
            raise SetupError(f"choose your own team: {owner!r} has no team in {season}")
        try:
            r = seed_league(conn, history, season, name, owner, invite_days, cfg.get("regular_season_weeks"),
                            playoff_auto_per_division=playoff_auto, playoff_playin_per_division=0, scoring_override=scoring)
        except SeedError as e:
            raise SetupError(str(e))
        with transaction(conn):
            claimed = _claim(conn, user_id, r["invites"], lambda i: i["owner"] == owner)
        sched = data_dir / "espn" / f"schedule_{season}.json"
        if sched.exists():
            try:
                schedule_file.apply(conn, r["league_id"], json.loads(sched.read_text(encoding="utf-8")), None)
            except leagues.LeagueError:
                pass                                             # keep the generated weeks if the file doesn't fit
        others = [i for i in r["invites"] if i["owner"] != owner]
        return {"league_id": r["league_id"], "team_id": claimed["team_id"], "mode": "in_season", "invites": others}

    # ESPN has no rosters for that season yet: the same teams, managers and rules, ready for a draft here
    hist = sqlite3.connect(history)
    try:
        prev = max(s for (s,) in hist.execute("SELECT DISTINCT season FROM fantasy_rosters") if s < season) \
            if hist.execute("SELECT 1 FROM fantasy_rosters WHERE season < ? LIMIT 1", (season,)).fetchone() else None
    finally:
        hist.close()
    names = json.loads((data_dir / "team_names.json").read_text(encoding="utf-8")) if (data_dir / "team_names.json").exists() else {}
    roster_owners = sorted(o for o, by in names.items() if str(season) in by) or sorted(names)
    if owner not in roster_owners:
        raise SetupError(f"choose your own team from: {', '.join(roster_owners)}")
    team_count = len(roster_owners)
    if team_count % divisions:
        divisions = 1
    slots = [(s, int((cfg.get("lineup_slots") or {}).get(s, 0))) for s in SLOT_ORDER if (cfg.get("lineup_slots") or {}).get(s)]
    try:
        r = create_league(conn, name=name, season=season, teams=team_count, divisions=divisions,
                          regular_season_weeks=cfg.get("regular_season_weeks") or 14, playoff_auto_per_division=playoff_auto,
                          invite_days=invite_days, timezone=timezone, owner_names=roster_owners,
                          team_names=[names.get(o, {}).get(str(season)) or names.get(o, {}).get(str(prev)) or f"{o}'s Team" for o in roster_owners],
                          division_names=cfg.get("divisions"), scoring=scoring, slots=slots or None)
    except CreateError as e:
        raise SetupError(str(e))
    with transaction(conn):
        # link each team to its manager in the history so records and stats carry over
        hist = sqlite3.connect(history)
        try:
            ids = {n: i for i, n in hist.execute("SELECT owner_id, display_name FROM owners")}
        finally:
            hist.close()
        for t in conn.execute("SELECT id, owner_name FROM teams WHERE league_id = ?", (r["league_id"],)).fetchall():
            conn.execute("UPDATE teams SET legacy_owner_id = ? WHERE id = ?", (ids.get(t["owner_name"]), t["id"]))
        conn.execute("UPDATE leagues SET public_history = 1 WHERE id = ?", (r["league_id"],))   # part of the history family
        teams = {t["owner_name"]: t["name"] for t in conn.execute("SELECT owner_name, name FROM teams WHERE league_id = ?", (r["league_id"],))}
        invites = [{**i, "owner": owner_n} for i, owner_n in zip(r["invites"], roster_owners)]
        claimed = _claim(conn, user_id, invites, lambda i: i["owner"] == owner)
    return {"league_id": r["league_id"], "team_id": claimed["team_id"], "mode": "predraft",
            "invites": [{**i, "team": teams.get(i["owner"], i["team"])} for i in invites if i["owner"] != owner]}
