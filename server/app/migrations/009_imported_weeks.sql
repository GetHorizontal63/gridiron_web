-- The last week a league took from imported history (its scores and player points are ESPN's own and live in the
-- history file). Weeks after it are scored by Gridiron, which keeps every player's points for them.
ALTER TABLE leagues ADD COLUMN imported_through_week INTEGER NOT NULL DEFAULT 0;
