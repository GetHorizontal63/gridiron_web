"""Sleeper fallback provider.

Sleeper has no live scores or box scores, so it only backs up: season state,
schedule (no scores, Sleeper game ids), players, injuries and weekly player
stat lines. Everything else raises NotSupported.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

import httpx

from ..models import (
    BoxScore,
    Game,
    GameStatus,
    Injury,
    Player,
    PlayerGameStats,
    SeasonState,
    Team,
    TeamScore,
)
from .base import NotSupported, ProviderError

API = "https://api.sleeper.app/v1"
SCHEDULE = "https://api.sleeper.app/schedule/nfl"  # unofficial, unversioned
PLAYERS_TTL = 6 * 3600  # the players file is ~15 MB; refresh a few times a day

_SEASON_TYPES = {"pre": 1, "regular": 2, "post": 3}
_SLEEPER_TO_ESPN_ABBR = {"WAS": "WSH"}
_FANTASY_POSITIONS = {"QB", "RB", "WR", "TE", "K", "P"}
_STATUS = {
    "pre_game": ("pre", False, "Scheduled"),
    "in_progress": ("in", False, "In progress"),
    "complete": ("post", True, "Final"),
}


def _abbr(sleeper_abbr: str) -> str:
    return _SLEEPER_TO_ESPN_ABBR.get(sleeper_abbr, sleeper_abbr)


def _bare_team(abbr: str) -> Team:
    return Team(id=abbr, abbr=abbr, name=abbr, display_name=abbr)


class SleeperProvider:
    name = "sleeper"

    def __init__(self, client: httpx.AsyncClient):
        self._client = client
        self._players: tuple[float, list[Player], dict[str, str]] | None = None

    async def _get(self, url: str):
        try:
            r = await self._client.get(url)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ProviderError(f"Sleeper {url}: {e}") from e

    async def season_state(self) -> SeasonState:
        d = await self._get(f"{API}/state/nfl")
        try:
            return SeasonState(
                season=int(d["season"]),
                season_type=_SEASON_TYPES.get(d.get("season_type", "regular"), 2),
                week=int(d["week"]),
                source=self.name,
            )
        except (KeyError, ValueError) as e:
            raise ProviderError(f"Sleeper state payload: {e}") from e

    async def teams(self) -> list[Team]:
        raise NotSupported("Sleeper has no team metadata endpoint")

    async def scoreboard(self, season: int | None, week: int | None, season_type: int = 2) -> list[Game]:
        if season is None or week is None:
            state = await self.season_state()
            season, week, season_type = state.season, state.week, state.season_type
        kind = {v: k for k, v in _SEASON_TYPES.items()}[season_type]
        rows = await self._get(f"{SCHEDULE}/{kind}/{season}")
        games = []
        for r in rows:
            if r.get("week") != week:
                continue
            state, completed, detail = _STATUS.get(r.get("status"), ("pre", False, "Scheduled"))
            kickoff = datetime.fromisoformat(r["date"]).replace(tzinfo=timezone.utc)
            games.append(
                Game(
                    id=str(r["game_id"]),
                    season=season,
                    season_type=season_type,
                    week=week,
                    kickoff=kickoff,
                    status=GameStatus(state=state, completed=completed, detail=detail),
                    home=TeamScore(team=_bare_team(_abbr(r["home"]))),
                    away=TeamScore(team=_bare_team(_abbr(r["away"]))),
                    source=self.name,
                )
            )
        return games

    async def box_score(self, game_id: str) -> BoxScore:
        raise NotSupported("Sleeper has no box scores")

    async def _load_players(self) -> tuple[list[Player], dict[str, str]]:
        """Returns (players, sleeper_id -> espn_id crosswalk)."""
        if self._players and time.monotonic() - self._players[0] < PLAYERS_TTL:
            return self._players[1], self._players[2]
        raw = await self._get(f"{API}/players/nfl")
        players, xwalk = [], {}
        for sid, p in raw.items():
            pos = (p.get("position") or "").upper()
            if pos not in _FANTASY_POSITIONS:
                continue
            espn_id = p.get("espn_id")
            pid = str(espn_id) if espn_id else f"sleeper:{sid}"
            xwalk[sid] = pid
            team = p.get("team")
            players.append(
                Player(
                    id=pid,
                    sleeper_id=sid,
                    name=p.get("full_name") or f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(),
                    position=pos,
                    team_abbr=_abbr(team) if team else None,
                    status=p.get("status"),
                    injury_status=p.get("injury_status"),
                    rank=p.get("search_rank") if isinstance(p.get("search_rank"), int) and p.get("search_rank") < 9_000_000 else None,
                )
            )
        self._players = (time.monotonic(), players, xwalk)
        return players, xwalk

    async def players(self) -> list[Player]:
        return (await self._load_players())[0]

    async def injuries(self) -> list[Injury]:
        return [
            Injury(
                player_id=p.id,
                name=p.name,
                position=p.position,
                team_abbr=p.team_abbr,
                status=p.injury_status,
            )
            for p in await self.players()
            if p.injury_status
        ]

    async def player_stats(self, season: int, week: int, season_type: int = 2) -> list[PlayerGameStats]:
        kind = {v: k for k, v in _SEASON_TYPES.items()}[season_type]
        stats = await self._get(f"{API}/stats/nfl/{kind}/{season}/{week}")
        players, xwalk = await self._load_players()
        by_id = {p.id: p for p in players}
        out = []
        for sid, s in stats.items():
            pid = xwalk.get(sid)
            if pid is None:  # TEAM_* rows, defenders, non-fantasy positions
                continue
            p = by_id[pid]
            clean = {
                k: float(v)
                for k, v in s.items()
                if isinstance(v, (int, float)) and not k.startswith(("pts_", "pos_rank_"))
            }
            out.append(PlayerGameStats(player_id=pid, name=p.name, position=p.position,
                                       team_abbr=p.team_abbr, stats=clean))
        return out
