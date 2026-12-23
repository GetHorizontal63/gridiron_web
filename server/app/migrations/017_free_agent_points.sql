-- Every free agent's points, week by week: each player at a lineup position who is on no team in the league that week
-- and played (or, for a D/ST or head coach, whose team played). Live scoring keeps the current week current; with
-- player_week_points (the rostered players) it is every player's week, so history, the stat finder and the waiver
-- wire can rank the whole player pool, not only the players someone owned.
CREATE TABLE IF NOT EXISTS free_agent_week_points (
    league_id  INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    week       INTEGER NOT NULL,
    player_id  INTEGER NOT NULL,
    points     REAL NOT NULL,
    opp        TEXT,                -- the NFL team faced that week (ESPN abbreviation)
    final      INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (league_id, week, player_id)
);
