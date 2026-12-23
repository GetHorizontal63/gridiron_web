-- One install, many leagues. `public_history` marks the league family whose seasons go into the public league.db (the
-- history the Shakuro pages download): leagues set up from that history. Any other league hosted here stays private to
-- its members. Leagues already linked to the history (a team with a legacy owner) are that family.
ALTER TABLE leagues ADD COLUMN public_history INTEGER NOT NULL DEFAULT 0;
UPDATE leagues SET public_history = 1 WHERE id IN (SELECT league_id FROM teams WHERE legacy_owner_id IS NOT NULL);

-- Site admin is now only the flag: a commissioner of some other hosted league must not rename the site or overwrite the
-- history. Commissioners of the history league keep the rights they had.
UPDATE users SET is_admin = 1 WHERE id IN (SELECT m.user_id FROM league_members m JOIN leagues l ON l.id = m.league_id
                                           WHERE m.role = 'commissioner' AND l.public_history = 1);

-- Host links: the site admin lets someone else start a league on this install. A link works once and expires; whoever
-- redeems it (a new or an existing account) may create one league, as its commissioner. Only the token's hash is stored.
CREATE TABLE host_invites (
    id          INTEGER PRIMARY KEY,
    token_hash  TEXT NOT NULL UNIQUE,
    note        TEXT,
    created_by  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    expires_at  TEXT NOT NULL,
    used_by     INTEGER REFERENCES users(id) ON DELETE SET NULL,
    used_at     TEXT,
    league_id   INTEGER REFERENCES leagues(id) ON DELETE SET NULL
);
