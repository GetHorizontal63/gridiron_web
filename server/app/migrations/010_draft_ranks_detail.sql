-- Draft rankings carry the numbers the draft room shows: last season's points and games, and the player's rank overall
-- (by value over a replacement-level starter at his position) and within his position.
ALTER TABLE draft_ranks ADD COLUMN points REAL;
ALTER TABLE draft_ranks ADD COLUMN games INTEGER;
ALTER TABLE draft_ranks ADD COLUMN overall_rank INTEGER;
ALTER TABLE draft_ranks ADD COLUMN pos_rank INTEGER;
