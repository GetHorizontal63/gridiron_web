-- Each manager's own pre-draft board: an overall order of players (the position views are that order filtered). The
-- auto-pick uses it after the queue and before the league's default ranking.
CREATE TABLE draft_rankings (
    league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    team_id   INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    player_id INTEGER NOT NULL REFERENCES players(id),
    rank      INTEGER NOT NULL,
    PRIMARY KEY (team_id, player_id)
);
CREATE INDEX draft_rankings_team ON draft_rankings (team_id, rank);
