-- A public popularity / draft-position rank for each player (from the NFL player registry). The draft ranks by it when
-- the league has no last season of its own to rank from.
ALTER TABLE players ADD COLUMN adp_rank INTEGER;
