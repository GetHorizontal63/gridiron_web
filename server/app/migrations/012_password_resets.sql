-- Password reset links. Gridiron sends no email, so the commissioner makes a one-time link and passes it on (like an
-- invite). Only a SHA-256 of the token is stored; a link works once, expires, and making a new one cancels the old.
CREATE TABLE password_resets (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    league_id   INTEGER REFERENCES leagues(id) ON DELETE SET NULL,
    token_hash  TEXT NOT NULL UNIQUE,
    created_by  INTEGER REFERENCES users(id),
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    expires_at  TEXT NOT NULL,
    used_at     TEXT
);
CREATE INDEX idx_password_resets_user ON password_resets(user_id);
