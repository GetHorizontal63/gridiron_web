-- Free agents, add/drops, waivers and trades. Rules follow the league's ESPN settings: traditional (rolling) waivers,
-- a 24-hour waiver period, claims processed on set days at set hours, a 24-hour trade review with a veto vote.

ALTER TABLE leagues ADD COLUMN waiver_hours INTEGER NOT NULL DEFAULT 24;
-- Python weekday numbers (Monday = 0). ESPN's process days here are every day except Tuesday.
ALTER TABLE leagues ADD COLUMN waiver_process_days TEXT NOT NULL DEFAULT '[0,2,3,4,5,6]';
ALTER TABLE leagues ADD COLUMN waiver_process_hour INTEGER NOT NULL DEFAULT 11;
ALTER TABLE leagues ADD COLUMN timezone TEXT NOT NULL DEFAULT 'America/New_York';
ALTER TABLE leagues ADD COLUMN trade_review_hours INTEGER NOT NULL DEFAULT 24;
ALTER TABLE leagues ADD COLUMN trade_veto_votes INTEGER NOT NULL DEFAULT 7;
ALTER TABLE leagues ADD COLUMN trade_deadline TEXT;            -- UTC ISO timestamp, NULL = no deadline set

-- Most of each position a roster may hold (a missing row means no limit).
CREATE TABLE position_limits (
    league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    position  TEXT NOT NULL,
    max_count INTEGER NOT NULL CHECK (max_count >= 0),
    PRIMARY KEY (league_id, position)
);

-- 1 = first in line for waiver claims. Rolling: a team that wins a claim drops to the back.
ALTER TABLE teams ADD COLUMN waiver_priority INTEGER;

-- A dropped player stays on waivers until the run at/after `available_at`, then becomes a free agent.
CREATE TABLE waiver_players (
    league_id    INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    player_id    INTEGER NOT NULL REFERENCES players(id),
    available_at TEXT NOT NULL,
    PRIMARY KEY (league_id, player_id)
);

CREATE TABLE waiver_claims (
    id             INTEGER PRIMARY KEY,
    league_id      INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    team_id        INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    add_player_id  INTEGER NOT NULL REFERENCES players(id),
    drop_player_id INTEGER REFERENCES players(id),
    position       INTEGER NOT NULL,                 -- this team's own ordering of its claims
    status         TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'won', 'failed', 'cancelled')),
    reason         TEXT,
    created_at     TEXT NOT NULL,
    processed_at   TEXT
);
CREATE INDEX idx_claims_pending ON waiver_claims(league_id, status);

CREATE TABLE trades (
    id                INTEGER PRIMARY KEY,
    league_id         INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    proposer_team_id  INTEGER NOT NULL REFERENCES teams(id),
    recipient_team_id INTEGER NOT NULL REFERENCES teams(id),
    status            TEXT NOT NULL DEFAULT 'proposed'
                      CHECK (status IN ('proposed', 'declined', 'cancelled', 'accepted', 'vetoed', 'executed', 'failed')),
    note              TEXT,
    reason            TEXT,                          -- why it failed / was vetoed
    proposed_at       TEXT NOT NULL,
    responded_at      TEXT,
    review_ends_at    TEXT,
    executed_at       TEXT,
    CHECK (proposer_team_id <> recipient_team_id)
);
CREATE TABLE trade_items (
    trade_id     INTEGER NOT NULL REFERENCES trades(id) ON DELETE CASCADE,
    player_id    INTEGER NOT NULL REFERENCES players(id),
    from_team_id INTEGER NOT NULL REFERENCES teams(id),
    to_team_id   INTEGER NOT NULL REFERENCES teams(id),
    PRIMARY KEY (trade_id, player_id)
);
CREATE TABLE trade_votes (
    trade_id INTEGER NOT NULL REFERENCES trades(id) ON DELETE CASCADE,
    user_id  INTEGER NOT NULL REFERENCES users(id),
    at       TEXT NOT NULL,
    PRIMARY KEY (trade_id, user_id)                  -- one veto vote per member
);

-- The league's transaction history (what the history page shows): adds, drops, waiver wins, trades, commissioner moves.
CREATE TABLE transactions (
    id        INTEGER PRIMARY KEY,
    league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    at        TEXT NOT NULL,
    kind      TEXT NOT NULL,
    team_id   INTEGER REFERENCES teams(id),
    user_id   INTEGER REFERENCES users(id),
    detail    TEXT NOT NULL
);
CREATE INDEX idx_transactions_league ON transactions(league_id, id);

-- Players' NFL status from the registry (Active, Inactive, ...), so the free-agent pool can hide people who aren't playing.
ALTER TABLE players ADD COLUMN status TEXT;
