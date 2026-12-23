-- Scoring rules become versioned: each row says "from effective_week onward, this category is worth
-- `points`". Rules for week W = for each category, the row with the greatest effective_week <= W.
-- leagues.locked_week is the last week that has started; rule edits may only take effect after it,
-- so already-played weeks are never silently re-scored.

ALTER TABLE leagues ADD COLUMN locked_week INTEGER NOT NULL DEFAULT 0;

CREATE TABLE scoring_rules_v2 (
    league_id      INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    stat_category  TEXT NOT NULL,
    effective_week INTEGER NOT NULL DEFAULT 1 CHECK (effective_week BETWEEN 1 AND 22),
    points         REAL NOT NULL,
    PRIMARY KEY (league_id, stat_category, effective_week)
);
INSERT INTO scoring_rules_v2 (league_id, stat_category, effective_week, points)
    SELECT league_id, stat_category, 1, points FROM scoring_rules;
DROP TABLE scoring_rules;
ALTER TABLE scoring_rules_v2 RENAME TO scoring_rules;
