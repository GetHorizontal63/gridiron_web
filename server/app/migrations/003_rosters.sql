-- Players, rosters and lineups.
--
-- players.id is the ESPN player id, the same id league.db and the game-data API use. D/ST and head coaches
-- are "players" with negative ids: -(16000 + espn team id) and -(14000 + espn team id).
--
-- roster_entries is each team's CURRENT roster and current lineup slot (a player is on at most one team
-- per league). lineup_history freezes what each team started in a finished week, so later roster moves or
-- rule changes never rewrite a past score.

CREATE TABLE players (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    position      TEXT,            -- QB RB WR TE K P D/ST HC; NULL when the source data has none
    nfl_team      TEXT,            -- ESPN abbreviation (WSH, not WAS)
    injury_status TEXT,            -- ACTIVE, QUESTIONABLE, DOUBTFUL, OUT, IR ...
    updated_at    TEXT
);
CREATE INDEX idx_players_position ON players(position);

CREATE TABLE roster_entries (
    league_id    INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    team_id      INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    player_id    INTEGER NOT NULL REFERENCES players(id),
    slot         TEXT NOT NULL,    -- QB RB WR TE FLEX D/ST K P HC BE IR
    acquired_via TEXT NOT NULL DEFAULT 'seed',
    acquired_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (league_id, player_id)
);
CREATE INDEX idx_roster_team ON roster_entries(team_id);

CREATE TABLE lineup_history (
    league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    team_id   INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    week      INTEGER NOT NULL,
    player_id INTEGER NOT NULL REFERENCES players(id),
    slot      TEXT NOT NULL,
    PRIMARY KEY (league_id, team_id, week, player_id)
);

-- Weeks before or at finalized_week have a frozen lineup_history. current_week is the first week not yet
-- finalized (the one whose lineups are live); locked_week (from migration 002) is the last week that started.
ALTER TABLE leagues ADD COLUMN finalized_week INTEGER NOT NULL DEFAULT 0;
