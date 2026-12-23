-- Play by play (ESPN game center), so fantasy points can be placed in time: every play of every game Gridiron scored,
-- and what each play was worth to each rostered player under each league's rules. The rows for a player sum to his
-- game's points (the plays are reconciled with the box score), so a matchup's score can be rebuilt at any moment:
-- the input for win-probability charts and score-flow replays.
CREATE TABLE nfl_plays (
    game_id    TEXT NOT NULL,
    play_id    TEXT NOT NULL,
    seq        INTEGER NOT NULL,
    period     INTEGER NOT NULL,
    clock      TEXT,                    -- game clock at the snap, "12:34"
    wallclock  TEXT,                    -- when it happened (UTC)
    type       TEXT NOT NULL,
    text       TEXT NOT NULL,
    home_score INTEGER NOT NULL,
    away_score INTEGER NOT NULL,
    scoring    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (game_id, play_id)
);
CREATE INDEX nfl_plays_order ON nfl_plays (game_id, seq);

CREATE TABLE fantasy_play_points (
    league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    week      INTEGER NOT NULL,
    game_id   TEXT NOT NULL,
    play_id   TEXT NOT NULL,
    seq       INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    delta     REAL NOT NULL,             -- what this play was worth to him
    total     REAL NOT NULL,             -- his game total after it
    PRIMARY KEY (league_id, game_id, player_id, play_id)
);
CREATE INDEX fantasy_play_points_week ON fantasy_play_points (league_id, week, player_id, seq);
