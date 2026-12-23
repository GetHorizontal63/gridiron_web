-- how the regular season is built from the divisions ('auto' = division double round-robin when it fits, else league-wide)
ALTER TABLE leagues ADD COLUMN schedule_format TEXT NOT NULL DEFAULT 'auto';
-- the commissioner's playoff format (JSON, see brackets/formats.py); NULL = derived from the playoff columns above
ALTER TABLE leagues ADD COLUMN playoff_format TEXT;
-- what a bracket is for: championship, play_in, placement, consolation, or punishment (the loser advances)
ALTER TABLE brackets ADD COLUMN role TEXT NOT NULL DEFAULT 'championship';
UPDATE brackets SET role = 'play_in' WHERE kind = 'play_in';
UPDATE brackets SET role = 'consolation' WHERE key = 'gulag';
