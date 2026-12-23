-- Trades between any number of teams. Every team in a trade is a party; the proposer is in automatically and every other
-- party has to accept before the review period starts (one decline ends it). trades.recipient_team_id stays for older
-- readers and holds the first other party.
CREATE TABLE trade_parties (
    trade_id     INTEGER NOT NULL REFERENCES trades(id) ON DELETE CASCADE,
    team_id      INTEGER NOT NULL REFERENCES teams(id),
    response     TEXT NOT NULL DEFAULT 'pending' CHECK (response IN ('proposer', 'pending', 'accepted', 'declined')),
    responded_at TEXT,
    PRIMARY KEY (trade_id, team_id)
);
CREATE INDEX idx_trade_parties_team ON trade_parties(team_id);

INSERT INTO trade_parties (trade_id, team_id, response, responded_at)
    SELECT id, proposer_team_id, 'proposer', proposed_at FROM trades;
INSERT INTO trade_parties (trade_id, team_id, response, responded_at)
    SELECT id, recipient_team_id,
           CASE status WHEN 'proposed' THEN 'pending' WHEN 'cancelled' THEN 'pending' WHEN 'declined' THEN 'declined' ELSE 'accepted' END,
           responded_at FROM trades;
