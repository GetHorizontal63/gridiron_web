-- Shakuro Style's league history schema (the league.db the website reads), taken from the published league

-- history database. The exporter applies it to every build, so a league with no imported history (or an older

-- history file) still gets every table the pages query.



CREATE TABLE IF NOT EXISTS accolades (
    accolade_id INTEGER PRIMARY KEY,
    season      INTEGER NOT NULL REFERENCES seasons(season),
    award       TEXT NOT NULL,
    owner_id    INTEGER REFERENCES owners(owner_id)
);

CREATE TABLE IF NOT EXISTS bracket_history (
        season        INTEGER NOT NULL REFERENCES seasons(season),
        bracket_id    INTEGER NOT NULL REFERENCES playoff_brackets(bracket_id),
        round_number  INTEGER NOT NULL,
        slot_in_round INTEGER NOT NULL,
        game_id       INTEGER REFERENCES matchups(game_id),
        note          TEXT,
        PRIMARY KEY (bracket_id, round_number, slot_in_round)
    );

CREATE TABLE IF NOT EXISTS dci_corps (
    corps_id       INTEGER PRIMARY KEY,
    name           TEXT NOT NULL,
    abbreviation   TEXT,
    class          TEXT,   -- 'World_Class' | 'Open_Class'
    seasons_marched INTEGER
);

CREATE TABLE IF NOT EXISTS dci_corps_members (
    corps_id INTEGER NOT NULL REFERENCES dci_corps(corps_id),
    owner_id INTEGER NOT NULL REFERENCES owners(owner_id),
    PRIMARY KEY (corps_id, owner_id)
);

CREATE TABLE IF NOT EXISTS division_members (
    division_id INTEGER NOT NULL REFERENCES divisions(division_id),
    owner_id    INTEGER NOT NULL REFERENCES owners(owner_id),
    PRIMARY KEY (division_id, owner_id)
);

CREATE TABLE IF NOT EXISTS divisions (
    division_id   INTEGER PRIMARY KEY,
    season        INTEGER NOT NULL REFERENCES seasons(season),
    division_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fantasy_roster_players (
    roster_id      INTEGER NOT NULL REFERENCES fantasy_rosters(roster_id),
    player_id      INTEGER NOT NULL REFERENCES players(player_id),
    slot_position  TEXT,
    actual_points  REAL,
    projected_points REAL,
    injury_status  TEXT, pro_team TEXT,
    PRIMARY KEY (roster_id, player_id, slot_position)
);

CREATE TABLE IF NOT EXISTS fantasy_rosters (
    roster_id    INTEGER PRIMARY KEY,
    season       INTEGER NOT NULL,
    week         INTEGER NOT NULL,
    team_id      INTEGER NOT NULL,   -- source's per-season team id
    owner_id     INTEGER REFERENCES owners(owner_id),
    team_name    TEXT,
    scoring_type TEXT,
    extracted_at TEXT
);

CREATE TABLE IF NOT EXISTS final_placements (
    season   INTEGER NOT NULL REFERENCES seasons(season),
    place    INTEGER NOT NULL,
    owner_id INTEGER REFERENCES owners(owner_id),
    note     TEXT,
    PRIMARY KEY (season, place)
);

CREATE TABLE IF NOT EXISTS matchup_team_stats (
    game_id                               INTEGER NOT NULL REFERENCES matchups(game_id),
    owner_id                              INTEGER NOT NULL REFERENCES owners(owner_id),
    opponent_owner_id                     INTEGER NOT NULL REFERENCES owners(owner_id),
    team_score                            REAL,
    opponent_score                        REAL,
    score_diff                            REAL,
    bench_score                           REAL,
    opponent_bench_score                  REAL,
    bench_score_diff                      REAL,
    score_rank_on_week                    INTEGER,
    opponent_score_rank_on_week           INTEGER,
    division_score_rank_on_week           INTEGER,
    opponent_division_score_rank_on_week  INTEGER,
    PRIMARY KEY (game_id, owner_id)
);

-- Gridiron only: weeks being played right now (their scores are running totals, not results)
CREATE TABLE IF NOT EXISTS live_weeks (
    season INTEGER NOT NULL,
    week   INTEGER NOT NULL,
    PRIMARY KEY (season, week)
);

CREATE TABLE IF NOT EXISTS matchups (
    game_id       INTEGER PRIMARY KEY,
    season        INTEGER NOT NULL REFERENCES seasons(season),
    week          INTEGER NOT NULL,
    league_week   INTEGER,
    season_period TEXT
);

CREATE TABLE IF NOT EXISTS nfl_games (
    game_id     TEXT PRIMARY KEY,           -- ESPN event id
    season      INTEGER NOT NULL,
    week        INTEGER NOT NULL,
    kickoff     TEXT,                       -- UTC, ISO 8601
    status      TEXT,                       -- STATUS_FINAL, STATUS_SCHEDULED, STATUS_IN_PROGRESS, ...
    completed   INTEGER NOT NULL DEFAULT 0,
    home_team   TEXT NOT NULL,
    away_team   TEXT NOT NULL,
    home_score  INTEGER,                    -- NULL until the game has been played
    away_score  INTEGER
);

-- every player's points week by week, rostered or not (the free agents are the ones on no roster that week)
CREATE TABLE IF NOT EXISTS player_week_points (
    season    INTEGER NOT NULL,
    week      INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    points    REAL,
    projected REAL,
    opp       TEXT,                         -- the NFL team faced that week
    PRIMARY KEY (season, week, player_id)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS owners (
    owner_id     INTEGER PRIMARY KEY,
    display_name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS players (
    player_id    INTEGER PRIMARY KEY,  -- espnId
    source_id    TEXT,                 -- player_ids.json's own "id", if distinct
    name         TEXT NOT NULL,
    position     TEXT,
    pro_team     TEXT,
    statmuse_id  TEXT,
    pff_id       TEXT
);

CREATE TABLE IF NOT EXISTS playoff_bracket_advancement (
        season INTEGER NOT NULL REFERENCES seasons(season),
        from_bracket_id INTEGER NOT NULL REFERENCES playoff_brackets(bracket_id),
        result TEXT NOT NULL CHECK (result IN ('winner', 'loser')),
        to_bracket_id INTEGER NOT NULL REFERENCES playoff_brackets(bracket_id),
        PRIMARY KEY (from_bracket_id, result)
    );

CREATE TABLE IF NOT EXISTS playoff_brackets (
        bracket_id INTEGER PRIMARY KEY,
        season INTEGER NOT NULL REFERENCES seasons(season),
        bracket_name TEXT NOT NULL,
        bracket_type TEXT NOT NULL
    );

CREATE TABLE IF NOT EXISTS playoff_division_slots (
        season INTEGER NOT NULL REFERENCES seasons(season),
        division_id INTEGER NOT NULL REFERENCES divisions(division_id),
        auto_slots INTEGER NOT NULL DEFAULT 0,
        playin_slots INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (season, division_id)
    );

CREATE TABLE IF NOT EXISTS playoff_qualifiers (
        season INTEGER NOT NULL REFERENCES seasons(season),
        owner_id INTEGER NOT NULL REFERENCES owners(owner_id),
        seed INTEGER,
        qualification_reason TEXT NOT NULL,
        qualification_week INTEGER,
        source TEXT, bracket_id INTEGER REFERENCES playoff_brackets(bracket_id),
        PRIMARY KEY (season, owner_id)
    );

CREATE TABLE IF NOT EXISTS playoff_rule_criteria (
        season INTEGER NOT NULL REFERENCES playoff_rules(season),
        criterion_order INTEGER NOT NULL,
        criterion_type TEXT NOT NULL,
        criterion_value TEXT,
        description TEXT,
        PRIMARY KEY (season, criterion_order)
    );

CREATE TABLE IF NOT EXISTS playoff_rules (
        season INTEGER PRIMARY KEY REFERENCES seasons(season),
        playoff_team_count INTEGER NOT NULL,
        qualification_method TEXT NOT NULL,
        regular_season_end_week INTEGER,
        notes TEXT
    , tiebreak TEXT);

CREATE TABLE IF NOT EXISTS roster_rules (
    season      INTEGER PRIMARY KEY REFERENCES seasons(season),
    qb          INTEGER,
    rb          INTEGER,
    wr          INTEGER,
    te          INTEGER,
    flex        INTEGER,
    dst         INTEGER,
    k           INTEGER,
    p           INTEGER,
    hc          INTEGER,
    bench       INTEGER,
    ir          INTEGER,
    total_slots INTEGER
);

CREATE TABLE IF NOT EXISTS rules (
    season        INTEGER NOT NULL REFERENCES seasons(season),
    stat_category TEXT NOT NULL,   -- e.g. 'passingYards', 'reception', 'passingTD'
    points        REAL NOT NULL,
    PRIMARY KEY (season, stat_category)
);

CREATE TABLE IF NOT EXISTS seasons (
    season       INTEGER PRIMARY KEY,
    num_teams    INTEGER,
    scoring_type TEXT
);

CREATE TABLE IF NOT EXISTS "transaction_items"(
  transaction_id TEXT,
  seq INT,
  item_type TEXT,
  player_id INT,
  from_team_id INT,
  to_team_id INT,
  from_owner_id INT,
  to_owner_id INT,
  from_slot INT,
  to_slot INT,
  is_keeper INT,
  overall_pick INT
);

CREATE TABLE IF NOT EXISTS transaction_move_players (
    move_id         INTEGER NOT NULL REFERENCES transaction_moves(move_id),
    player_id       INTEGER NOT NULL,
    direction       TEXT NOT NULL,             -- IN or OUT
    ros_points      REAL,
    started_points  REAL,
    weeks_started   INTEGER,
    PRIMARY KEY (move_id, player_id, direction)
);

CREATE TABLE IF NOT EXISTS transaction_moves (
    move_id         INTEGER PRIMARY KEY,
    transaction_id  TEXT NOT NULL REFERENCES transactions(transaction_id),
    kind            TEXT NOT NULL,             -- PICKUP, TRADE, DROP
    season          INTEGER NOT NULL,
    scoring_period  INTEGER,
    effective_week  INTEGER,                   -- first week the move shows up on the roster
    occurred_at     TEXT,
    owner_id        INTEGER REFERENCES owners(owner_id),
    counterparty_owner_id INTEGER REFERENCES owners(owner_id),   -- trades only
    weeks_counted   INTEGER,                   -- regular-season weeks left after the move
    pts_in          REAL,                      -- rest-of-season points, players coming in
    pts_out         REAL,                      -- ... players going out
    started_in      REAL,                      -- points while in a starting lineup
    started_out     REAL,
    net_total       REAL,                      -- in - out (drops: -(points the dropped player scored))
    net_started     REAL,
    percentile      REAL,                      -- among same-kind moves in completed seasons
    grade           TEXT,                      -- A-F; NULL while the season is in progress
    provisional     INTEGER,
    evidence        TEXT                       -- trades: 'espn' (processed record) or 'rosters' (confirmed from weekly rosters)
, real_wins INTEGER, real_losses INTEGER, real_ties INTEGER, real_pd REAL, alt_wins INTEGER, alt_losses INTEGER, alt_ties INTEGER, alt_pd REAL);

CREATE TABLE IF NOT EXISTS "transactions"(
  transaction_id TEXT,
  season INT,
  scoring_period INT,
  type TEXT,
  status TEXT,
  team_id INT,
  owner_id INT,
  processed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_accolades_owner ON accolades(owner_id);

CREATE INDEX IF NOT EXISTS idx_fantasy_roster_players_player ON fantasy_roster_players(player_id);

CREATE INDEX IF NOT EXISTS idx_final_placements_owner ON final_placements(owner_id);

CREATE INDEX IF NOT EXISTS idx_matchup_team_stats_owner ON matchup_team_stats(owner_id);

CREATE INDEX IF NOT EXISTS idx_public_tx_items_tx ON transaction_items(transaction_id);

CREATE INDEX IF NOT EXISTS idx_public_tx_season ON transactions(season);

CREATE INDEX IF NOT EXISTS ix_nfl_games_week ON nfl_games(season, week);

CREATE INDEX IF NOT EXISTS ix_transaction_moves_owner ON transaction_moves(owner_id);

CREATE INDEX IF NOT EXISTS ix_transaction_moves_season_kind ON transaction_moves(season, kind);

CREATE UNIQUE INDEX IF NOT EXISTS uq_divisions_season_name ON divisions(season, division_name);

CREATE UNIQUE INDEX IF NOT EXISTS uq_fantasy_rosters_period_team ON fantasy_rosters(season, week, team_id);
