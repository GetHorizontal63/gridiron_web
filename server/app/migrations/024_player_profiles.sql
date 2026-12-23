-- The player modal (the same one as the website's roster pages) needs every game a player played: which team he was
-- on, the game, its opponent and score. Stat history now keeps them; weeks stored before this are read again (detail).
ALTER TABLE stat_history ADD COLUMN team TEXT;
ALTER TABLE stat_history ADD COLUMN game_id TEXT;
ALTER TABLE stat_history_weeks ADD COLUMN detail INTEGER NOT NULL DEFAULT 0;
CREATE TABLE stat_history_games (
    game_id    TEXT PRIMARY KEY,
    season     INTEGER NOT NULL,
    week       INTEGER NOT NULL,
    kickoff    TEXT,
    home       TEXT NOT NULL,
    away       TEXT NOT NULL,
    home_score INTEGER,
    away_score INTEGER
);
CREATE INDEX stat_history_ref ON stat_history (kind, ref);
-- a player's bio (ESPN's athlete page), fetched the first time someone opens him
CREATE TABLE player_bio (
    player_id  INTEGER PRIMARY KEY,
    bio        TEXT NOT NULL,          -- JSON: birth_date, height (inches), weight, college, draft_year/round/pick, rookie_season
    fetched_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
