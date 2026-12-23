-- Live scoring is recorded every tick (every 15 seconds while games are on): each matchup's totals when they change,
-- so a week's scoring can be replayed (score flow) after the fact.
CREATE TABLE live_score_log (
    league_id   INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    week        INTEGER NOT NULL,
    matchup_id  INTEGER NOT NULL,
    recorded_at TEXT NOT NULL,
    home_score  REAL,
    away_score  REAL,
    PRIMARY KEY (matchup_id, recorded_at)
);
CREATE INDEX live_score_log_week ON live_score_log (league_id, week, recorded_at);

-- A league's own imported history (ESPN or Sleeper) lives in data/leagues/<history_key>/; the key carries over when a
-- season rolls over. Each team's owner in that history (history_owner_id), kept apart from legacy_owner_id, which
-- belongs to the server-wide history.
ALTER TABLE leagues ADD COLUMN history_key INTEGER;
ALTER TABLE teams ADD COLUMN history_owner_id INTEGER;
