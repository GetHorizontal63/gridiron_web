-- Head-to-head matchups (the schedule) and how many teams reach each stage of the playoffs.
--
-- Scores are NULL until a week is finalized; live scores for the current week are computed on request from
-- lineups + game data. Weeks 1-2 of 2026 are seeded with ESPN's own recorded scores.

CREATE TABLE matchups (
    id           INTEGER PRIMARY KEY,
    league_id    INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    week         INTEGER NOT NULL,
    phase        TEXT NOT NULL DEFAULT 'regular' CHECK (phase IN ('regular', 'playoff')),
    home_team_id INTEGER NOT NULL REFERENCES teams(id),
    away_team_id INTEGER NOT NULL REFERENCES teams(id),
    home_score   REAL,
    away_score   REAL,
    CHECK (home_team_id <> away_team_id),
    UNIQUE (league_id, week, home_team_id),
    UNIQUE (league_id, week, away_team_id)
);
CREATE INDEX idx_matchups_week ON matchups(league_id, week);

ALTER TABLE leagues ADD COLUMN regular_season_weeks INTEGER NOT NULL DEFAULT 14;
-- Per division: this many teams go straight to the championship bracket, the next N play a play-in game,
-- everyone else drops to the Gulag (elimination) bracket.
ALTER TABLE leagues ADD COLUMN playoff_auto_per_division INTEGER NOT NULL DEFAULT 2;
ALTER TABLE leagues ADD COLUMN playoff_playin_per_division INTEGER NOT NULL DEFAULT 4;
-- 'none' | 'legacy+generated' | 'generated' | 'imported': tells the UI whether the schedule is the real one.
-- How teams level on record are ordered:
--   h2h_diff_pf  head-to-head among the tied teams, then point differential, then points for (the league's rule)
--   h2h_pf_diff  head-to-head, then points for, then point differential (used in 2019)
--   diff_pf      no head-to-head: point differential, then points for
ALTER TABLE leagues ADD COLUMN tiebreak TEXT NOT NULL DEFAULT 'h2h_diff_pf'
    CHECK (tiebreak IN ('h2h_diff_pf', 'h2h_pf_diff', 'diff_pf'));
ALTER TABLE leagues ADD COLUMN schedule_source TEXT NOT NULL DEFAULT 'none';
