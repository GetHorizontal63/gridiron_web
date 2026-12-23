-- Site settings (the league's name and logo on every page) and the site admin: whoever set the install up. Existing
-- commissioners become admins so an install made before this keeps working.
CREATE TABLE site_settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0;
UPDATE users SET is_admin = 1 WHERE id IN (SELECT user_id FROM league_members WHERE role = 'commissioner');
