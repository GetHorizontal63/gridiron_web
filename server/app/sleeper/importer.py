"""Import a Sleeper league's history into the league history database (league.db) the website reads.

Sleeper's public API needs no login. Starting from the league id of the most recent season it follows each season's
`previous_league_id` back, and for every season reads:
  league        name, teams, divisions, scoring, lineup slots, playoff settings     (league/<id>)
  managers      user ids and display names, team names                             (league/<id>/users, /rosters)
  weeks         every matchup with each player's points, starters and bench         (league/<id>/matchups/<week>)
  playoffs      the winners and losers brackets (final places)                     (league/<id>/winners_bracket, /losers_bracket)
  draft         every pick                                                          (league/<id>/drafts, draft/<id>/picks)
and the NFL schedule and scores from the public NFL data. It writes the same tables the ESPN import does, so the
history pages read it the same way. Players are stored under their ESPN ids (Sleeper's player list carries them),
so league history lines up with Gridiron's own player ids; a player Sleeper has no ESPN id for gets SYNTHETIC + its
Sleeper id.

Besides league.db it writes team_names.json ({owner: {season: team name}}) next to it.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import zlib
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import httpx

from ..espn.importer import PRO_TEAMS, ROSTER_RULE_COLUMNS, ImportError_, Progress, nfl_schedule, ranks
from ..export.history import SCHEMA

API = "https://api.sleeper.app/v1"
PAUSE = 0.05                     # Sleeper allows ~1000 requests a minute; stay far below
SYNTHETIC = 900_000_000          # player id = SYNTHETIC + Sleeper id when Sleeper has no ESPN id for the player
MAX_SEASONS = 30

SLOT_OF = {"QB": "QB", "RB": "RB", "WR": "WR", "TE": "TE", "K": "K", "DEF": "D/ST", "FLEX": "FLEX", "WRRB_FLEX": "FLEX",
           "REC_FLEX": "FLEX", "WRT_FLEX": "FLEX", "SUPER_FLEX": "FLEX", "IDP_FLEX": "FLEX", "BN": "BE", "IR": "IR"}
POSITION_OF = {"QB": "QB", "RB": "RB", "WR": "WR", "TE": "TE", "K": "K", "DEF": "D/ST"}
ESPN_TEAM_ID = {abbr: tid for tid, abbr in PRO_TEAMS.items()}
SLEEPER_ABBR = {"WAS": "WSH", "JAC": "JAX", "LA": "LAR", "OAK": "LV", "SD": "LAC", "STL": "LAR"}


class Sleeper:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def get(self, path: str):
        await asyncio.sleep(PAUSE)
        try:
            r = await self.client.get(f"{API}/{path}", timeout=60, follow_redirects=True)
        except httpx.HTTPError as e:
            raise ImportError_(f"couldn't reach Sleeper ({e.__class__.__name__})")
        if r.status_code == 404:
            raise ImportError_("Sleeper has no such league")
        if r.status_code != 200:
            raise ImportError_(f"Sleeper answered {r.status_code}")
        try:
            return r.json()
        except ValueError:
            raise ImportError_("Sleeper sent something that isn't league data")

    async def maybe(self, path: str) -> list:
        """A list Sleeper may not have for every league (brackets, drafts): [] when it doesn't."""
        try:
            got = await self.get(path)
        except ImportError_:
            return []
        return got if isinstance(got, list) else []


# -- pure transforms (tested without the network) --------------------------------------------------------------------------


def team_abbr(abbr: str | None) -> str | None:
    return SLEEPER_ABBR.get(abbr, abbr) if abbr else None


def player_id(sleeper_id: str, info: dict | None) -> int:
    """The id a Sleeper player is stored under: ESPN's (Gridiron uses ESPN ids), the ESPN D/ST id for a defense
    (Sleeper names those by team), else SYNTHETIC + the Sleeper id."""
    info = info or {}
    if info.get("espn_id"):
        try:
            return int(info["espn_id"])
        except (TypeError, ValueError):
            pass
    team = team_abbr(sleeper_id) if not sleeper_id.isdigit() else None
    if team in ESPN_TEAM_ID:
        return -16000 - ESPN_TEAM_ID[team]
    return SYNTHETIC + int(sleeper_id) if sleeper_id.isdigit() else SYNTHETIC + zlib.crc32(sleeper_id.encode()) % 10_000_000


def player_row(sleeper_id: str, info: dict | None) -> tuple[int, str, str | None, str | None]:
    info = info or {}
    pid = player_id(sleeper_id, info)
    if pid < 0 or info.get("position") == "DEF":
        team = team_abbr(info.get("team") or sleeper_id)
        return pid, f"{info.get('last_name') or team} D/ST".strip(), "D/ST", team
    name = info.get("full_name") or f"{info.get('first_name', '')} {info.get('last_name', '')}".strip() or f"Player {sleeper_id}"
    return pid, name, POSITION_OF.get(info.get("position")), team_abbr(info.get("team"))


def owner_names(users_by_season: dict[int, list[dict]]) -> dict[str, str]:
    """{Sleeper user id: name}: the latest display name, made unique with a number when two managers share one."""
    seen: dict[str, str] = {}
    for season in sorted(users_by_season):
        for u in users_by_season[season]:
            if u.get("user_id"):
                seen[u["user_id"]] = (u.get("display_name") or u.get("username") or "Manager").strip()
    out, used = {}, set()
    for uid, name in seen.items():
        base, n = name, 2
        while name in used:
            name, n = f"{base} {n}", n + 1
        used.add(name)
        out[uid] = name
    return out


def slot_counts(roster_positions: list[str]) -> dict[str, int]:
    counts = defaultdict(int)
    for p in roster_positions or []:
        slot = SLOT_OF.get(p)
        if slot:
            counts[slot] += 1
    return dict(counts)


def lineup(entry: dict, roster_positions: list[str]) -> list[tuple[str, str, float | None]]:
    """[(sleeper player id, slot, points)] for one team's week: starters in their lineup slot, the rest on the bench."""
    starters_slots = [SLOT_OF.get(p, p) for p in roster_positions or [] if p not in ("BN", "IR", "TAXI")]
    pts = entry.get("players_points") or {}
    starters = [s for s in entry.get("starters") or []]
    out, placed = [], set()
    for i, sid in enumerate(starters):
        if not sid or sid == "0":
            continue
        out.append((sid, starters_slots[i] if i < len(starters_slots) else "FLEX", pts.get(sid)))
        placed.add(sid)
    for sid in entry.get("players") or []:
        if sid and sid not in placed:
            out.append((sid, "BE", pts.get(sid)))
            placed.add(sid)
    return out


def final_places(winners: list[dict], losers: list[dict], standings: list[int]) -> dict[int, int]:
    """{roster id: final place}: placement games of the winners bracket first (p=1 is the final), then the losers
    bracket's (its places follow the winners bracket's teams), then everyone else by regular-season standing."""
    places: dict[int, int] = {}
    for g in sorted((g for g in winners or [] if g.get("p")), key=lambda g: g["p"]):
        if g.get("w") and g.get("l"):
            places.setdefault(g["w"], g["p"])
            places.setdefault(g["l"], g["p"] + 1)
    in_winners = {t for g in winners or [] for t in (g.get("t1"), g.get("t2")) if isinstance(t, int)}
    offset = max(len(in_winners), max(places.values(), default=0))
    for g in sorted((g for g in losers or [] if g.get("p")), key=lambda g: g["p"]):
        if g.get("w") and g.get("l"):
            # Sleeper's losers bracket is a "toilet bowl" when its winner advances: its loser is then last.
            places.setdefault(g["w"], offset + g["p"])
            places.setdefault(g["l"], offset + g["p"] + 1)
    taken = set(places.values())
    nxt = 1
    for rid in standings:
        if rid in places:
            continue
        while nxt in taken:
            nxt += 1
        places[rid] = nxt
        taken.add(nxt)
    return places


def standings_order(rosters: list[dict]) -> list[int]:
    """Roster ids by wins, then points for."""
    def key(r):
        s = r.get("settings") or {}
        return (-(s.get("wins") or 0), -((s.get("fpts") or 0) + (s.get("fpts_decimal") or 0) / 100))
    return [r["roster_id"] for r in sorted(rosters or [], key=key)]


def bracket_pairs(bracket: list[dict]) -> dict[frozenset, dict]:
    return {frozenset((g["t1"], g["t2"])): g for g in bracket or [] if isinstance(g.get("t1"), int) and isinstance(g.get("t2"), int)}


# -- the import --------------------------------------------------------------------------------------------------------------


async def chain(api: Sleeper, league_id: str) -> list[dict]:
    """The league's seasons, newest first, following previous_league_id."""
    out, seen, lid = [], set(), str(league_id)
    while lid and lid not in ("0", "None") and lid not in seen and len(out) < MAX_SEASONS:
        seen.add(lid)
        lg = await api.get(f"league/{lid}")
        if not isinstance(lg, dict) or not lg.get("league_id"):
            if out:
                break
            raise ImportError_("Sleeper has no such league")
        out.append(lg)
        lid = str(lg.get("previous_league_id") or "")
    return out


async def run_import(out_db: Path, league_id: str, seasons: list[int] | None, *, gamedata, progress: Progress,
                     client: httpx.AsyncClient | None = None) -> dict:
    """Build league.db (atomically) from Sleeper. `seasons` limits which of the league's seasons are imported (None: all).
    Returns {"seasons": [...], "owners": [...], "latest": season, "league_name": ...}."""
    progress.state, progress.error, progress.result = "running", None, None
    progress.started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    own_client = client is None
    client = client or httpx.AsyncClient(headers={"User-Agent": "Gridiron league import"})
    api = Sleeper(client)
    out_db = Path(out_db)
    out_db.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_db.with_name(out_db.stem + ".importing.db")
    if tmp.exists():
        tmp.unlink()
    db = sqlite3.connect(tmp)
    try:
        progress.say("Finding the league's seasons")
        leagues = await chain(api, league_id)
        leagues = [lg for lg in leagues if seasons is None or int(lg.get("season") or 0) in seasons]
        if not leagues:
            raise ImportError_("Sleeper has none of those seasons for that league")
        progress.done, progress.total = 0, len(leagues) * 22 + 1
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
        users, rosters = {}, {}
        for lg in leagues:
            season = int(lg["season"])
            progress.say(f"{season}: managers and teams")
            users[season] = await api.get(f"league/{lg['league_id']}/users") or []
            rosters[season] = await api.get(f"league/{lg['league_id']}/rosters") or []
        names = owner_names(users)
        owner_ids: dict[str, int] = {}
        for uid, name in names.items():
            owner_ids[uid] = len(owner_ids) + 1
            db.execute("INSERT INTO owners (owner_id, display_name) VALUES (?, ?)", (owner_ids[uid], name))
        progress.say("NFL player list")
        players = await api.get("players/nfl") or {}
        progress.done += 1
        team_names: dict[str, dict[str, str]] = defaultdict(dict)
        imported = []
        for lg in sorted(leagues, key=lambda x: int(x["season"])):
            if await _import_season(db, api, lg, users[int(lg["season"])], rosters[int(lg["season"])], owner_ids, names, players,
                                    team_names, gamedata, progress):
                imported.append(int(lg["season"]))
        if not imported:
            raise ImportError_("Sleeper returned no seasons with teams for that league")
        db.commit()
        db.execute("VACUUM")
    except Exception:
        db.close()
        if tmp.exists():
            tmp.unlink()
        if own_client:
            await client.aclose()
        raise
    db.close()
    if own_client:
        await client.aclose()
    os.replace(tmp, out_db)
    (out_db.parent / "team_names.json").write_text(json.dumps(team_names, indent=1, ensure_ascii=False), encoding="utf-8")
    latest = max(imported)
    newest = next(lg for lg in leagues if int(lg["season"]) == latest)
    result = {"seasons": imported, "latest": latest, "league_name": newest.get("name"),
              "owners": sorted({names[r["owner_id"]] for r in rosters[latest] if r.get("owner_id") in names})}
    progress.state, progress.result, progress.done = "done", result, progress.total
    progress.say(f"Done: {len(imported)} season{'s' if len(imported) != 1 else ''} imported")
    return result


async def _import_season(db, api: Sleeper, lg: dict, users: list[dict], rosters: list[dict], owner_ids, names, players,
                         team_names, gamedata, progress: Progress) -> bool:
    season = int(lg["season"])
    lid = lg["league_id"]
    settings = lg.get("settings") or {}
    rosters = [r for r in rosters if r.get("roster_id") is not None]
    if not rosters:
        progress.say(f"{season}: no teams, skipped")
        progress.done += 22
        return False
    meta_of = {u.get("user_id"): (u.get("metadata") or {}) for u in users}
    owner_of: dict[int, int] = {}
    for r in rosters:
        uid = r.get("owner_id") or (r.get("co_owners") or [None])[0]
        if uid not in owner_ids:                                   # an empty team: name it after the slot
            key = f"roster-{season}-{r['roster_id']}"
            owner_ids[key] = max(owner_ids.values(), default=0) + 1
            names[key] = f"Team {r['roster_id']}"
            db.execute("INSERT OR IGNORE INTO owners (owner_id, display_name) VALUES (?, ?)", (owner_ids[key], names[key]))
            uid = key
        owner_of[r["roster_id"]] = owner_ids[uid]
        r["_uid"] = uid
    tname = {r["roster_id"]: ((meta_of.get(r["_uid"]) or {}).get("team_name") or names[r["_uid"]]) for r in rosters}
    for r in rosters:
        team_names[names[r["_uid"]]][str(season)] = tname[r["roster_id"]]

    scoring = lg.get("scoring_settings") or {}
    rec = scoring.get("rec") or 0
    scoring_type = "PPR" if rec == 1 else "Half PPR" if rec == 0.5 else "Standard" if not rec else "Custom"
    db.execute("INSERT OR REPLACE INTO seasons (season, num_teams, scoring_type) VALUES (?, ?, ?)", (season, len(rosters), scoring_type))

    # divisions
    divs = {}
    meta = lg.get("metadata") or {}
    for n in range(1, int(settings.get("divisions") or 0) + 1):
        cur = db.execute("INSERT INTO divisions (season, division_name) VALUES (?, ?)", (season, meta.get(f"division_{n}") or f"Division {n}"))
        divs[n] = cur.lastrowid
    div_of = {r["roster_id"]: (r.get("settings") or {}).get("division") for r in rosters}
    for rid, dv in div_of.items():
        if dv in divs:
            db.execute("INSERT OR IGNORE INTO division_members (division_id, owner_id) VALUES (?, ?)", (divs[dv], owner_of[rid]))

    # rules
    positions = lg.get("roster_positions") or []
    counts = slot_counts(positions)
    cols = {c: counts.get(s, 0) for s, c in ROSTER_RULE_COLUMNS.items()}
    db.execute(f"INSERT OR REPLACE INTO roster_rules (season, {', '.join(cols)}, total_slots) VALUES (?, {', '.join('?' * len(cols))}, ?)",
               (season, *cols.values(), sum(counts.values())))
    db.executemany("INSERT OR REPLACE INTO rules (season, stat_category, points) VALUES (?, ?, ?)",
                   [(season, f"sleeper:{k}", float(v)) for k, v in scoring.items() if isinstance(v, (int, float))])
    playoff_start = int(settings.get("playoff_week_start") or 15)
    regular = max(1, playoff_start - 1)
    db.execute("INSERT OR REPLACE INTO playoff_rules (season, playoff_team_count, qualification_method, regular_season_end_week, notes) "
               "VALUES (?, ?, 'sleeper', ?, 'imported from Sleeper')", (season, int(settings.get("playoff_teams") or 0), regular))

    # NFL schedule and scores (public)
    progress.say(f"{season}: NFL schedule")
    await nfl_schedule(db, season, gamedata)
    progress.done += 1

    # brackets (playoff weeks) and placements
    started = lg.get("status") not in ("pre_draft", "drafting")
    winners = (await api.maybe(f"league/{lid}/winners_bracket")) if started else []
    losers = (await api.maybe(f"league/{lid}/losers_bracket")) if started else []
    in_winners, in_losers = bracket_pairs(winners), bracket_pairs(losers)
    final_round = max((g.get("r") or 0 for g in winners), default=0)

    # weeks: lineups with every player's points, and the matchups
    last_week = 18 if lg.get("status") == "complete" else int(settings.get("last_scored_leg") or settings.get("leg") or 0)
    league_week = db.execute("SELECT COALESCE(MAX(league_week), 0) FROM matchups").fetchone()[0] or 0
    weeks = 0
    for week in range(1, min(last_week, 18) + 1):
        progress.say(f"{season}: week {week}")
        entries = [e for e in (await api.get(f"league/{lid}/matchups/{week}") or []) if e.get("roster_id") in owner_of]
        progress.done += 1
        if not entries or not any(e.get("points") for e in entries):
            continue
        weeks += 1
        bench = {}
        for e in entries:
            rid = e["roster_id"]
            cur = db.execute("INSERT INTO fantasy_rosters (season, week, team_id, owner_id, team_name, scoring_type, extracted_at) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?)", (season, week, rid, owner_of[rid], tname[rid], scoring_type,
                                                             datetime.now(timezone.utc).isoformat(timespec="seconds")))
            be = 0.0
            for sid, slot, pts in lineup(e, positions):
                pid, name, pos, team = player_row(sid, players.get(sid))
                db.execute("INSERT OR IGNORE INTO players (player_id, name, position, pro_team) VALUES (?, ?, ?, ?)", (pid, name, pos, team))
                if slot == "BE" and pts:
                    be += pts
                db.execute("INSERT OR REPLACE INTO fantasy_roster_players (roster_id, player_id, slot_position, actual_points, projected_points, "
                           "injury_status, pro_team) VALUES (?, ?, ?, ?, NULL, ?, ?)",
                           (cur.lastrowid, pid, slot, None if pts is None else round(pts, 2), (players.get(sid) or {}).get("injury_status"), team))
            bench[rid] = round(be, 2)
        # pairs: regular season by matchup_id; playoff weeks only the bracket games
        by_mid = defaultdict(list)
        for e in entries:
            if e.get("matchup_id"):
                by_mid[e["matchup_id"]].append(e)
        pairs = [(g[0], g[1]) for g in by_mid.values() if len(g) == 2]
        if not pairs:
            continue
        scores = {e["roster_id"]: e.get("points") for e in entries}
        league_week += 1
        rank = ranks({rid: scores.get(rid) for pair in pairs for rid in (pair[0]["roster_id"], pair[1]["roster_id"])})
        div_rank = {}
        for dv in set(div_of.values()):
            div_rank.update(ranks({t: s for t, s in scores.items() if div_of.get(t) == dv}))
        for k, (h, a) in enumerate(pairs):
            hr, ar = h["roster_id"], a["roster_id"]
            if week <= regular:
                period = "Regular"
            elif frozenset((hr, ar)) in in_winners:
                g = in_winners[frozenset((hr, ar))]
                period = "Championship" if g.get("r") == final_round and g.get("p") == 1 else "Post-WB"
            else:
                period = "Post-LB"
            gid = season * 100000 + 80000 + week * 100 + k
            db.execute("INSERT OR REPLACE INTO matchups (game_id, season, week, league_week, season_period) VALUES (?, ?, ?, ?, ?)",
                       (gid, season, week, league_week, period))
            for us, them in ((hr, ar), (ar, hr)):
                s_us, s_them = scores.get(us), scores.get(them)
                b_us, b_them = bench.get(us), bench.get(them)
                db.execute("""INSERT OR REPLACE INTO matchup_team_stats (game_id, owner_id, opponent_owner_id, team_score, opponent_score,
                                  score_diff, bench_score, opponent_bench_score, bench_score_diff, score_rank_on_week,
                                  opponent_score_rank_on_week, division_score_rank_on_week, opponent_division_score_rank_on_week)
                              VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                           (gid, owner_of[us], owner_of[them], s_us, s_them,
                            None if s_us is None or s_them is None else round(s_us - s_them, 2), b_us, b_them,
                            None if b_us is None or b_them is None else round(b_us - b_them, 2),
                            rank.get(us), rank.get(them), div_rank.get(us), div_rank.get(them)))
    progress.done += max(0, 18 - min(last_week, 18))

    # final standings (finished seasons)
    if lg.get("status") == "complete":
        for rid, place in final_places(winners, losers, standings_order(rosters)).items():
            if rid in owner_of:
                db.execute("INSERT OR REPLACE INTO final_placements (season, place, owner_id, note) VALUES (?, ?, ?, NULL)",
                           (season, place, owner_of[rid]))

    # the draft
    drafts = await api.maybe(f"league/{lid}/drafts")
    for dr in drafts[:1]:
        for pk in await api.maybe(f"draft/{dr['draft_id']}/picks"):
            rid, sid = pk.get("roster_id"), pk.get("player_id")
            if rid not in owner_of or not sid:
                continue
            pid, name, pos, team = player_row(str(sid), players.get(str(sid)) or {
                "full_name": f"{(pk.get('metadata') or {}).get('first_name', '')} {(pk.get('metadata') or {}).get('last_name', '')}".strip(),
                "position": (pk.get("metadata") or {}).get("position"), "team": (pk.get("metadata") or {}).get("team")})
            db.execute("INSERT OR IGNORE INTO players (player_id, name, position, pro_team) VALUES (?, ?, ?, ?)", (pid, name, pos, team))
            tx = f"sleeper-draft-{season}-{pk.get('pick_no')}"
            db.execute("INSERT INTO transactions (transaction_id, season, scoring_period, type, status, team_id, owner_id, processed_at) "
                       "VALUES (?, ?, 0, 'DRAFT', 'EXECUTED', ?, ?, NULL)", (tx, season, rid, owner_of[rid]))
            db.execute("INSERT INTO transaction_items (transaction_id, seq, item_type, player_id, to_team_id, to_owner_id, is_keeper, overall_pick) "
                       "VALUES (?, 0, 'DRAFT', ?, ?, ?, ?, ?)", (tx, pid, rid, owner_of[rid], int(bool(pk.get("is_keeper"))), pk.get("pick_no")))
    progress.say(f"{season}: done ({len(rosters)} teams, {weeks} weeks)")
    return True
