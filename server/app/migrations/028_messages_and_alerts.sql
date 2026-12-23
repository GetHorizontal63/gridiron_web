-- Private messages between two members of a league (one thread per pair), and a record of the scheduled alerts
-- (score updates) already sent, so a restart or a second tick never sends the same one twice.

CREATE TABLE direct_messages (
    id         INTEGER PRIMARY KEY,
    league_id  INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    from_user  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    to_user    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    read_at    TEXT
);
CREATE INDEX idx_dm_pair ON direct_messages(league_id, from_user, to_user, id);
CREATE INDEX idx_dm_unread ON direct_messages(to_user, league_id, read_at);

CREATE TABLE alert_runs (
    league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    key       TEXT NOT NULL,               -- e.g. scores:2026-10-04T13:00
    sent_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (league_id, key)
);

-- Pictures, GIFs and short videos sent in chat or private messages. The file lives under <data>/media/ with a random,
-- unguessable name (the link is the permission, so <img>/<video> work in the phone app without a header).
CREATE TABLE media (
    id         INTEGER PRIMARY KEY,
    league_id  INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('image', 'gif', 'video')),
    file       TEXT NOT NULL UNIQUE,         -- e.g. 3f9c...e1.mp4
    bytes      INTEGER NOT NULL,
    width      INTEGER,
    height     INTEGER,
    seconds    REAL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
ALTER TABLE direct_messages ADD COLUMN media_id INTEGER REFERENCES media(id) ON DELETE SET NULL;
ALTER TABLE chat_messages ADD COLUMN media_id INTEGER REFERENCES media(id) ON DELETE SET NULL;
