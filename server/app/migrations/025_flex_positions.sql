-- which positions a league's FLEX slots take (commissioner setting; comma-separated, in SLOT_ORDER)
ALTER TABLE leagues ADD COLUMN flex_positions TEXT NOT NULL DEFAULT 'RB,WR,TE';
