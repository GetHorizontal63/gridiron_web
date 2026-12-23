-- Platform database (platform.db): writable app state.
-- Kept separate from data/league.db, which the browser downloads whole and is
-- therefore public; nothing sensitive (emails, password hashes) may live there.
-- legacy_owner_id / legacy_* columns point at league.db `owners` for history joins.

CREATE TABLE users (
    id            INTEGER PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,          -- stored lowercased
    display_name  TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- Only a SHA-256 of the session token is stored, so a DB leak can't be replayed.
CREATE TABLE sessions (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    expires_at TEXT NOT NULL
);
CREATE INDEX idx_sessions_user ON sessions(user_id);

CREATE TABLE leagues (
    id                  INTEGER PRIMARY KEY,
    name                TEXT NOT NULL,
    season              INTEGER NOT NULL,
    scoring_type        TEXT NOT NULL DEFAULT 'ppr',
    status              TEXT NOT NULL DEFAULT 'in_season'
                        CHECK (status IN ('setup','predraft','drafting','in_season','complete')),
    current_week        INTEGER,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (name, season)
);

CREATE TABLE divisions (
    id        INTEGER PRIMARY KEY,
    league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    name      TEXT NOT NULL,
    UNIQUE (league_id, name)
);

CREATE TABLE teams (
    id              INTEGER PRIMARY KEY,
    league_id       INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    division_id     INTEGER REFERENCES divisions(id) ON DELETE SET NULL,
    user_id         INTEGER REFERENCES users(id) ON DELETE SET NULL,   -- NULL until claimed via invite
    legacy_owner_id INTEGER,                                            -- league.db owners.owner_id
    owner_name      TEXT NOT NULL,
    name            TEXT NOT NULL,
    abbrev          TEXT NOT NULL,
    logo            TEXT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (league_id, abbrev),
    UNIQUE (league_id, legacy_owner_id)
);
-- A user manages at most one team per league.
CREATE UNIQUE INDEX idx_teams_league_user ON teams(league_id, user_id) WHERE user_id IS NOT NULL;

CREATE TABLE league_members (
    league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role      TEXT NOT NULL CHECK (role IN ('commissioner','manager')),
    joined_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (league_id, user_id)
);

-- Lineup structure. `slot` uses the names in league.db (QB, RB, WR, TE, FLEX,
-- D/ST, K, P, HC, BE, IR); `count` is how many of that slot each team has.
CREATE TABLE roster_slots (
    league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    slot      TEXT NOT NULL,
    count     INTEGER NOT NULL CHECK (count >= 0),
    position  INTEGER NOT NULL,   -- display order
    PRIMARY KEY (league_id, slot)
);

-- Same stat_category naming as league.db `rules` (e.g. 'passing.Pass TD').
CREATE TABLE scoring_rules (
    league_id     INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    stat_category TEXT NOT NULL,
    points        REAL NOT NULL,
    PRIMARY KEY (league_id, stat_category)
);

-- Single-use, expiring links. A team-bound invite claims that team; role
-- 'commissioner' also grants commissioner rights. Only the token hash is stored.
CREATE TABLE invites (
    id         INTEGER PRIMARY KEY,
    league_id  INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    team_id    INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    role       TEXT NOT NULL DEFAULT 'manager' CHECK (role IN ('commissioner','manager')),
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    expires_at TEXT NOT NULL,
    used_by    INTEGER REFERENCES users(id),
    used_at    TEXT
);

-- Commissioner actions and anything that changes league state (used from Phase 3 on).
CREATE TABLE audit_log (
    id        INTEGER PRIMARY KEY,
    league_id INTEGER REFERENCES leagues(id) ON DELETE CASCADE,
    user_id   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action    TEXT NOT NULL,
    detail    TEXT,
    at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
