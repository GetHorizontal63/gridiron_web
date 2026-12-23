-- Notifications for a person (trade offers and answers, trades going through or failing, waiver results...). The site
-- polls a small unread count every few seconds and loads the list when it is opened. read_at NULL = not seen yet.
CREATE TABLE notifications (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    league_id  INTEGER REFERENCES leagues(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,                 -- trade_offer, trade_accepted, trade_declined, waiver_won, ...
    title      TEXT NOT NULL,
    body       TEXT,
    link       TEXT,                          -- site path to open, e.g. /pages/members/trades.html?league=1
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    read_at    TEXT
);
CREATE INDEX idx_notifications_user ON notifications(user_id, read_at, id);
