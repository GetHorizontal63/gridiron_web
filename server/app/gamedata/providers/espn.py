"""ESPN public site API provider (real NFL games, not ESPN Fantasy).

Unofficial and undocumented; every mapper is defensive so a missing field
degrades to None instead of raising. Anything structural that breaks raises
ProviderError so the service can fall back to Sleeper.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone

import httpx

from .. import plays as playparse
from .. import timeline
from ..models import (
    BoxScore,
    Game,
    GameStatus,
    Injury,
    Player,
    PlayerGameStats,
    ScoringPlay,
    SeasonState,
    Team,
    TeamGameStats,
    TeamScore,
)
from .base import NotSupported, ProviderError

BASE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
# the same API on ESPN's other host: some data centres get 403 from site.api but not from site.web.api (a Hostinger VPS
# did); a 403 moves the provider over, and it stays on whichever host last answered
BASES = (BASE, "https://site.web.api.espn.com/apis/site/v2/sports/football/nfl")

# (box score category, ESPN stat key) -> normalized stat key (Sleeper naming)
_STAT_MAP: dict[tuple[str, str], str] = {
    ("passing", "passingYards"): "pass_yd",
    ("passing", "passingTouchdowns"): "pass_td",
    ("passing", "interceptions"): "pass_int",
    ("rushing", "rushingAttempts"): "rush_att",
    ("rushing", "rushingYards"): "rush_yd",
    ("rushing", "rushingTouchdowns"): "rush_td",
    ("receiving", "receptions"): "rec",
    ("receiving", "receivingYards"): "rec_yd",
    ("receiving", "receivingTouchdowns"): "rec_td",
    ("receiving", "receivingTargets"): "rec_tgt",
    ("fumbles", "fumbles"): "fum",
    ("fumbles", "fumblesLost"): "fum_lost",
    ("fumbles", "fumblesRecovered"): "fum_rec",
    ("defensive", "totalTackles"): "tkl",
    ("defensive", "soloTackles"): "tkl_solo",
    ("defensive", "sacks"): "sack",
    ("defensive", "tacklesForLoss"): "tkl_loss",
    ("defensive", "passesDefended"): "pass_def",
    ("defensive", "QBHits"): "qb_hit",
    ("defensive", "defensiveTouchdowns"): "def_td",
    ("interceptions", "interceptions"): "int",
    ("interceptions", "interceptionYards"): "int_yd",
    ("interceptions", "interceptionTouchdowns"): "int_td",
    ("kickReturns", "kickReturns"): "kr",
    ("kickReturns", "kickReturnYards"): "kr_yd",
    ("kickReturns", "kickReturnTouchdowns"): "kr_td",
    ("puntReturns", "puntReturns"): "pr",
    ("puntReturns", "puntReturnYards"): "pr_yd",
    ("puntReturns", "puntReturnTouchdowns"): "pr_td",
    ("kicking", "longFieldGoalMade"): "fg_long",
    ("punting", "punts"): "punts",
    ("punting", "puntYards"): "punt_yd",
    ("punting", "puntsInside20"): "punt_in20",
    ("punting", "touchbacks"): "punt_tb",
}

# Compound ESPN keys: key -> (separator, [normalized keys for each part])
_COMPOUND: dict[tuple[str, str], tuple[str, list[str]]] = {
    ("passing", "completions/passingAttempts"): ("/", ["pass_cmp", "pass_att"]),
    ("passing", "sacks-sackYardsLost"): ("-", ["pass_sack", "pass_sack_yd"]),
    ("kicking", "fieldGoalsMade/fieldGoalAttempts"): ("/", ["fgm", "fga"]),
    ("kicking", "extraPointsMade/extraPointAttempts"): ("/", ["xpm", "xpa"]),
}


def _num(value) -> float | None:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _int(value) -> int | None:
    n = _num(value)
    return None if n is None else int(n)


def _parse_dt(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _team(t: dict) -> Team:
    logo = t.get("logo") or next(iter(t.get("logos") or []), {}).get("href")
    return Team(
        id=str(t["id"]),
        abbr=t.get("abbreviation", ""),
        name=t.get("name") or t.get("displayName", ""),
        display_name=t.get("displayName", ""),
        color=t.get("color"),
        logo=logo,
    )


def _record(c: dict) -> str | None:
    recs = c.get("records") or c.get("record") or []
    for r in recs:
        if r.get("type") == "total" or r.get("name") == "overall":
            return r.get("summary") or r.get("displayValue")
    return None


def _status(s: dict) -> GameStatus:
    t = s.get("type", {})
    return GameStatus(
        state=t.get("state", "pre"),
        completed=bool(t.get("completed")),
        detail=t.get("detail") or t.get("description", ""),
        period=int(s.get("period") or 0),
        clock=s.get("displayClock"),
    )


def parse_game(event: dict, venue: str | None = None) -> Game:
    """Map a scoreboard event, or a summary `header`, to a Game."""
    comp = event["competitions"][0]
    season = event.get("season", {})
    home = away = None
    for c in comp["competitors"]:
        ts = TeamScore(
            team=_team(c["team"]),
            score=_int(c.get("score")),
            record=_record(c),
            winner=c.get("winner"),
        )
        if c.get("homeAway") == "home":
            home = ts
        else:
            away = ts
    if home is None or away is None:
        raise ProviderError(f"ESPN event {event.get('id')} missing home/away competitor")
    week = event.get("week")  # {"number": n} on the scoreboard, a bare int on a summary header
    week = week.get("number") if isinstance(week, dict) else week
    week = week or comp.get("week", {}).get("number") or 0
    broadcast = comp.get("broadcast")
    if isinstance(broadcast, list):
        broadcast = broadcast[0].get("name") if broadcast else None
    return Game(
        id=str(event["id"]),
        season=int(season.get("year") or 0),
        season_type=int(season.get("type") or 2),
        week=int(week),
        kickoff=_parse_dt(comp.get("date") or event.get("date")),
        status=_status(comp.get("status") or event.get("status", {})),
        home=home,
        away=away,
        venue=venue or comp.get("venue", {}).get("fullName"),
        broadcast=broadcast,
        possession_team_id=(comp.get("situation") or {}).get("possession"),
        red_zone=bool((comp.get("situation") or {}).get("isRedZone")),
    )


_ROSTER_POS = {"QB": "QB", "RB": "RB", "FB": "RB", "HB": "RB", "WR": "WR", "TE": "TE", "PK": "K", "K": "K", "P": "P"}
_ROSTER_STATUS = {"injuredReserveOrOut": "Injured Reserve", "suspended": "Suspended", "practiceSquad": "Practice Squad"}


def parse_roster(doc: dict, abbr: str) -> list[Player]:
    """One team's roster page -> its fantasy-position players."""
    team = ((doc.get("team") or {}).get("abbreviation")) or abbr
    out = []
    for group in doc.get("athletes") or []:
        status = _ROSTER_STATUS.get(group.get("position") or "", "Active")
        for a in group.get("items") or []:
            pos = _ROSTER_POS.get(((a.get("position") or {}).get("abbreviation") or "").upper())
            if pos and a.get("id") and a.get("fullName"):
                out.append(Player(id=str(a["id"]), name=a["fullName"], position=pos, team_abbr=team, status=status))
    return out


def parse_box_score(summary: dict) -> BoxScore:
    header = summary["header"]
    venue = (summary.get("gameInfo") or {}).get("venue", {}).get("fullName")
    game = parse_game(header, venue=venue)

    lines: dict[str, PlayerGameStats] = {}
    names = playparse.NameIndex()
    for team_block in summary.get("boxscore", {}).get("players", []):
        abbr = team_block["team"].get("abbreviation")
        team_id = str(team_block["team"].get("id", ""))
        for cat in team_block.get("statistics", []):
            cat_name, keys = cat["name"], cat.get("keys", [])
            for a in cat.get("athletes", []):
                ath = a["athlete"]
                names.add(team_id, str(ath["id"]), ath.get("firstName", ""), ath.get("lastName", ""))
                line = lines.setdefault(
                    str(ath["id"]),
                    PlayerGameStats(player_id=str(ath["id"]), name=ath.get("displayName", ""), team_abbr=abbr),
                )
                for key, raw in zip(keys, a.get("stats", [])):
                    if (cat_name, key) in _COMPOUND:
                        sep, out_keys = _COMPOUND[(cat_name, key)]
                        for out_key, part in zip(out_keys, str(raw).split(sep)):
                            n = _num(part)
                            if n is not None:
                                line.stats[out_key] = n
                    elif (cat_name, key) in _STAT_MAP:
                        n = _num(raw)
                        if n is not None:
                            line.stats[_STAT_MAP[(cat_name, key)]] = n

    events = playparse.extract(summary, names)
    for pid, extra in events.player_stats.items():
        if pid in lines:
            for k, v in extra.items():
                lines[pid].stats[k] = lines[pid].stats.get(k, 0.0) + v
    for line in lines.values():  # can't have more punts inside the 10 than ESPN counts inside the 20
        if "punt_in10" in line.stats:
            line.stats["punt_in10"] = min(line.stats["punt_in10"], line.stats.get("punt_in20", 0.0))

    total_yards = {}
    for t in summary.get("boxscore", {}).get("teams", []):
        for st in t.get("statistics", []):
            if st.get("name") == "totalYards":
                total_yards[str(t["team"]["id"])] = _num(st.get("displayValue"))
    def team_sum(abbr: str, key: str) -> float:
        return sum(p.stats.get(key, 0.0) for p in lines.values() if p.team_abbr == abbr)

    sides = ((game.home, game.away), (game.away, game.home))
    teams = []
    for me, opp in sides:
        defense = {k: team_sum(me.team.abbr, k) for k in ("sack", "int", "def_td", "int_td", "kr", "kr_td", "kr_yd", "pr", "pr_td", "pr_yd")}
        # ESPN credits a fumble recovery when the *opponent* loses the ball; the box score's
        # "fumbles recovered" also counts a team recovering its own fumbles, so use the opponent's lost fumbles.
        defense["fum_rec"] = team_sum(opp.team.abbr, "fum_lost")
        defense["fum_td"] = max(defense["def_td"] - defense["int_td"], 0.0)
        for k, v in events.team_stats.get(me.team.id, {}).items():
            defense[k] = defense.get(k, 0.0) + v
        mine, theirs = me.score or 0, opp.score or 0
        if total_yards.get(opp.team.id) is not None:
            defense["yards_allowed"] = total_yards[opp.team.id]
        defense.update(points_allowed=float(theirs), points_scored=float(mine), margin=float(mine - theirs),
                       win=float(mine > theirs), loss=float(mine < theirs), tie=float(mine == theirs))
        teams.append(TeamGameStats(team_id=me.team.id, team_abbr=me.team.abbr, points=me.score, stats=defense))
    # D/ST points allowed exclude points the opponent's own defense/special teams scored against us.
    by_id = {t.team_id: t for t in teams}
    for t, (me, opp) in zip(teams, sides):
        o = by_id[opp.team.id].stats
        scored_on_us = 6 * (o["int_td"] + o["fum_td"] + o["kr_td"] + o["pr_td"]) + 2 * o.get("safety", 0.0)
        t.stats["points_allowed_adj"] = max(t.stats["points_allowed"] - scored_on_us, 0.0)

    plays = []
    for sp in summary.get("scoringPlays", []):
        plays.append(
            ScoringPlay(
                id=str(sp["id"]),
                type=sp.get("type", {}).get("text", ""),
                text=sp.get("text", ""),
                period=int(sp.get("period", {}).get("number", 0)),
                clock=sp.get("clock", {}).get("displayValue"),
                team_id=(sp.get("team") or {}).get("id"),
                home_score=int(sp.get("homeScore", 0)),
                away_score=int(sp.get("awayScore", 0)),
            )
        )
    try:
        tl = timeline.as_dicts(timeline.build(summary, names, {p.player_id: dict(p.stats) for p in lines.values()},
                                              {t.team_id: dict(t.stats) for t in teams}, game.home.team.id, game.away.team.id,
                                              game.status.completed))
    except Exception as e:                     # play-by-play is a bonus: never lose the box score over it
        tl, events.unmatched = [], events.unmatched + [f"timeline: {e.__class__.__name__}: {e}"]
    return BoxScore(game=game, players=list(lines.values()), teams=teams, scoring_plays=plays,
                    warnings=events.unmatched, updated_at=datetime.now(timezone.utc), timeline=tl)


_ATHLETE_LINK_ID = re.compile(r"/id/(\d+)/")


def _injury_athlete_id(ath: dict) -> str | None:
    """The injuries feed has no athlete id field (its top-level `id` is the injury
    record); the ESPN athlete id only appears in the player-card URLs."""
    if ath.get("id"):
        return str(ath["id"])
    for link in ath.get("links", []):
        m = _ATHLETE_LINK_ID.search(link.get("href", ""))
        if m:
            return m.group(1)
    return None


def parse_injuries(payload: dict) -> list[Injury]:
    out = []
    for team_block in payload.get("injuries", []):
        for item in team_block.get("injuries", []):
            ath = item.get("athlete", {})
            athlete_id = _injury_athlete_id(ath)
            if not athlete_id:
                continue
            details = item.get("details") or {}
            detail = " ".join(x for x in (details.get("type"), details.get("location")) if x) or None
            out.append(
                Injury(
                    player_id=athlete_id,
                    name=ath.get("displayName", ""),
                    position=(ath.get("position") or {}).get("abbreviation"),
                    team_abbr=(ath.get("team") or {}).get("abbreviation"),
                    status=item.get("status", ""),
                    detail=detail,
                    updated_at=_parse_dt(item["date"]) if item.get("date") else None,
                )
            )
    return out


class EspnProvider:
    name = "espn"

    def __init__(self, client: httpx.AsyncClient):
        self._client = client
        self._base = 0                                   # index into BASES: the host that last answered

    async def _get(self, path: str, **params) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        order = [self._base] + [i for i in range(len(BASES)) if i != self._base]
        last = None
        for i in order:
            try:
                r = await self._client.get(f"{BASES[i]}{path}", params=params)
                if r.status_code == 403:                 # this host refuses us: try ESPN's other one
                    last = httpx.HTTPStatusError(f"403 from {BASES[i].split('/')[2]}", request=r.request, response=r)
                    continue
                r.raise_for_status()
                data = r.json()
            except (httpx.HTTPError, ValueError) as e:
                raise ProviderError(f"ESPN {path}: {e}") from e
            self._base = i
            return data
        raise ProviderError(f"ESPN {path}: {last}")

    async def season_state(self) -> SeasonState:
        d = await self._get("/scoreboard")
        try:
            return SeasonState(season=d["season"]["year"], season_type=d["season"]["type"], week=d["week"]["number"])
        except KeyError as e:
            raise ProviderError(f"ESPN scoreboard missing {e}") from e

    async def teams(self) -> list[Team]:
        d = await self._get("/teams")
        try:
            return [_team(t["team"]) for t in d["sports"][0]["leagues"][0]["teams"]]
        except (KeyError, IndexError) as e:
            raise ProviderError(f"ESPN teams payload: {e}") from e

    async def scoreboard(self, season: int | None, week: int | None, season_type: int = 2) -> list[Game]:
        params = {}
        if season is not None and week is not None:
            params = {"dates": season, "seasontype": season_type, "week": week}
        d = await self._get("/scoreboard", **params)
        try:
            return [parse_game(e) for e in d["events"]]
        except KeyError as e:
            raise ProviderError(f"ESPN scoreboard payload: {e}") from e

    async def box_score(self, game_id: str) -> BoxScore:
        d = await self._get("/summary", event=game_id)
        try:
            return parse_box_score(d)
        except KeyError as e:
            raise ProviderError(f"ESPN summary {game_id} payload: {e}") from e

    async def injuries(self) -> list[Injury]:
        return parse_injuries(await self._get("/injuries"))

    async def players(self) -> list[Player]:
        raise NotSupported("ESPN site API has no cheap league-wide player list")

    async def rosters(self) -> list[Player]:
        """All 32 teams' rosters (active, injured, suspended and practice squad): every player's team and position,
        punters included, keyed by ESPN id. One request per team."""
        from ...leagues.teamplayers import NFL_TEAMS
        docs = await asyncio.gather(*(self._get(f"/teams/{tid}/roster") for tid, _, _ in NFL_TEAMS))
        out: list[Player] = []
        for (tid, abbr, _), doc in zip(NFL_TEAMS, docs):
            out.extend(parse_roster(doc, abbr))
        return out

    async def player_stats(self, season: int, week: int, season_type: int = 2) -> list[PlayerGameStats]:
        games = await self.scoreboard(season, week, season_type)
        lines: list[PlayerGameStats] = []
        for g in games:
            if g.status.state == "pre":
                continue
            lines.extend((await self.box_score(g.id)).players)
        return lines
