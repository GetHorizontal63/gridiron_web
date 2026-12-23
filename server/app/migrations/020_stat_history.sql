-- NFL stat lines from past seasons (ESPN's box scores, 2011 on), so the draft can show what every player scored each
-- season under this league's own rules. One row per player (kind 'p', ESPN athlete id) or team (kind 't', ESPN team id,
-- for D/ST and head coaches) per regular-season week. stats = the same JSON stat line the live scoring reads.
CREATE TABLE stat_history (
    season  INTEGER NOT NULL,
    week    INTEGER NOT NULL,
    kind    TEXT NOT NULL CHECK (kind IN ('p', 't')),
    ref     TEXT NOT NULL,
    stats   TEXT NOT NULL,
    PRIMARY KEY (season, week, kind, ref)
);
-- the weeks already fetched (a week with no games, e.g. week 18 before 2021, is recorded with games = 0)
CREATE TABLE stat_history_weeks (
    season     INTEGER NOT NULL,
    week       INTEGER NOT NULL,
    games      INTEGER NOT NULL,
    fetched_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (season, week)
);
-- each league's per-season totals for every player, under its own rules, built from stat_history (rebuilt when the
-- history grows or the rules change): the draft room and the player cards read these
CREATE TABLE player_season_points (
    league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    player_id INTEGER NOT NULL,
    season    INTEGER NOT NULL,
    games     INTEGER NOT NULL,
    points    REAL NOT NULL,
    PRIMARY KEY (league_id, player_id, season)
);
CREATE TABLE player_season_points_built (
    league_id INTEGER PRIMARY KEY REFERENCES leagues(id) ON DELETE CASCADE,
    signature TEXT NOT NULL
);
