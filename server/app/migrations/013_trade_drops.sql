-- Players a team drops as part of a trade (to make room for what it receives). The proposer names its drops with the
-- offer; every other team names its own when it accepts. They are released to waivers when the trade goes through.
CREATE TABLE trade_drops (
    trade_id  INTEGER NOT NULL REFERENCES trades(id) ON DELETE CASCADE,
    team_id   INTEGER NOT NULL REFERENCES teams(id),
    player_id INTEGER NOT NULL REFERENCES players(id),
    PRIMARY KEY (trade_id, player_id)
);
