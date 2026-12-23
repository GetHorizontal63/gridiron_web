-- Live scoring: every rostered player's points for a week, kept current while games are on (and final once the
-- week is). The live loop writes it every few seconds; the history export and stats pages read it.
CREATE TABLE IF NOT EXISTS player_week_points (
    league_id  INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    team_id    INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    week       INTEGER NOT NULL,
    player_id  INTEGER NOT NULL,
    slot       TEXT NOT NULL,
    points     REAL NOT NULL,
    final      INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (league_id, team_id, week, player_id)
);
CREATE INDEX IF NOT EXISTS idx_pwp_week ON player_week_points(league_id, week);
