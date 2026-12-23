"""Import an ESPN fantasy league's history into the league history database (league.db) the website reads.

For every season asked for it reads, from ESPN's fantasy API (the same one the ESPN site uses):
  settings      name, teams, divisions, scoring, lineup slots, schedule and playoff settings   (mSettings, mTeam)
  schedule      every matchup and its score, regular season and playoffs                        (mMatchupScore)
  rosters       each team's lineup, week by week, with every player's points                     (mRoster)
  draft         every pick                                                                        (mDraftDetail)
and the NFL schedule and scores from ESPN's public NFL data. A private league needs the importing person's own
`espn_s2` and `SWID` cookies; they are used for these requests only and never stored.

Besides league.db it writes, next to it:
  team_names.json            {owner: {season: team name}}
  espn/settings_<season>.json the season's scoring, lineup slots and playoff settings (used to set up the league here)
  espn/schedule_<season>.json the season's full schedule (gridiron-schedule/1), so a league set up mid-season keeps
                              ESPN's real matchups
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import httpx

from ..export.history import SCHEMA

API = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl"
PAUSE = 0.15                     # seconds between requests: be polite to ESPN

PRO_TEAMS = {1: "ATL", 2: "BUF", 3: "CHI", 4: "CIN", 5: "CLE", 6: "DAL", 7: "DEN", 8: "DET", 9: "GB", 10: "TEN", 11: "IND",
             12: "KC", 13: "LV", 14: "LAR", 15: "MIA", 16: "MIN", 17: "NE", 18: "NO", 19: "NYG", 20: "NYJ", 21: "PHI",
             22: "ARI", 23: "PIT", 24: "LAC", 25: "SF", 26: "SEA", 27: "TB", 28: "WSH", 29: "CAR", 30: "JAX", 33: "BAL", 34: "HOU"}
POSITIONS = {1: "QB", 2: "RB", 3: "WR", 4: "TE", 5: "K", 7: "P", 16: "D/ST", 14: "HC"}
SLOTS = {0: "QB", 2: "RB", 3: "FLEX", 4: "WR", 5: "FLEX", 6: "TE", 7: "OP", 16: "D/ST", 17: "K", 18: "P", 19: "HC",
         20: "BE", 21: "IR", 23: "FLEX", 24: "FLEX"}
ROSTER_RULE_COLUMNS = {"QB": "qb", "RB": "rb", "WR": "wr", "TE": "te", "FLEX": "flex", "D/ST": "dst", "K": "k", "P": "p",
                       "HC": "hc", "BE": "bench", "IR": "ir"}


class ImportError_(Exception):
    pass


class Progress:
    """What the setup page shows while an import runs."""

    def __init__(self):
        self.state = "idle"            # idle | running | done | failed
        self.step = ""
        self.done = 0
        self.total = 0
        self.log: list[str] = []
        self.error: str | None = None
        self.result: dict | None = None
        self.started_at: str | None = None

    def say(self, line: str) -> None:
        self.step = line
        self.log.append(line)
        del self.log[:-60]

    def view(self) -> dict:
        return {"state": self.state, "step": self.step, "done": self.done, "total": self.total, "log": self.log[-12:],
                "error": self.error, "result": self.result, "started_at": self.started_at}


class Espn:
    def __init__(self, client: httpx.AsyncClient, league_id: int, espn_s2: str | None, swid: str | None):
        self.client, self.league_id = client, league_id
        self.cookies = {}
        if espn_s2:
            self.cookies["espn_s2"] = espn_s2.strip()
        if swid:
            swid = swid.strip()
            self.cookies["SWID"] = swid if swid.startswith("{") else "{" + swid + "}"

    async def get(self, season: int, views: list[str], path: str = "", **params) -> dict:
        query = [("view", v) for v in views] + [(k, str(v)) for k, v in params.items()]
        if season < 2018:
            url, query = f"{API}/leagueHistory/{self.league_id}", query + [("seasonId", str(season))]
        else:
            url = f"{API}/seasons/{season}/segments/0/leagues/{self.league_id}{path}"
        await asyncio.sleep(PAUSE)
        try:
            r = await self.client.get(url, params=query, cookies=self.cookies, headers={"Accept": "application/json"},
                                      timeout=30, follow_redirects=True)
        except httpx.HTTPError as e:
            raise ImportError_(f"couldn't reach ESPN ({e.__class__.__name__})")
        if r.status_code in (401, 403):
            raise ImportError_("ESPN refused: this league is private. Add your espn_s2 and SWID cookies (see the help on this page).")
        if r.status_code == 404:
            raise ImportError_(f"ESPN has no league {self.league_id} for {season}")
        if r.status_code != 200:
            raise ImportError_(f"ESPN answered {r.status_code} for {season}")
        try:
            data = r.json()
        except ValueError:
            raise ImportError_("ESPN sent something that isn't league data (the cookies may be wrong or expired)")
        if isinstance(data, list):                       # leagueHistory: one entry per season
            data = data[0] if data else {}
        return data


# -- pure transforms (tested without the network) --------------------------------------------------------------------------


def owner_names(members_by_season: dict[int, list[dict]]) -> dict[str, str]:
    """{member GUID: display name}: first names, made unique with a last initial (then a number) when two managers share one."""
    seen: dict[str, dict] = {}
    for season in sorted(members_by_season):
        for m in members_by_season[season]:
            if m.get("id"):
                seen[m["id"]] = m
    first = {g: (m.get("firstName") or m.get("displayName") or "Manager").strip().title() for g, m in seen.items()}
    counts = defaultdict(int)
    for name in first.values():
        counts[name] += 1
    out, used = {}, set()
    for g, m in seen.items():
        name = first[g]
        if counts[name] > 1 and (m.get("lastName") or "").strip():
            name = f"{name} {m['lastName'].strip()[0].upper()}."
        base, n = name, 2
        while name in used:
            name, n = f"{base} {n}", n + 1
        used.add(name)
        out[g] = name
    return out


def team_name(t: dict) -> str:
    return (t.get("name") or f"{t.get('location', '')} {t.get('nickname', '')}").strip() or f"Team {t.get('id')}"


def player_points(entry: dict, season: int, week: int) -> tuple[float | None, float | None]:
    """(actual, projected) points for a roster entry in one scoring period."""
    ppe = entry.get("playerPoolEntry") or {}
    actual = projected = None
    for s in (ppe.get("player") or {}).get("stats") or []:
        if s.get("scoringPeriodId") == week and s.get("seasonId", season) == season:
            if s.get("statSourceId") == 0:
                actual = s.get("appliedTotal")
            elif s.get("statSourceId") == 1:
                projected = s.get("appliedTotal")
    if actual is None and "appliedStatTotal" in ppe:
        actual = ppe.get("appliedStatTotal")
    return (round(actual, 2) if actual is not None else None, round(projected, 2) if projected is not None else None)


def period_label(item: dict, regular_periods: int, last_period: int) -> str:
    tier = item.get("playoffTierType") or "NONE"
    if item.get("matchupPeriodId", 0) <= regular_periods or tier == "NONE":
        return "Regular"
    if tier == "WINNERS_BRACKET":
        return "Championship" if item["matchupPeriodId"] == last_period else "Post-WB"
    return "Post-LB"


def ranks(scores: dict) -> dict:
    order = sorted((s for s in scores.values() if s is not None), reverse=True)
    return {k: (order.index(v) + 1 if v is not None else None) for k, v in scores.items()}


async def nfl_schedule(db: sqlite3.Connection, season: int, gamedata) -> None:
    """The season's NFL games and scores (public data), weeks 1-18, into nfl_games."""
    for week in range(1, 19):
        try:
            games = (await gamedata.scoreboard(season, week)).data
        except Exception:
            games = []
        for g in games:
            db.execute("INSERT OR REPLACE INTO nfl_games (game_id, season, week, kickoff, status, completed, home_team, away_team, home_score, away_score) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (str(g.id), season, week, g.kickoff.isoformat() if g.kickoff else None, g.status.detail, int(bool(g.status.completed)),
                        g.home.team.abbr, g.away.team.abbr, g.home.score, g.away.score))


# -- the import --------------------------------------------------------------------------------------------------------------


async def run_import(out_db: Path, league_id: int, seasons: list[int], *, espn_s2: str | None, swid: str | None,
                     gamedata, progress: Progress, client: httpx.AsyncClient | None = None) -> dict:
    """Build league.db (atomically) from ESPN. Returns {"seasons": [...], "owners": [...], "latest": season}."""
    progress.state, progress.error, progress.result = "running", None, None
    progress.started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    progress.done, progress.total = 0, len(seasons) * 22
    own_client = client is None
    client = client or httpx.AsyncClient(headers={"User-Agent": "Mozilla/5.0 (Gridiron league import)"})
    espn = Espn(client, league_id, espn_s2, swid)
    out_db = Path(out_db)
    tmp = out_db.with_name(out_db.stem + ".importing.db")
    if tmp.exists():
        tmp.unlink()
    db = sqlite3.connect(tmp)
    try:
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
        fetched: dict[int, dict] = {}
        for season in sorted(seasons):
            progress.say(f"{season}: league settings and teams")
            try:
                base = await espn.get(season, ["mSettings", "mTeam", "mMatchupScore", "mDraftDetail"])
            except ImportError_ as e:
                if "no league" in str(e) and len(seasons) > 1:
                    progress.say(f"{season}: not found on ESPN, skipped")
                    progress.done += 22
                    continue
                raise
            if not base.get("teams"):
                progress.say(f"{season}: no teams, skipped")
                progress.done += 22
                continue
            fetched[season] = base
            progress.done += 1
        if not fetched:
            raise ImportError_("ESPN returned no seasons for that league")
        names = owner_names({s: b.get("members") or [] for s, b in fetched.items()})
        owner_ids: dict[str, int] = {}
        for guid, name in names.items():
            owner_ids[guid] = len(owner_ids) + 1
            db.execute("INSERT INTO owners (owner_id, display_name) VALUES (?, ?)", (owner_ids[guid], name))
        team_names: dict[str, dict[str, str]] = defaultdict(dict)
        data_dir = out_db.parent
        (data_dir / "espn").mkdir(parents=True, exist_ok=True)

        for season, base in sorted(fetched.items()):
            await _import_season(db, espn, season, base, owner_ids, names, team_names, data_dir, gamedata, progress)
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
    (data_dir / "team_names.json").write_text(json.dumps(team_names, indent=1, ensure_ascii=False), encoding="utf-8")
    latest = max(fetched)
    teams_latest = fetched[latest]["teams"]
    guid_of = lambda t: t.get("primaryOwner") or ((t.get("owners") or [None])[0])
    result = {"seasons": sorted(fetched), "latest": latest,
              "owners": sorted({names[guid_of(t)] for t in teams_latest if guid_of(t) in names}),
              "league_name": (fetched[latest].get("settings") or {}).get("name")}
    progress.state, progress.result, progress.done = "done", result, progress.total
    progress.say(f"Done: {len(fetched)} season{'s' if len(fetched) != 1 else ''} imported")
    return result


async def _import_season(db, espn: Espn, season: int, base: dict, owner_ids, names, team_names, data_dir: Path, gamedata,
                         progress: Progress) -> None:
    settings = base.get("settings") or {}
    sched = settings.get("scheduleSettings") or {}
    regular = int(sched.get("matchupPeriodCount") or 14)
    periods = {int(k): v for k, v in (sched.get("matchupPeriods") or {}).items()} or {}
    teams = base["teams"]
    guid_of = lambda t: t.get("primaryOwner") or ((t.get("owners") or [None])[0])
    owner_of = {t["id"]: owner_ids.get(guid_of(t)) for t in teams}
    if any(v is None for v in owner_of.values()):                   # a team with no manager listed: name it after the team
        for t in teams:
            if owner_of[t["id"]] is None:
                oid = max(owner_ids.values(), default=0) + 1
                owner_ids[f"team-{season}-{t['id']}"] = oid
                names[f"team-{season}-{t['id']}"] = team_name(t)
                db.execute("INSERT OR IGNORE INTO owners (owner_id, display_name) VALUES (?, ?)", (oid, team_name(t)))
                owner_of[t["id"]] = oid
    owner_name = {oid: n for n, oid in ((names.get(g, g), i) for g, i in owner_ids.items())}
    scoring = (settings.get("scoringSettings") or {})
    scoring_type = scoring.get("scoringType") or "Custom"
    db.execute("INSERT OR REPLACE INTO seasons (season, num_teams, scoring_type) VALUES (?, ?, ?)", (season, len(teams), scoring_type))
    for t in teams:
        team_names[owner_name.get(owner_of[t["id"]], str(owner_of[t["id"]]))][str(season)] = team_name(t)

    # divisions
    divs = {}
    for d in sched.get("divisions") or []:
        cur = db.execute("INSERT INTO divisions (season, division_name) VALUES (?, ?)", (season, d.get("name") or f"Division {d.get('id', 0) + 1}"))
        divs[d.get("id")] = cur.lastrowid
    for t in teams:
        if t.get("divisionId") in divs:
            db.execute("INSERT OR IGNORE INTO division_members (division_id, owner_id) VALUES (?, ?)", (divs[t["divisionId"]], owner_of[t["id"]]))

    # rules: lineup slots, scoring, playoffs
    counts = defaultdict(int)
    for sid, n in ((settings.get("rosterSettings") or {}).get("lineupSlotCounts") or {}).items():
        slot = SLOTS.get(int(sid))
        if slot and n:
            counts[slot] += int(n)
    cols = {c: counts.get(s, 0) for s, c in ROSTER_RULE_COLUMNS.items()}
    db.execute(f"INSERT OR REPLACE INTO roster_rules (season, {', '.join(cols)}, total_slots) VALUES (?, {', '.join('?' * len(cols))}, ?)",
               (season, *cols.values(), sum(counts.values())))
    items = {int(i["statId"]): float(i.get("points", 0)) for i in scoring.get("scoringItems") or [] if "statId" in i}
    db.executemany("INSERT OR REPLACE INTO rules (season, stat_category, points) VALUES (?, ?, ?)",
                   [(season, f"espn:{k}", v) for k, v in items.items()])
    playoff_teams = int(sched.get("playoffTeamCount") or 0)
    db.execute("INSERT OR REPLACE INTO playoff_rules (season, playoff_team_count, qualification_method, regular_season_end_week, notes) "
               "VALUES (?, ?, 'espn', ?, 'imported from ESPN')", (season, playoff_teams, regular))
    status = base.get("status") or {}
    (data_dir / "espn" / f"settings_{season}.json").write_text(json.dumps({
        "season": season, "name": settings.get("name"), "teams": len(teams), "regular_season_weeks": regular,
        "playoff_team_count": playoff_teams, "divisions": [d.get("name") for d in sched.get("divisions") or []],
        "lineup_slots": dict(counts), "scoring_items": items, "scoring_type": scoring_type,
        "current_matchup_period": status.get("currentMatchupPeriod"), "final_scoring_period": status.get("finalScoringPeriod"),
    }, indent=1), encoding="utf-8")

    # NFL schedule and scores (public)
    progress.say(f"{season}: NFL schedule")
    await nfl_schedule(db, season, gamedata)
    progress.done += 1

    # weekly rosters (each player's points, starters and bench)
    played_periods = sorted({i["matchupPeriodId"] for i in base.get("schedule") or []
                             if (i.get("home") or {}).get("totalPoints") or (i.get("away") or {}).get("totalPoints")})
    weeks = sorted({w for p in played_periods for w in periods.get(p, [p])})
    bench: dict[tuple[int, int], float] = {}
    for week in weeks:
        progress.say(f"{season}: week {week} rosters")
        data = await espn.get(season, ["mRoster"], scoringPeriodId=week)
        for t in data.get("teams") or []:
            tid = t.get("id")
            if tid not in owner_of:
                continue
            cur = db.execute("INSERT OR REPLACE INTO fantasy_rosters (season, week, team_id, owner_id, team_name, scoring_type, extracted_at) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?)", (season, week, tid, owner_of[tid], team_name(next((x for x in teams if x["id"] == tid), t)),
                                                             scoring_type, datetime.now(timezone.utc).isoformat(timespec="seconds")))
            roster_id = cur.lastrowid
            be = 0.0
            for e in (t.get("roster") or {}).get("entries") or []:
                pl = ((e.get("playerPoolEntry") or {}).get("player")) or {}
                pid = e.get("playerId") or pl.get("id")
                if pid is None:
                    continue
                pos = POSITIONS.get(pl.get("defaultPositionId"))
                db.execute("INSERT OR IGNORE INTO players (player_id, name, position, pro_team) VALUES (?, ?, ?, ?)",
                           (pid, pl.get("fullName") or f"Player {pid}", pos, PRO_TEAMS.get(pl.get("proTeamId"))))
                slot = SLOTS.get(e.get("lineupSlotId"), "BE")
                actual, projected = player_points(e, season, week)
                if slot == "BE" and actual:
                    be += actual
                db.execute("INSERT OR REPLACE INTO fantasy_roster_players (roster_id, player_id, slot_position, actual_points, projected_points, injury_status, pro_team) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?)", (roster_id, pid, slot, actual, projected, e.get("injuryStatus") or pl.get("injuryStatus"),
                                                           PRO_TEAMS.get(pl.get("proTeamId"))))
            bench[(tid, week)] = round(be, 2)
        progress.done += 1

    # matchups and scores
    items_sched = [i for i in base.get("schedule") or [] if i.get("home") and i.get("away")]
    last_period = max((i["matchupPeriodId"] for i in items_sched), default=regular)
    by_period = defaultdict(list)
    for i in items_sched:
        by_period[i["matchupPeriodId"]].append(i)
    div_of = {t["id"]: t.get("divisionId") for t in teams}
    league_week = 0
    for p in sorted(by_period):
        games = by_period[p]
        week = (periods.get(p) or [p])[0]
        scores = {}
        for g in games:
            for side in ("home", "away"):
                pts = g[side].get("totalPoints")
                scores[g[side]["teamId"]] = pts if (pts or g.get("winner") not in (None, "UNDECIDED")) else None
        if all(v is None for v in scores.values()):
            continue                                                  # not played yet: the schedule file keeps it
        league_week += 1
        rank = ranks(scores)
        div_rank = {}
        for dv in set(div_of.values()):
            div_rank.update(ranks({t: s for t, s in scores.items() if div_of.get(t) == dv}))
        for g in games:
            gid = season * 100000 + 90000 + int(g.get("id", 0))
            db.execute("INSERT OR REPLACE INTO matchups (game_id, season, week, league_week, season_period) VALUES (?, ?, ?, ?, ?)",
                       (gid, season, week, league_week, period_label(g, regular, last_period)))
            h, a = g["home"]["teamId"], g["away"]["teamId"]
            for us, them in ((h, a), (a, h)):
                s_us, s_them = scores.get(us), scores.get(them)
                b_us, b_them = bench.get((us, week)), bench.get((them, week))
                db.execute("""INSERT OR REPLACE INTO matchup_team_stats (game_id, owner_id, opponent_owner_id, team_score, opponent_score,
                                  score_diff, bench_score, opponent_bench_score, bench_score_diff, score_rank_on_week,
                                  opponent_score_rank_on_week, division_score_rank_on_week, opponent_division_score_rank_on_week)
                              VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                           (gid, owner_of[us], owner_of[them], s_us, s_them,
                            None if s_us is None or s_them is None else round(s_us - s_them, 2), b_us, b_them,
                            None if b_us is None or b_them is None else round(b_us - b_them, 2),
                            rank.get(us), rank.get(them), div_rank.get(us), div_rank.get(them)))

    # the full schedule (played and not), for setting the league up here mid-season
    own_names = {t["id"]: owner_name.get(owner_of[t["id"]]) for t in teams}
    schedule_doc = {"format": "gridiron-schedule/1", "source": "espn", "season": season,
                    "teams": [{"owner": own_names[t["id"]], "name": team_name(t)} for t in teams],
                    "weeks": {str(p): [{"home": own_names[g["home"]["teamId"]], "away": own_names[g["away"]["teamId"]]} for g in gs]
                              for p, gs in sorted(by_period.items()) if p <= regular}}
    (data_dir / "espn" / f"schedule_{season}.json").write_text(json.dumps(schedule_doc, indent=1, ensure_ascii=False), encoding="utf-8")

    # final standings (finished seasons)
    for t in teams:
        place = t.get("rankCalculatedFinal") or 0
        if place:
            db.execute("INSERT OR REPLACE INTO final_placements (season, place, owner_id, note) VALUES (?, ?, ?, NULL)", (season, place, owner_of[t["id"]]))

    # the draft
    for pk in ((base.get("draftDetail") or {}).get("picks") or []):
        if pk.get("playerId") is None or pk.get("teamId") not in owner_of:
            continue
        tx = f"espn-draft-{season}-{pk.get('overallPickNumber')}"
        db.execute("INSERT INTO transactions (transaction_id, season, scoring_period, type, status, team_id, owner_id, processed_at) "
                   "VALUES (?, ?, 0, 'DRAFT', 'EXECUTED', ?, ?, NULL)", (tx, season, pk["teamId"], owner_of[pk["teamId"]]))
        db.execute("INSERT INTO transaction_items (transaction_id, seq, item_type, player_id, to_team_id, to_owner_id, is_keeper, overall_pick) "
                   "VALUES (?, 0, 'DRAFT', ?, ?, ?, ?, ?)", (tx, pk["playerId"], pk["teamId"], owner_of[pk["teamId"]], int(bool(pk.get("keeper"))),
                                                             pk.get("overallPickNumber")))
    progress.done = min(progress.total, progress.done + max(0, 20 - len(weeks)))
    progress.say(f"{season}: done ({len(teams)} teams, {len(weeks)} weeks)")
