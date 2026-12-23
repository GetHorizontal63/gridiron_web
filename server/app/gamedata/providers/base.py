"""Provider contract. A provider raises NotSupported for data it can't supply,
which tells the service to try the next provider instead of failing."""

from __future__ import annotations

from typing import Protocol

from ..models import BoxScore, Game, Injury, Player, PlayerGameStats, SeasonState, Team


class NotSupported(Exception):
    """This provider cannot supply the requested data."""


class ProviderError(Exception):
    """The provider failed (network, bad payload, rate limit)."""


class GameDataProvider(Protocol):
    name: str

    async def season_state(self) -> SeasonState: ...
    async def teams(self) -> list[Team]: ...
    async def scoreboard(self, season: int | None, week: int | None, season_type: int = 2) -> list[Game]: ...
    async def box_score(self, game_id: str) -> BoxScore: ...
    async def injuries(self) -> list[Injury]: ...
    async def players(self) -> list[Player]: ...
    # optional: every NFL team's current roster (the authority for a player's team and position)
    async def rosters(self) -> list[Player]: ...
    async def player_stats(self, season: int, week: int, season_type: int = 2) -> list[PlayerGameStats]: ...
