"""The player files the website's player modal reads (js/players.js: `players/<id>.json` and `games.json`), built from
the stat history with this league's scoring, so the modal on a Gridiron league is the same one as on the website's
roster pages: bio, every game with its team, opponent and score, season by season, fantasy points per game.

A player's bio comes from ESPN's athlete page the first time someone opens him, then from player_bio.
"""

from __future__ import annotations

import json
import sqlite3

from ..scoring import engine
from ..scoring import service as scoring_rules

_DST_BASE, _HC_BASE = 16000, 14000
BIO_URL = "https://site.web.api.espn.com/apis/common/v3/sports/football/nfl/athletes/{id}"

# the server's stat keys -> the keys js/players.js shows (the website's player files)
PLAYER_KEYS = {"pass_cmp": "pass_cmp", "pass_att": "pass_att", "pass_yd": "pass_yds", "pass_td": "pass_td", "pass_int": "pass_int",
               "pass_sack": "pass_sck", "pass_sack_yd": "pass_sck_yds", "rush_att": "rush_att", "rush_yd": "rush_yds",
               "rush_td": "rush_td", "rec_tgt": "rec_tgt", "rec": "rec", "rec_yd": "rec_yds", "rec_td": "rec_td",
               "fgm": "fg_made", "fga": "fg_att", "fg_long": "fg_lng", "xpm": "xp_made", "xpa": "xp_att", "punts": "punt",
               "punt_yd": "punt_yds", "punt_in20": "punt_in20", "punt_in10": "punt_in10", "punt_tb": "punt_tb",
               "tkl": "def_tkl", "tkl_solo": "def_solo", "sack": "def_sck", "tkl_loss": "def_tfl", "pass_def": "def_pd",
               "int": "def_int", "def_td": "def_td", "fum_lost": "fum_lost", "kr_yd": "kr_yds", "pr_yd": "pr_yds"}


def _num(v: float):
    return int(v) if float(v).is_integer() else round(v, 1)


def _row(stats: dict, team: str | None, game_id: str, position: str | None, rules: dict) -> dict:
    if position == "D/ST":
        r = {"pts_allowed": stats.get("points_allowed", 0), "yds_allowed": stats.get("yards_allowed", 0), "def_sck": stats.get("sack", 0),
             "def_int": stats.get("int", 0), "fum_rec": stats.get("fum_rec", 0),
             "dst_td": stats.get("def_td", 0) + stats.get("kr_td", 0) + stats.get("pr_td", 0)}
        pts = engine.dst_points(stats, rules)[0]
    elif position == "HC":
        r = {"pts_allowed": stats.get("points_allowed", 0)}
        pts = engine.coach_points(stats, rules)[0]
    else:
        r = {out: stats[k] for k, out in PLAYER_KEYS.items() if stats.get(k)}
        pts = engine.player_points(stats, rules)[0]
    return {"g": game_id, "tm": team, **{k: _num(v) for k, v in r.items()}, "fpts": round(pts, 2)}


def player_file(conn: sqlite3.Connection, league_id: int, player_id: int) -> dict | None:
    """{id, name, pos, bio, games: [{g, tm, <stat columns>, fpts}]} in the website's player-file shape."""
    p = conn.execute("SELECT id, name, position, nfl_team FROM players WHERE id = ?", (player_id,)).fetchone()
    if p is None:
        return None
    rules = scoring_rules.rules_at(conn, league_id, 1)
    if player_id > 0:
        kind, ref = "p", str(player_id)
    elif player_id <= -_DST_BASE:
        kind, ref = "t", str(-player_id - _DST_BASE)
    else:
        kind, ref = "t", str(-player_id - _HC_BASE)
    rows = conn.execute("""SELECT h.stats, h.team, h.game_id FROM stat_history h JOIN stat_history_games g ON g.game_id = h.game_id
                           WHERE h.kind = ? AND h.ref = ? ORDER BY g.season, g.week""", (kind, ref)).fetchall()
    games = [_row(json.loads(r["stats"]), r["team"], r["game_id"], p["position"], rules) for r in rows]
    bio = conn.execute("SELECT bio FROM player_bio WHERE player_id = ?", (player_id,)).fetchone()
    return {"id": str(player_id), "name": p["name"], "pos": p["position"], "bio": json.loads(bio["bio"]) if bio else {}, "games": games}


def games_file(conn: sqlite3.Connection) -> dict:
    """{games: {game id: {season, type, week, round, kickoff, home, away, home_score, away_score}}}"""
    return {"games": {r["game_id"]: {"season": r["season"], "type": "REG", "week": r["week"], "round": "", "kickoff": r["kickoff"],
                                     "home": r["home"], "away": r["away"], "home_score": r["home_score"], "away_score": r["away_score"]}
                      for r in conn.execute("SELECT * FROM stat_history_games")}}


def parse_bio(doc: dict) -> dict:
    """ESPN's athlete page (its display fields: "6' 5\"", "237 lbs", "21/5/1996", "2018: Rd 1, Pk 7 (BUF)") -> the
    website's bio fields."""
    import re
    a = doc.get("athlete") or doc
    out: dict = {}
    if m := re.match(r"(\d+)'\s*(\d+)", a.get("displayHeight") or ""):
        out["height"] = int(m.group(1)) * 12 + int(m.group(2))
    if m := re.match(r"(\d+)", a.get("displayWeight") or ""):
        out["weight"] = int(m.group(1))
    if m := re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})$", a.get("displayDOB") or ""):
        out["birth_date"] = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    elif a.get("dateOfBirth"):
        out["birth_date"] = str(a["dateOfBirth"])[:10]
    if m := re.match(r"(\d{4}):\s*Rd\s*(\d+),\s*Pk\s*(\d+)", a.get("displayDraft") or ""):
        out.update(draft_year=int(m.group(1)), draft_round=int(m.group(2)), draft_pick=int(m.group(3)))
    if a.get("debutYear"):
        out["rookie_season"] = int(a["debutYear"])
    if (a.get("college") or {}).get("name"):
        out["college"] = a["college"]["name"]
    return out


async def ensure_bio(conn: sqlite3.Connection, http, player_id: int) -> None:
    """Fetch and keep a player's bio once (players only; a D/ST or coach has none). A failed fetch is tried again later."""
    if player_id <= 0 or http is None or conn.execute("SELECT 1 FROM player_bio WHERE player_id = ?", (player_id,)).fetchone():
        return
    try:
        r = await http.get(BIO_URL.format(id=player_id), timeout=8)
        if r.status_code != 200:
            return
        bio = parse_bio(r.json())
    except Exception:
        return
    conn.execute("INSERT OR REPLACE INTO player_bio (player_id, bio) VALUES (?, ?)", (player_id, json.dumps(bio)))
    conn.commit()
