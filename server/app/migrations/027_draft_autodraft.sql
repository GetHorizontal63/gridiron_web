-- Autodraft: a team that turns it on is picked for the moment it comes on the clock (its queue first, then the best player
-- who fits, the same choice as when the clock runs out). Its owner or the commissioner turns it on or off at any time.
CREATE TABLE draft_autodraft (
    draft_id INTEGER NOT NULL REFERENCES drafts(id) ON DELETE CASCADE,
    team_id  INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    PRIMARY KEY (draft_id, team_id)
);
