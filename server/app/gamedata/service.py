"""Game data service: provider fallback + caching.

Callers get a `Result` (data plus where it came from and whether it's stale).
Clients never talk to ESPN/Sleeper directly, so 16 managers refreshing a
scoreboard cost one upstream call per TTL window.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from .models import BoxScore, Game, Injury, Player, PlayerGameStats, SeasonState, Team
from .providers.base import GameDataProvider, NotSupported, ProviderError

LIVE_TTL = 5  # seconds, while any game is in progress (ESPN itself caches box scores ~1s, the scoreboard ~8s)
IDLE_TTL = 300
FINAL_TTL = 24 * 3600
INJURY_TTL = 600
PLAYERS_TTL = 6 * 3600
BREAKER_COOLDOWN = 30


class AllProvidersFailed(Exception):
    pass


@dataclass
class Result:
    data: Any
    source: str
    fetched_at: datetime
    stale: bool = False


@dataclass
class WeekStats:
    """Stat lines for every started game in a week: {espn player id: stats} and {espn team id: stats}."""

    players: dict[str, dict[str, float]]
    teams: dict[str, dict[str, float]]
    complete: bool  # every game of the week is final


@dataclass
class _Entry:
    result: Result
    expires: float


class GameDataService:
    def __init__(self, providers: list[GameDataProvider], clock: Callable[[], float] = time.monotonic):
        self.providers = providers
        self._clock = clock
        self._cache: dict[str, _Entry] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._down_until: dict[str, float] = {}

    async def _fetch(self, key: str, op: str, args: tuple, ttl_fn: Callable[[Any], float]) -> Result:
        entry = self._cache.get(key)
        if entry and entry.expires > self._clock():
            return entry.result
        async with self._locks.setdefault(key, asyncio.Lock()):
            entry = self._cache.get(key)  # another waiter may have filled it
            if entry and entry.expires > self._clock():
                return entry.result
            try:
                result = await self._from_providers(op, args)
            except AllProvidersFailed:
                if entry:  # serve stale rather than error during an upstream outage
                    entry.result.stale = True
                    return entry.result
                raise
            self._cache[key] = _Entry(result, self._clock() + ttl_fn(result.data))
            return result

    async def _from_providers(self, op: str, args: tuple) -> Result:
        """Ask each provider in turn. A provider that just failed an operation is skipped for that operation only (a
        broken injuries feed mustn't stop box scores), and only while another provider can answer it: when every
        healthy one lacks the operation (Sleeper has no box scores), the resting one is asked anyway."""
        now = self._clock()
        able = [p for p in self.providers if getattr(p, op, None) is not None]
        healthy = [p for p in able if self._down_until.get((p.name, op), 0) <= now]
        resting = [p for p in able if p not in healthy]
        errors = []
        for group in (healthy, resting):
            for p in group:
                try:
                    data = await getattr(p, op)(*args)
                except NotSupported:
                    continue
                except ProviderError as e:
                    self._down_until[(p.name, op)] = self._clock() + BREAKER_COOLDOWN
                    errors.append(str(e))
                    continue
                self._down_until.pop((p.name, op), None)
                return Result(data=data, source=p.name, fetched_at=datetime.now(timezone.utc))
            if errors:
                break                            # a real failure: say what it was rather than retry a resting provider
        raise AllProvidersFailed("; ".join(errors) or f"no provider supports {op}")

    # -- public API ---------------------------------------------------------

    async def season_state(self) -> Result:
        return await self._fetch("state", "season_state", (), lambda _: IDLE_TTL)

    async def teams(self) -> Result:
        return await self._fetch("teams", "teams", (), lambda _: FINAL_TTL)

    async def scoreboard(self, season: int | None = None, week: int | None = None, season_type: int = 2) -> Result:
        def ttl(games: list[Game]) -> float:
            now = datetime.now(timezone.utc)
            if any(g.status.state == "in" for g in games):
                return LIVE_TTL
            # a game about to kick off (or delayed past kickoff) needs fast refresh too
            if any(g.status.state == "pre" and (g.kickoff - now).total_seconds() < IDLE_TTL for g in games):
                return LIVE_TTL
            if games and all(g.status.completed for g in games):
                return FINAL_TTL if season is not None else IDLE_TTL
            return IDLE_TTL

        return await self._fetch(f"sb:{season}:{week}:{season_type}", "scoreboard", (season, week, season_type), ttl)

    async def box_score(self, game_id: str) -> Result:
        def ttl(b: BoxScore) -> float:
            return FINAL_TTL if b.game.status.completed else LIVE_TTL if b.game.status.state == "in" else IDLE_TTL

        return await self._fetch(f"box:{game_id}", "box_score", (game_id,), ttl)

    async def injuries(self) -> Result:
        return await self._fetch("injuries", "injuries", (), lambda _: INJURY_TTL)

    async def players(self) -> Result:
        return await self._fetch("players", "players", (), lambda _: PLAYERS_TTL)

    async def rosters(self) -> Result:
        """Every NFL team's roster today: the players' current teams and positions (ESPN)."""
        return await self._fetch("rosters", "rosters", (), lambda _: PLAYERS_TTL)

    async def player_stats(self, season: int, week: int, season_type: int = 2) -> Result:
        return await self._fetch(
            f"pstats:{season}:{week}:{season_type}", "player_stats", (season, week, season_type), lambda _: IDLE_TTL
        )

    async def week_stats(self, season: int, week: int, season_type: int = 2) -> "WeekStats":
        """Every started game's stat lines for a week, assembled from the per-game box scores (each cached on
        its own, so a live week re-fetches only games still in progress). Raises AllProvidersFailed if a
        started game's box score can't be had, rather than silently scoring it as zeros."""
        games = (await self.scoreboard(season, week, season_type)).data
        stats = WeekStats(players={}, teams={}, complete=bool(games))
        for g in games:
            if g.status.state == "pre":
                stats.complete = False
                continue
            box = (await self.box_score(g.id)).data
            stats.players.update({p.player_id: p.stats for p in box.players})
            stats.teams.update({t.team_id: t.stats for t in box.teams})
            stats.complete = stats.complete and g.status.completed
        return stats

    async def any_live(self) -> bool:
        """Cheap check the poller uses to pick its cadence."""
        games = (await self.scoreboard()).data
        return any(g.status.state == "in" for g in games)

    async def game_window(self, lead_seconds: float = 600) -> bool:
        """Game time: a game is in progress, or one kicks off within `lead_seconds` (live scoring starts before kickoff
        so the first snap is caught)."""
        games = (await self.scoreboard()).data
        now = datetime.now(timezone.utc)
        return any(g.status.state == "in" or (g.status.state == "pre" and g.kickoff is not None
                                              and (g.kickoff - now).total_seconds() < lead_seconds) for g in games)
