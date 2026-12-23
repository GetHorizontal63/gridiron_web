-- Every team's final score for every finished week (regular season and playoff weeks alike). Matchup results
-- and bracket games are both derived from this, so a playoff round spanning two weeks just sums two rows.
CREATE TABLE team_week_scores (
    league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    team_id   INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    week      INTEGER NOT NULL,
    score     REAL NOT NULL,
    PRIMARY KEY (league_id, team_id, week)
);

-- A bracket is a named group of playoff games (a play-in round, a championship bracket, a consolation bracket).
CREATE TABLE brackets (
    id        INTEGER PRIMARY KEY,
    league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    key       TEXT NOT NULL,
    name      TEXT NOT NULL,
    kind      TEXT NOT NULL CHECK (kind IN ('single_elim', 'double_elim', 'play_in', 'custom')),
    position  INTEGER NOT NULL DEFAULT 0,
    UNIQUE (league_id, key)
);

-- One playoff game. `a_source`/`b_source` say where each entrant comes from (JSON): a fixed team, a division
-- or overall rank, the winner or loser of another game, or a bye. `weeks` (JSON list) are the weeks it spans;
-- both teams' scores over those weeks are added together, so a two-week final is just weeks [17, 18].
-- The a_/b_/winner columns are the resolved state and are recomputed whenever anything changes.
CREATE TABLE bracket_games (
    id                INTEGER PRIMARY KEY,
    league_id         INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    bracket_id        INTEGER NOT NULL REFERENCES brackets(id) ON DELETE CASCADE,
    key               TEXT NOT NULL,
    round             INTEGER NOT NULL,
    round_name        TEXT NOT NULL,
    slot              INTEGER NOT NULL,
    weeks             TEXT NOT NULL,
    a_source          TEXT NOT NULL,
    b_source          TEXT NOT NULL,
    only_if           TEXT,                      -- e.g. a grand-final reset that only happens if side b won
    a_team_id         INTEGER REFERENCES teams(id),
    b_team_id         INTEGER REFERENCES teams(id),
    a_is_bye          INTEGER NOT NULL DEFAULT 0,
    b_is_bye          INTEGER NOT NULL DEFAULT 0,
    a_score           REAL,
    b_score           REAL,
    winner_team_id    INTEGER REFERENCES teams(id),
    loser_team_id     INTEGER REFERENCES teams(id),
    status            TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ready', 'final', 'bye', 'void')),
    manual_winner_id  INTEGER REFERENCES teams(id),   -- commissioner override
    UNIQUE (league_id, key)
);
CREATE INDEX idx_bracket_games_bracket ON bracket_games(bracket_id);
