-- =============================================================================
-- NexusArena - Universal multi-discipline sports & esports tournament manager
-- 01_schema.sql : tables, keys, domain constraints
--
-- Target: MariaDB 10.4+ (tested on 10.11) and MySQL 8.0.16+.
-- Conventions
--   * snake_case, singular table names, surrogate INT keys named <table>_id
--   * every FK uses the default (RESTRICT / NO ACTION) behaviour on purpose:
--     InnoDB cascades do NOT fire triggers, so a cascade would bypass the
--     audit log and the "certified results are immutable" rule.
--   * Generalization/specialization uses table-per-subtype with a shared PK.
--     Disjointness is declarative: the supertype exposes UNIQUE(id, kind), and
--     every subtype stores a constant kind (CHECK) and references (id, kind).
--   * The entity "Match" is stored in table `tournament_match` because MATCH is
--     a reserved word in MySQL/MariaDB (MATCH ... AGAINST).
-- =============================================================================

DROP DATABASE IF EXISTS nexusarena;
CREATE DATABASE nexusarena CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE nexusarena;

-- -----------------------------------------------------------------------------
-- 1. Disciplines  (GENERALIZATION: discipline -> physical_sport | esport_game)
-- -----------------------------------------------------------------------------
CREATE TABLE discipline (
    discipline_id    INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    name             VARCHAR(60)   NOT NULL,
    kind             VARCHAR(10)   NOT NULL,
    players_per_side TINYINT UNSIGNED NOT NULL,
    segment_label    VARCHAR(20)   NOT NULL,          -- 'Quarter', 'Half', 'Set', 'Map', 'Game'
    scoring_mode     VARCHAR(12)   NOT NULL,          -- how a match winner is decided
    allows_draw      BOOLEAN       NOT NULL DEFAULT FALSE,
    CONSTRAINT pk_discipline PRIMARY KEY (discipline_id),
    CONSTRAINT uq_discipline_name UNIQUE (name),
    CONSTRAINT uq_discipline_kind UNIQUE (discipline_id, kind),
    CONSTRAINT ck_discipline_kind CHECK (kind IN ('PHYSICAL', 'ESPORT')),
    CONSTRAINT ck_discipline_scoring CHECK (scoring_mode IN ('POINTS_SUM', 'SEGMENTS_WON')),
    CONSTRAINT ck_discipline_pps CHECK (players_per_side BETWEEN 1 AND 15)
) ENGINE = InnoDB;

CREATE TABLE physical_sport (
    discipline_id      INT UNSIGNED NOT NULL,
    kind               VARCHAR(10)  NOT NULL DEFAULT 'PHYSICAL',
    governing_body     VARCHAR(80)  NOT NULL,
    regulation_periods TINYINT UNSIGNED NOT NULL,
    period_minutes     SMALLINT UNSIGNED NULL,          -- NULL = untimed (volleyball sets)
    required_surface   VARCHAR(30)  NOT NULL,            -- must match arena surface
    CONSTRAINT pk_physical_sport PRIMARY KEY (discipline_id),
    CONSTRAINT ck_physical_sport_kind CHECK (kind = 'PHYSICAL'),
    CONSTRAINT fk_physical_sport_discipline FOREIGN KEY (discipline_id, kind)
        REFERENCES discipline (discipline_id, kind)
) ENGINE = InnoDB;

CREATE TABLE esport_game (
    discipline_id INT UNSIGNED NOT NULL,
    kind          VARCHAR(10)  NOT NULL DEFAULT 'ESPORT',
    publisher     VARCHAR(80)  NOT NULL,
    game_version  VARCHAR(30)  NOT NULL,
    platform      VARCHAR(30)  NOT NULL,
    CONSTRAINT pk_esport_game PRIMARY KEY (discipline_id),
    CONSTRAINT ck_esport_game_kind CHECK (kind = 'ESPORT'),
    CONSTRAINT fk_esport_game_discipline FOREIGN KEY (discipline_id, kind)
        REFERENCES discipline (discipline_id, kind)
) ENGINE = InnoDB;

CREATE TABLE sport_position (
    position_id   INT UNSIGNED NOT NULL AUTO_INCREMENT,
    discipline_id INT UNSIGNED NOT NULL,
    name          VARCHAR(40)  NOT NULL,
    CONSTRAINT pk_sport_position PRIMARY KEY (position_id),
    CONSTRAINT uq_sport_position UNIQUE (discipline_id, name),
    CONSTRAINT fk_sport_position_sport FOREIGN KEY (discipline_id)
        REFERENCES physical_sport (discipline_id)
) ENGINE = InnoDB;

CREATE TABLE esport_role (
    role_id       INT UNSIGNED NOT NULL AUTO_INCREMENT,
    discipline_id INT UNSIGNED NOT NULL,
    name          VARCHAR(40)  NOT NULL,
    CONSTRAINT pk_esport_role PRIMARY KEY (role_id),
    CONSTRAINT uq_esport_role UNIQUE (discipline_id, name),
    CONSTRAINT fk_esport_role_game FOREIGN KEY (discipline_id)
        REFERENCES esport_game (discipline_id)
) ENGINE = InnoDB;

-- Normalized metric catalogue: one row per (discipline, metric).
CREATE TABLE metric_definition (
    metric_id        INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    discipline_id    INT UNSIGNED  NOT NULL,
    code             VARCHAR(30)   NOT NULL,
    name             VARCHAR(60)   NOT NULL,
    value_type       VARCHAR(8)    NOT NULL,
    unit             VARCHAR(20)   NULL,
    min_value        DECIMAL(12,3) NOT NULL DEFAULT 0,
    max_value        DECIMAL(12,3) NULL,
    higher_is_better BOOLEAN       NOT NULL DEFAULT TRUE,
    CONSTRAINT pk_metric_definition PRIMARY KEY (metric_id),
    CONSTRAINT uq_metric_code UNIQUE (discipline_id, code),
    CONSTRAINT ck_metric_type CHECK (value_type IN ('INTEGER', 'DECIMAL')),
    CONSTRAINT ck_metric_range CHECK (max_value IS NULL OR max_value >= min_value),
    CONSTRAINT fk_metric_discipline FOREIGN KEY (discipline_id)
        REFERENCES discipline (discipline_id)
) ENGINE = InnoDB;

-- -----------------------------------------------------------------------------
-- 2. Venues  (GENERALIZATION: venue -> physical_arena | virtual_server)
-- -----------------------------------------------------------------------------
CREATE TABLE venue (
    venue_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name     VARCHAR(80)  NOT NULL,
    kind     VARCHAR(10)  NOT NULL,
    timezone VARCHAR(40)  NOT NULL DEFAULT 'UTC',
    CONSTRAINT pk_venue PRIMARY KEY (venue_id),
    CONSTRAINT uq_venue_name UNIQUE (name),
    CONSTRAINT uq_venue_kind UNIQUE (venue_id, kind),
    CONSTRAINT ck_venue_kind CHECK (kind IN ('ARENA', 'SERVER'))
) ENGINE = InnoDB;

CREATE TABLE physical_arena (
    venue_id     INT UNSIGNED NOT NULL,
    kind         VARCHAR(10)  NOT NULL DEFAULT 'ARENA',
    city         VARCHAR(60)  NOT NULL,
    country      CHAR(2)      NOT NULL,
    address      VARCHAR(160) NOT NULL,
    capacity     INT UNSIGNED NOT NULL,
    surface_type VARCHAR(30)  NOT NULL,
    indoor       BOOLEAN      NOT NULL DEFAULT TRUE,
    CONSTRAINT pk_physical_arena PRIMARY KEY (venue_id),
    CONSTRAINT ck_physical_arena_kind CHECK (kind = 'ARENA'),
    CONSTRAINT ck_physical_arena_capacity CHECK (capacity > 0),
    CONSTRAINT fk_physical_arena_venue FOREIGN KEY (venue_id, kind)
        REFERENCES venue (venue_id, kind)
) ENGINE = InnoDB;

-- Court availability: an arena can only host matches inside its opening hours.
-- day_of_week follows DAYOFWEEK(): 1 = Sunday ... 7 = Saturday.
CREATE TABLE arena_opening_hours (
    venue_id    INT UNSIGNED     NOT NULL,
    day_of_week TINYINT UNSIGNED NOT NULL,
    open_time   TIME             NOT NULL,
    close_time  TIME             NOT NULL,
    CONSTRAINT pk_arena_opening_hours PRIMARY KEY (venue_id, day_of_week),
    CONSTRAINT ck_aoh_day CHECK (day_of_week BETWEEN 1 AND 7),
    CONSTRAINT ck_aoh_times CHECK (close_time > open_time),
    CONSTRAINT fk_aoh_arena FOREIGN KEY (venue_id) REFERENCES physical_arena (venue_id)
) ENGINE = InnoDB;

CREATE TABLE virtual_server (
    venue_id          INT UNSIGNED      NOT NULL,
    kind              VARCHAR(10)       NOT NULL DEFAULT 'SERVER',
    ip_address        VARCHAR(45)       NOT NULL,      -- IPv4 or IPv6 text form
    port              SMALLINT UNSIGNED NOT NULL,
    region            VARCHAR(20)       NOT NULL,
    tick_rate         SMALLINT UNSIGNED NOT NULL,
    broadcast_channel VARCHAR(160)      NULL,
    CONSTRAINT pk_virtual_server PRIMARY KEY (venue_id),
    CONSTRAINT uq_virtual_server_endpoint UNIQUE (ip_address, port),
    CONSTRAINT ck_virtual_server_kind CHECK (kind = 'SERVER'),
    CONSTRAINT ck_virtual_server_tick CHECK (tick_rate BETWEEN 1 AND 1000),
    CONSTRAINT ck_virtual_server_port CHECK (port > 0),
    CONSTRAINT fk_virtual_server_venue FOREIGN KEY (venue_id, kind)
        REFERENCES venue (venue_id, kind)
) ENGINE = InnoDB;

-- -----------------------------------------------------------------------------
-- 3. People  (GENERALIZATION: player -> athlete | esport_player)
-- -----------------------------------------------------------------------------
CREATE TABLE person (
    person_id   INT UNSIGNED NOT NULL AUTO_INCREMENT,
    first_name  VARCHAR(60)  NOT NULL,
    last_name   VARCHAR(60)  NOT NULL,
    birth_date  DATE         NULL,
    nationality CHAR(2)      NULL,                  -- ISO 3166-1 alpha-2
    CONSTRAINT pk_person PRIMARY KEY (person_id)
) ENGINE = InnoDB;

CREATE TABLE player (
    person_id INT UNSIGNED NOT NULL,
    kind      VARCHAR(10)  NOT NULL,
    CONSTRAINT pk_player PRIMARY KEY (person_id),
    CONSTRAINT uq_player_kind UNIQUE (person_id, kind),
    CONSTRAINT ck_player_kind CHECK (kind IN ('ATHLETE', 'ESPORT')),
    CONSTRAINT fk_player_person FOREIGN KEY (person_id) REFERENCES person (person_id)
) ENGINE = InnoDB;

CREATE TABLE athlete (
    person_id     INT UNSIGNED      NOT NULL,
    kind          VARCHAR(10)       NOT NULL DEFAULT 'ATHLETE',
    height_cm     SMALLINT UNSIGNED NULL,
    dominant_side VARCHAR(5)        NULL,
    CONSTRAINT pk_athlete PRIMARY KEY (person_id),
    CONSTRAINT ck_athlete_kind CHECK (kind = 'ATHLETE'),
    CONSTRAINT ck_athlete_height CHECK (height_cm IS NULL OR height_cm BETWEEN 120 AND 250),
    CONSTRAINT ck_athlete_side CHECK (dominant_side IS NULL OR dominant_side IN ('LEFT', 'RIGHT', 'BOTH')),
    CONSTRAINT fk_athlete_player FOREIGN KEY (person_id, kind) REFERENCES player (person_id, kind)
) ENGINE = InnoDB;

CREATE TABLE esport_player (
    person_id INT UNSIGNED NOT NULL,
    kind      VARCHAR(10)  NOT NULL DEFAULT 'ESPORT',
    gamertag  VARCHAR(40)  NOT NULL,
    CONSTRAINT pk_esport_player PRIMARY KEY (person_id),
    CONSTRAINT uq_esport_player_gamertag UNIQUE (gamertag),
    CONSTRAINT ck_esport_player_kind CHECK (kind = 'ESPORT'),
    CONSTRAINT fk_esport_player_player FOREIGN KEY (person_id, kind) REFERENCES player (person_id, kind)
) ENGINE = InnoDB;

CREATE TABLE official (
    person_id      INT UNSIGNED NOT NULL,
    license_number VARCHAR(30)  NOT NULL,
    license_level  VARCHAR(15)  NOT NULL,
    CONSTRAINT pk_official PRIMARY KEY (person_id),
    CONSTRAINT uq_official_license UNIQUE (license_number),
    CONSTRAINT ck_official_level CHECK (license_level IN ('REGIONAL', 'NATIONAL', 'INTERNATIONAL')),
    CONSTRAINT fk_official_person FOREIGN KEY (person_id) REFERENCES person (person_id)
) ENGINE = InnoDB;

-- An official may hold several duties in several disciplines.
CREATE TABLE official_qualification (
    person_id       INT UNSIGNED NOT NULL,
    discipline_id   INT UNSIGNED NOT NULL,
    duty            VARCHAR(15)  NOT NULL,
    qualified_since DATE         NOT NULL,
    CONSTRAINT pk_official_qualification PRIMARY KEY (person_id, discipline_id, duty),
    CONSTRAINT ck_oq_duty CHECK (duty IN ('REFEREE', 'CASTER', 'TABLE_OFFICIAL')),
    CONSTRAINT fk_oq_official FOREIGN KEY (person_id) REFERENCES official (person_id),
    CONSTRAINT fk_oq_discipline FOREIGN KEY (discipline_id) REFERENCES discipline (discipline_id)
) ENGINE = InnoDB;

-- -----------------------------------------------------------------------------
-- 4. Application users and roles
-- -----------------------------------------------------------------------------
CREATE TABLE app_user (
    user_id       INT UNSIGNED NOT NULL AUTO_INCREMENT,
    username      VARCHAR(40)  NOT NULL,
    email         VARCHAR(120) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role          VARCHAR(10)  NOT NULL,
    person_id     INT UNSIGNED NULL,                 -- referee accounts link to their official record
    is_active     BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT pk_app_user PRIMARY KEY (user_id),
    CONSTRAINT uq_app_user_username UNIQUE (username),
    CONSTRAINT uq_app_user_email UNIQUE (email),
    CONSTRAINT uq_app_user_person UNIQUE (person_id),
    CONSTRAINT ck_app_user_role CHECK (role IN ('ADMIN', 'MANAGER', 'REFEREE', 'ANALYST')),
    CONSTRAINT ck_app_user_referee CHECK (role <> 'REFEREE' OR person_id IS NOT NULL),
    CONSTRAINT fk_app_user_person FOREIGN KEY (person_id) REFERENCES person (person_id)
) ENGINE = InnoDB;

-- -----------------------------------------------------------------------------
-- 5. Clubs, teams and temporal rosters
-- -----------------------------------------------------------------------------
CREATE TABLE club (
    club_id      INT UNSIGNED      NOT NULL AUTO_INCREMENT,
    name         VARCHAR(80)       NOT NULL,
    country      CHAR(2)           NOT NULL,
    founded_year SMALLINT UNSIGNED NULL,
    CONSTRAINT pk_club PRIMARY KEY (club_id),
    CONSTRAINT uq_club_name UNIQUE (name),
    CONSTRAINT ck_club_founded CHECK (founded_year IS NULL OR founded_year BETWEEN 1850 AND 2100)
) ENGINE = InnoDB;

CREATE TABLE club_manager (
    user_id INT UNSIGNED NOT NULL,
    club_id INT UNSIGNED NOT NULL,
    CONSTRAINT pk_club_manager PRIMARY KEY (user_id, club_id),
    CONSTRAINT fk_club_manager_user FOREIGN KEY (user_id) REFERENCES app_user (user_id),
    CONSTRAINT fk_club_manager_club FOREIGN KEY (club_id) REFERENCES club (club_id)
) ENGINE = InnoDB;

-- A club fields one or more teams, each in exactly one discipline.
CREATE TABLE team (
    team_id       INT UNSIGNED NOT NULL AUTO_INCREMENT,
    club_id       INT UNSIGNED NOT NULL,
    discipline_id INT UNSIGNED NOT NULL,
    name          VARCHAR(80)  NOT NULL,
    short_code    VARCHAR(5)   NOT NULL,
    CONSTRAINT pk_team PRIMARY KEY (team_id),
    CONSTRAINT uq_team_name UNIQUE (club_id, discipline_id, name),
    CONSTRAINT fk_team_club FOREIGN KEY (club_id) REFERENCES club (club_id),
    CONSTRAINT fk_team_discipline FOREIGN KEY (discipline_id) REFERENCES discipline (discipline_id)
) ENGINE = InnoDB;

-- Dated membership. end_date NULL = open-ended / current.
CREATE TABLE contract (
    contract_id   INT UNSIGNED NOT NULL AUTO_INCREMENT,
    player_id     INT UNSIGNED NOT NULL,
    team_id       INT UNSIGNED NOT NULL,
    start_date    DATE         NOT NULL,
    end_date      DATE         NULL,
    contract_type VARCHAR(10)  NOT NULL DEFAULT 'PERMANENT',
    CONSTRAINT pk_contract PRIMARY KEY (contract_id),
    CONSTRAINT ck_contract_dates CHECK (end_date IS NULL OR end_date >= start_date),
    CONSTRAINT ck_contract_type CHECK (contract_type IN ('PERMANENT', 'LOAN', 'TRIAL')),
    CONSTRAINT fk_contract_player FOREIGN KEY (player_id) REFERENCES player (person_id),
    CONSTRAINT fk_contract_team FOREIGN KEY (team_id) REFERENCES team (team_id),
    INDEX ix_contract_team_dates (team_id, start_date, end_date),
    INDEX ix_contract_player_dates (player_id, start_date, end_date)
) ENGINE = InnoDB;

-- Contract details for physical athletes (jersey number + position).
CREATE TABLE contract_athlete (
    contract_id   INT UNSIGNED     NOT NULL,
    jersey_number TINYINT UNSIGNED NOT NULL,
    position_id   INT UNSIGNED     NOT NULL,
    CONSTRAINT pk_contract_athlete PRIMARY KEY (contract_id),
    CONSTRAINT ck_contract_athlete_jersey CHECK (jersey_number BETWEEN 0 AND 99),
    CONSTRAINT fk_contract_athlete_contract FOREIGN KEY (contract_id) REFERENCES contract (contract_id),
    CONSTRAINT fk_contract_athlete_position FOREIGN KEY (position_id) REFERENCES sport_position (position_id)
) ENGINE = InnoDB;

-- Contract details for esports players (in-game role; the gamertag lives on esport_player).
CREATE TABLE contract_esport (
    contract_id INT UNSIGNED NOT NULL,
    role_id     INT UNSIGNED NOT NULL,
    CONSTRAINT pk_contract_esport PRIMARY KEY (contract_id),
    CONSTRAINT fk_contract_esport_contract FOREIGN KEY (contract_id) REFERENCES contract (contract_id),
    CONSTRAINT fk_contract_esport_role FOREIGN KEY (role_id) REFERENCES esport_role (role_id)
) ENGINE = InnoDB;

-- A transfer links the contract that ended to the one that started.
CREATE TABLE transfer (
    transfer_id      INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    from_contract_id INT UNSIGNED  NOT NULL,
    to_contract_id   INT UNSIGNED  NOT NULL,
    transfer_date    DATE          NOT NULL,
    fee              DECIMAL(12,2) NOT NULL DEFAULT 0,
    currency         CHAR(3)       NOT NULL DEFAULT 'EUR',
    CONSTRAINT pk_transfer PRIMARY KEY (transfer_id),
    CONSTRAINT uq_transfer_from UNIQUE (from_contract_id),
    CONSTRAINT uq_transfer_to UNIQUE (to_contract_id),
    CONSTRAINT ck_transfer_fee CHECK (fee >= 0),
    CONSTRAINT ck_transfer_distinct CHECK (from_contract_id <> to_contract_id),
    CONSTRAINT fk_transfer_from FOREIGN KEY (from_contract_id) REFERENCES contract (contract_id),
    CONSTRAINT fk_transfer_to FOREIGN KEY (to_contract_id) REFERENCES contract (contract_id)
) ENGINE = InnoDB;

-- -----------------------------------------------------------------------------
-- 6. Tournament engine: tournament -> stage -> match -> match_segment
-- -----------------------------------------------------------------------------
CREATE TABLE tournament (
    tournament_id    INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    name             VARCHAR(100)  NOT NULL,
    season           VARCHAR(9)    NOT NULL,
    discipline_id    INT UNSIGNED  NOT NULL,
    start_date       DATE          NOT NULL,
    end_date         DATE          NOT NULL,
    status           VARCHAR(10)   NOT NULL DEFAULT 'DRAFT',
    prize_pool_total DECIMAL(12,2) NOT NULL DEFAULT 0,
    currency         CHAR(3)       NOT NULL DEFAULT 'EUR',
    organizer_id     INT UNSIGNED  NOT NULL,
    CONSTRAINT pk_tournament PRIMARY KEY (tournament_id),
    CONSTRAINT uq_tournament UNIQUE (name, season),
    CONSTRAINT ck_tournament_dates CHECK (end_date >= start_date),
    CONSTRAINT ck_tournament_status CHECK (status IN ('DRAFT', 'OPEN', 'RUNNING', 'FINISHED')),
    CONSTRAINT ck_tournament_prize CHECK (prize_pool_total >= 0),
    CONSTRAINT fk_tournament_discipline FOREIGN KEY (discipline_id) REFERENCES discipline (discipline_id),
    CONSTRAINT fk_tournament_organizer FOREIGN KEY (organizer_id) REFERENCES app_user (user_id)
) ENGINE = InnoDB;

CREATE TABLE tournament_entry (
    tournament_id INT UNSIGNED NOT NULL,
    team_id       INT UNSIGNED NOT NULL,
    registered_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT pk_tournament_entry PRIMARY KEY (tournament_id, team_id),
    CONSTRAINT fk_te_tournament FOREIGN KEY (tournament_id) REFERENCES tournament (tournament_id),
    CONSTRAINT fk_te_team FOREIGN KEY (team_id) REFERENCES team (team_id)
) ENGINE = InnoDB;

CREATE TABLE stage (
    stage_id      INT UNSIGNED     NOT NULL AUTO_INCREMENT,
    tournament_id INT UNSIGNED     NOT NULL,
    stage_order   TINYINT UNSIGNED NOT NULL,
    name          VARCHAR(60)      NOT NULL,
    format        VARCHAR(12)      NOT NULL,
    best_of       TINYINT UNSIGNED NOT NULL DEFAULT 1,   -- series length for esports / sets for volleyball
    points_win    TINYINT UNSIGNED NOT NULL DEFAULT 3,
    points_draw   TINYINT UNSIGNED NOT NULL DEFAULT 1,
    points_loss   TINYINT UNSIGNED NOT NULL DEFAULT 0,
    CONSTRAINT pk_stage PRIMARY KEY (stage_id),
    CONSTRAINT uq_stage_order UNIQUE (tournament_id, stage_order),
    CONSTRAINT ck_stage_format CHECK (format IN ('ROUND_ROBIN', 'SINGLE_ELIM', 'DOUBLE_ELIM')),
    CONSTRAINT ck_stage_best_of CHECK (best_of BETWEEN 1 AND 9 AND MOD(best_of, 2) = 1),
    CONSTRAINT fk_stage_tournament FOREIGN KEY (tournament_id) REFERENCES tournament (tournament_id)
) ENGINE = InnoDB;

CREATE TABLE stage_seed (
    stage_id INT UNSIGNED     NOT NULL,
    team_id  INT UNSIGNED     NOT NULL,
    seed     TINYINT UNSIGNED NOT NULL,
    CONSTRAINT pk_stage_seed PRIMARY KEY (stage_id, team_id),
    CONSTRAINT uq_stage_seed UNIQUE (stage_id, seed),
    CONSTRAINT ck_stage_seed CHECK (seed >= 1),
    CONSTRAINT fk_stage_seed_stage FOREIGN KEY (stage_id) REFERENCES stage (stage_id),
    CONSTRAINT fk_stage_seed_team FOREIGN KEY (team_id) REFERENCES team (team_id)
) ENGINE = InnoDB;

-- MATCH (a series: e.g. a best-of-3 in esports, or a single basketball game).
-- Together with match_participant it forms the aggregate entity "Match" to
-- which officials are assigned (see official_assignment).
CREATE TABLE tournament_match (
    match_id           INT UNSIGNED     NOT NULL AUTO_INCREMENT,
    stage_id           INT UNSIGNED     NOT NULL,
    bracket            VARCHAR(11)      NOT NULL DEFAULT 'GROUP',
    round_number       TINYINT UNSIGNED NOT NULL,
    bracket_position   TINYINT UNSIGNED NOT NULL,
    venue_id           INT UNSIGNED     NOT NULL,
    scheduled_start    DATETIME         NOT NULL,
    scheduled_end      DATETIME         NOT NULL,
    status             VARCHAR(10)      NOT NULL DEFAULT 'SCHEDULED',
    winner_slot        TINYINT UNSIGNED NULL,      -- official decision, set at certification
    outcome            VARCHAR(8)       NULL,
    winner_to_match_id INT UNSIGNED     NULL,      -- bracket wiring
    winner_to_slot     TINYINT UNSIGNED NULL,
    loser_to_match_id  INT UNSIGNED     NULL,
    loser_to_slot      TINYINT UNSIGNED NULL,
    certified_by       INT UNSIGNED     NULL,
    certified_at       DATETIME         NULL,
    CONSTRAINT pk_tournament_match PRIMARY KEY (match_id),
    CONSTRAINT uq_match_position UNIQUE (stage_id, bracket, round_number, bracket_position),
    CONSTRAINT ck_match_bracket CHECK (bracket IN ('GROUP', 'UPPER', 'LOWER', 'GRAND_FINAL')),
    CONSTRAINT ck_match_status CHECK (status IN ('SCHEDULED', 'LIVE', 'COMPLETED', 'CERTIFIED', 'CANCELLED')),
    CONSTRAINT ck_match_times CHECK (scheduled_end > scheduled_start),
    CONSTRAINT ck_match_winner_slot CHECK (winner_slot IS NULL OR winner_slot IN (1, 2)),
    CONSTRAINT ck_match_outcome CHECK (outcome IS NULL OR outcome IN ('REGULAR', 'DRAW', 'FORFEIT', 'BYE')),
    CONSTRAINT ck_match_wslot CHECK (winner_to_slot IS NULL OR winner_to_slot IN (1, 2)),
    CONSTRAINT ck_match_lslot CHECK (loser_to_slot IS NULL OR loser_to_slot IN (1, 2)),
    CONSTRAINT ck_match_certified CHECK (
        (status = 'CERTIFIED' AND certified_by IS NOT NULL AND certified_at IS NOT NULL AND outcome IS NOT NULL)
        OR (status <> 'CERTIFIED' AND certified_at IS NULL)),
    CONSTRAINT fk_match_stage FOREIGN KEY (stage_id) REFERENCES stage (stage_id),
    CONSTRAINT fk_match_venue FOREIGN KEY (venue_id) REFERENCES venue (venue_id),
    CONSTRAINT fk_match_winner_to FOREIGN KEY (winner_to_match_id) REFERENCES tournament_match (match_id),
    CONSTRAINT fk_match_loser_to FOREIGN KEY (loser_to_match_id) REFERENCES tournament_match (match_id),
    CONSTRAINT fk_match_certified_by FOREIGN KEY (certified_by) REFERENCES official (person_id),
    INDEX ix_match_venue_time (venue_id, scheduled_start, scheduled_end)
) ENGINE = InnoDB;

-- "Competes" relationship: the two sides of a match. team_id is NULL while a
-- bracket slot is still "TBD" (waiting for the winner of an earlier match).
CREATE TABLE match_participant (
    match_id INT UNSIGNED     NOT NULL,
    slot     TINYINT UNSIGNED NOT NULL,
    team_id  INT UNSIGNED     NULL,
    CONSTRAINT pk_match_participant PRIMARY KEY (match_id, slot),
    CONSTRAINT uq_match_participant_team UNIQUE (match_id, team_id),
    CONSTRAINT ck_match_participant_slot CHECK (slot IN (1, 2)),
    CONSTRAINT fk_mp_match FOREIGN KEY (match_id) REFERENCES tournament_match (match_id),
    CONSTRAINT fk_mp_team FOREIGN KEY (team_id) REFERENCES team (team_id)
) ENGINE = InnoDB;

-- WEAK ENTITY: a segment (quarter / half / set / map) only exists inside its
-- match and is identified by (owner key, partial key segment_number).
CREATE TABLE match_segment (
    match_id       INT UNSIGNED     NOT NULL,
    segment_number TINYINT UNSIGNED NOT NULL,
    label          VARCHAR(40)      NOT NULL,     -- 'Q1', 'Set 3', 'Ascent', 'DFH Stadium'
    started_at     DATETIME         NULL,
    ended_at       DATETIME         NULL,
    CONSTRAINT pk_match_segment PRIMARY KEY (match_id, segment_number),
    CONSTRAINT ck_match_segment_number CHECK (segment_number BETWEEN 1 AND 20),
    CONSTRAINT ck_match_segment_times CHECK (ended_at IS NULL OR started_at IS NULL OR ended_at >= started_at),
    CONSTRAINT fk_match_segment_match FOREIGN KEY (match_id) REFERENCES tournament_match (match_id)
) ENGINE = InnoDB;

CREATE TABLE segment_score (
    match_id       INT UNSIGNED      NOT NULL,
    segment_number TINYINT UNSIGNED  NOT NULL,
    slot           TINYINT UNSIGNED  NOT NULL,
    points         SMALLINT UNSIGNED NOT NULL,
    CONSTRAINT pk_segment_score PRIMARY KEY (match_id, segment_number, slot),
    CONSTRAINT fk_segment_score_segment FOREIGN KEY (match_id, segment_number)
        REFERENCES match_segment (match_id, segment_number),
    CONSTRAINT fk_segment_score_participant FOREIGN KEY (match_id, slot)
        REFERENCES match_participant (match_id, slot)
) ENGINE = InnoDB;

-- Players fielded by a side in a match (needed for player double-booking
-- checks and as the owner of per-match player statistics).
CREATE TABLE match_lineup (
    match_id   INT UNSIGNED     NOT NULL,
    person_id  INT UNSIGNED     NOT NULL,
    slot       TINYINT UNSIGNED NOT NULL,
    is_starter BOOLEAN          NOT NULL DEFAULT TRUE,
    CONSTRAINT pk_match_lineup PRIMARY KEY (match_id, person_id),
    CONSTRAINT fk_ml_participant FOREIGN KEY (match_id, slot) REFERENCES match_participant (match_id, slot),
    CONSTRAINT fk_ml_player FOREIGN KEY (person_id) REFERENCES player (person_id)
) ENGINE = InnoDB;

-- AGGREGATION: staff are assigned to the Match aggregate as a whole.
CREATE TABLE official_assignment (
    match_id    INT UNSIGNED NOT NULL,
    person_id   INT UNSIGNED NOT NULL,
    duty        VARCHAR(15)  NOT NULL,
    assigned_by INT UNSIGNED NULL,
    assigned_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT pk_official_assignment PRIMARY KEY (match_id, person_id),
    CONSTRAINT ck_oa_duty CHECK (duty IN ('REFEREE', 'CASTER', 'TABLE_OFFICIAL')),
    CONSTRAINT fk_oa_match FOREIGN KEY (match_id) REFERENCES tournament_match (match_id),
    CONSTRAINT fk_oa_official FOREIGN KEY (person_id) REFERENCES official (person_id),
    CONSTRAINT fk_oa_assigned_by FOREIGN KEY (assigned_by) REFERENCES app_user (user_id),
    INDEX ix_oa_official (person_id)
) ENGINE = InnoDB;

-- Events recorded by an assigned referee / table official.
CREATE TABLE match_event (
    event_id       INT UNSIGNED     NOT NULL AUTO_INCREMENT,
    match_id       INT UNSIGNED     NOT NULL,
    segment_number TINYINT UNSIGNED NULL,
    slot           TINYINT UNSIGNED NULL,
    person_id      INT UNSIGNED     NULL,
    event_type     VARCHAR(20)      NOT NULL,
    game_clock     VARCHAR(10)      NULL,          -- '38:12', '4th round'
    note           VARCHAR(200)     NULL,
    recorded_by    INT UNSIGNED     NOT NULL,
    recorded_at    DATETIME         NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT pk_match_event PRIMARY KEY (event_id),
    CONSTRAINT ck_match_event_type CHECK (event_type IN
        ('GOAL', 'FOUL', 'CARD_YELLOW', 'CARD_RED', 'SUBSTITUTION', 'TIMEOUT', 'INJURY',
         'TECH_PAUSE', 'PROTEST', 'NOTE')),
    CONSTRAINT fk_me_match FOREIGN KEY (match_id) REFERENCES tournament_match (match_id),
    CONSTRAINT fk_me_segment FOREIGN KEY (match_id, segment_number)
        REFERENCES match_segment (match_id, segment_number),
    CONSTRAINT fk_me_participant FOREIGN KEY (match_id, slot) REFERENCES match_participant (match_id, slot),
    CONSTRAINT fk_me_person FOREIGN KEY (person_id) REFERENCES person (person_id),
    CONSTRAINT fk_me_recorded_by FOREIGN KEY (match_id, recorded_by)
        REFERENCES official_assignment (match_id, person_id)
) ENGINE = InnoDB;

-- Per-match player statistic. One typed numeric value per (match, player,
-- metric); the metric's discipline must equal the match's discipline
-- (trigger), and the player must be in the match lineup (FK).
CREATE TABLE player_match_stat (
    match_id  INT UNSIGNED  NOT NULL,
    person_id INT UNSIGNED  NOT NULL,
    metric_id INT UNSIGNED  NOT NULL,
    value     DECIMAL(12,3) NOT NULL,
    CONSTRAINT pk_player_match_stat PRIMARY KEY (match_id, person_id, metric_id),
    CONSTRAINT fk_pms_lineup FOREIGN KEY (match_id, person_id) REFERENCES match_lineup (match_id, person_id),
    CONSTRAINT fk_pms_metric FOREIGN KEY (metric_id) REFERENCES metric_definition (metric_id),
    INDEX ix_pms_metric (metric_id)
) ENGINE = InnoDB;

-- -----------------------------------------------------------------------------
-- 7. Prize pools and final placements
-- -----------------------------------------------------------------------------
CREATE TABLE prize_distribution (
    tournament_id INT UNSIGNED     NOT NULL,
    placement     TINYINT UNSIGNED NOT NULL,
    share_pct     DECIMAL(5,2)     NOT NULL,
    CONSTRAINT pk_prize_distribution PRIMARY KEY (tournament_id, placement),
    CONSTRAINT ck_prize_placement CHECK (placement >= 1),
    CONSTRAINT ck_prize_share CHECK (share_pct > 0 AND share_pct <= 100),
    CONSTRAINT fk_prize_tournament FOREIGN KEY (tournament_id) REFERENCES tournament (tournament_id)
) ENGINE = InnoDB;

CREATE TABLE final_standing (
    tournament_id INT UNSIGNED     NOT NULL,
    placement     TINYINT UNSIGNED NOT NULL,
    team_id       INT UNSIGNED     NOT NULL,
    CONSTRAINT pk_final_standing PRIMARY KEY (tournament_id, placement),
    CONSTRAINT uq_final_standing_team UNIQUE (tournament_id, team_id),
    CONSTRAINT ck_final_standing_place CHECK (placement >= 1),
    CONSTRAINT fk_fs_entry FOREIGN KEY (tournament_id, team_id) REFERENCES tournament_entry (tournament_id, team_id)
) ENGINE = InnoDB;

-- -----------------------------------------------------------------------------
-- 8. Audit log (written only by triggers)
-- -----------------------------------------------------------------------------
CREATE TABLE audit_log (
    audit_id   BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    table_name VARCHAR(40)     NOT NULL,
    row_key    VARCHAR(60)     NOT NULL,
    match_id   INT UNSIGNED    NULL,                -- denormalised pointer for fast "history of match X"
    action     VARCHAR(6)      NOT NULL,
    old_data   JSON            NULL,
    new_data   JSON            NULL,
    changed_by INT UNSIGNED    NULL,                -- app_user.user_id taken from @app_user_id
    db_user    VARCHAR(80)     NOT NULL,
    changed_at TIMESTAMP(3)    NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    CONSTRAINT pk_audit_log PRIMARY KEY (audit_id),
    CONSTRAINT ck_audit_action CHECK (action IN ('INSERT', 'UPDATE', 'DELETE')),
    INDEX ix_audit_match (match_id, changed_at),
    INDEX ix_audit_table (table_name, changed_at)
) ENGINE = InnoDB;
