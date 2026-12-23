-- The draft: a snake draft (the league's ESPN setting) with a per-pick clock, per-team queues, and auto-picks.
--
-- All picks for the whole draft are created up front (draft_picks) when the order is set, so the board always
-- shows every slot; a pick is "made" once player_id is filled in. Changing the order or rounds is only possible
-- while the draft is still in 'setup'.

CREATE TABLE drafts (
    id               INTEGER PRIMARY KEY,
    league_id        INTEGER NOT NULL UNIQUE REFERENCES leagues(id) ON DELETE CASCADE,
    status           TEXT NOT NULL DEFAULT 'setup' CHECK (status IN ('setup', 'live', 'paused', 'complete')),
    rounds           INTEGER NOT NULL,
    seconds_per_pick INTEGER NOT NULL DEFAULT 60,
    order_json       TEXT NOT NULL,                 -- team ids in round-1 order
    scheduled_at     TEXT,                          -- when it is meant to start (informational)
    started_at       TEXT,
    completed_at     TEXT,
    current_pick     INTEGER NOT NULL DEFAULT 1,    -- pick number now on the clock
    pick_deadline    TEXT,                          -- UTC; when the clock runs out (live only)
    paused_remaining REAL                           -- seconds left on the clock when paused
);

CREATE TABLE draft_picks (
    draft_id   INTEGER NOT NULL REFERENCES drafts(id) ON DELETE CASCADE,
    pick_no    INTEGER NOT NULL,
    round      INTEGER NOT NULL,
    team_id    INTEGER NOT NULL REFERENCES teams(id),
    player_id  INTEGER REFERENCES players(id),
    picked_at  TEXT,
    auto       INTEGER NOT NULL DEFAULT 0,          -- 1 = the clock ran out (or the queue) picked for the team
    by_user_id INTEGER REFERENCES users(id),
    PRIMARY KEY (draft_id, pick_no)
);
CREATE UNIQUE INDEX idx_draft_pick_player ON draft_picks(draft_id, player_id) WHERE player_id IS NOT NULL;

CREATE TABLE draft_queue (
    draft_id  INTEGER NOT NULL REFERENCES drafts(id) ON DELETE CASCADE,
    team_id   INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    player_id INTEGER NOT NULL REFERENCES players(id),
    position  INTEGER NOT NULL,
    PRIMARY KEY (draft_id, team_id, player_id)
);

-- How good each player is expected to be, used for the auto-pick and for sorting the available list. Built from last
-- season's fantasy points (there is no projection feed), so unproven players sort last.
CREATE TABLE draft_ranks (
    draft_id  INTEGER NOT NULL REFERENCES drafts(id) ON DELETE CASCADE,
    player_id INTEGER NOT NULL REFERENCES players(id),
    score     REAL NOT NULL,
    PRIMARY KEY (draft_id, player_id)
);
