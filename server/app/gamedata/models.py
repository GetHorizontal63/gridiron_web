"""Provider-neutral NFL game data models.

Every provider (ESPN, Sleeper, ...) maps its payloads into these shapes so the
rest of the app never sees a vendor format. IDs are ESPN IDs (the same
namespace as league.db `nfl_games.game_id` and `players.source_id`).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

GameState = Literal["pre", "in", "post"]


class Team(BaseModel):
    id: str
    abbr: str
    name: str
    display_name: str
    color: str | None = None
    logo: str | None = None


class GameStatus(BaseModel):
    state: GameState
    completed: bool
    detail: str  # e.g. "Q3 4:12", "Final", "Thu, September 24th at 8:15 PM EDT"
    period: int = 0
    clock: str | None = None


class TeamScore(BaseModel):
    team: Team
    score: int | None = None
    record: str | None = None
    winner: bool | None = None


class Game(BaseModel):
    id: str
    season: int
    season_type: int  # 1 pre, 2 regular, 3 post
    week: int
    kickoff: datetime
    status: GameStatus
    home: TeamScore
    away: TeamScore
    venue: str | None = None
    broadcast: str | None = None
    possession_team_id: str | None = None
    red_zone: bool = False             # the team with the ball is inside the opponent's 20
    source: str = "espn"


class ScoringPlay(BaseModel):
    id: str
    type: str
    text: str
    period: int
    clock: str | None = None
    team_id: str | None = None
    home_score: int
    away_score: int


class PlayerGameStats(BaseModel):
    """One player's real stat line for one game (raw counting stats, not fantasy points).

    `stats` keys follow Sleeper's naming so lines from different providers are
    interchangeable: pass_cmp, pass_att, pass_yd, pass_td, pass_int, pass_sack,
    rush_att, rush_yd, rush_td, rec_tgt, rec, rec_yd, rec_td, fum, fum_lost,
    fgm, fga, fg_long, xpm, xpa, punts, punt_yd, tkl, tkl_solo, sack, int,
    pass_def, ff, fum_rec, def_td, kr_yd, pr_yd, ...
    """

    player_id: str
    name: str
    position: str | None = None
    team_abbr: str | None = None
    stats: dict[str, float] = Field(default_factory=dict)


class TeamGameStats(BaseModel):
    """A team's game: defense/special-teams counts (for D/ST scoring) and the result (for coach scoring)."""

    team_id: str = ""
    team_abbr: str
    points: int | None = None
    stats: dict[str, float] = Field(default_factory=dict)


class BoxScore(BaseModel):
    game: Game
    players: list[PlayerGameStats] = Field(default_factory=list)
    teams: list[TeamGameStats] = Field(default_factory=list)
    scoring_plays: list[ScoringPlay] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)  # play text we could not attribute to a player
    updated_at: datetime | None = None
    # play by play (gamedata/timeline.py): each play's id, quarter, clock, wall clock, score, and what it added to each
    # player's line and each team's defense line after it; reconciled so the plays sum to the box score
    timeline: list[dict] = Field(default_factory=list)


class Injury(BaseModel):
    player_id: str
    name: str
    position: str | None = None
    team_abbr: str | None = None
    status: str  # Out, Doubtful, Questionable, IR, ...
    detail: str | None = None
    updated_at: datetime | None = None


class Player(BaseModel):
    id: str  # ESPN id
    sleeper_id: str | None = None
    name: str
    position: str | None = None
    team_abbr: str | None = None
    status: str | None = None
    injury_status: str | None = None
    rank: int | None = None  # registry's draft-popularity rank (lower = taken earlier), when it has one


class SeasonState(BaseModel):
    season: int
    season_type: int
    week: int
    source: str = "espn"
