-- =============================================================================
-- NexusArena - 02_constraints_triggers.sql
-- Business rules that a CHECK / FK cannot express. Every rejection uses
-- SQLSTATE '45000' and a message starting with a stable code "NXnnn" so the
-- application and the tests can recognise it.
--
--   NX001 venue double booking           NX020 certified match is immutable
--   NX002 venue type vs discipline       NX021 certification preconditions
--   NX003 arena surface vs sport         NX030 metric / discipline mismatch
--   NX004 arena closed (opening hours)   NX031 metric value type / range
--   NX005 match outside tournament dates NX040 contract kind mismatch
--   NX010 player double booking          NX041 overlapping contracts
--   NX011 official double booking        NX042 contracts are never deleted
--   NX012 team double booking            NX043 jersey number taken
--   NX013 official not qualified         NX044 position / role discipline
--   NX014 player not under contract      NX045 invalid transfer
--   NX015 recorder duty                  NX050 team / tournament discipline
--   NX016 lineup person / slot           NX051 team not entered / seeded
--   NX017 segment beyond series length   NX060 prize shares exceed 100 %
--                                        NX070 referee account w/o official
--
-- Audit: AFTER triggers write every INSERT/UPDATE/DELETE on match-related
-- tables to audit_log. The application sets @app_user_id on each connection.
-- =============================================================================
USE nexusarena;

DELIMITER $$

-- -----------------------------------------------------------------------------
-- Helper: raise NX020 if the match is already certified.
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS nx_assert_match_open $$
CREATE PROCEDURE nx_assert_match_open(IN p_match_id INT UNSIGNED)
    READS SQL DATA
BEGIN
    DECLARE v_status VARCHAR(10);
    SELECT status INTO v_status FROM tournament_match WHERE match_id = p_match_id;
    IF v_status = 'CERTIFIED' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX020 Match result is certified and can no longer be modified';
    END IF;
END $$

-- -----------------------------------------------------------------------------
-- Helper: venue checks shared by INSERT and UPDATE on tournament_match.
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS nx_check_match_slot $$
CREATE PROCEDURE nx_check_match_slot(
    IN p_match_id INT UNSIGNED, IN p_stage_id INT UNSIGNED, IN p_venue_id INT UNSIGNED,
    IN p_start DATETIME, IN p_end DATETIME)
    READS SQL DATA
BEGIN
    DECLARE v_lock INT UNSIGNED;
    DECLARE v_venue_kind VARCHAR(10);
    DECLARE v_disc_kind VARCHAR(10);
    DECLARE v_disc_id INT UNSIGNED;
    DECLARE v_t_start DATE;
    DECLARE v_t_end DATE;
    DECLARE v_surface VARCHAR(30);
    DECLARE v_required VARCHAR(30);
    DECLARE v_conflict INT UNSIGNED;
    DECLARE v_msg VARCHAR(255);

    -- Lock the venue row: concurrent bookings of the same venue are serialised,
    -- so two transactions cannot both pass the overlap test below.
    SELECT venue_id, kind INTO v_lock, v_venue_kind FROM venue WHERE venue_id = p_venue_id FOR UPDATE;

    SELECT d.discipline_id, d.kind, t.start_date, t.end_date
      INTO v_disc_id, v_disc_kind, v_t_start, v_t_end
      FROM stage s
      JOIN tournament t ON t.tournament_id = s.tournament_id
      JOIN discipline d ON d.discipline_id = t.discipline_id
     WHERE s.stage_id = p_stage_id;

    -- NX002: physical sports need a physical arena; esports run on a server
    -- or at a physical arena (LAN events).
    IF v_disc_kind = 'PHYSICAL' AND v_venue_kind <> 'ARENA' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX002 A physical sport must be played at a physical arena';
    END IF;

    IF v_venue_kind = 'ARENA' THEN
        -- NX003: arena surface must suit the sport ('Multi-sport' fits all)
        IF v_disc_kind = 'PHYSICAL' THEN
            SELECT a.surface_type, ps.required_surface INTO v_surface, v_required
              FROM physical_arena a, physical_sport ps
             WHERE a.venue_id = p_venue_id AND ps.discipline_id = v_disc_id;
            IF v_surface <> v_required AND v_surface <> 'Multi-sport' THEN
                SET v_msg = CONCAT('NX003 Arena surface "', v_surface, '" is not suitable (requires "',
                                   v_required, '")');
                SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
            END IF;
        END IF;
        -- NX004: court availability = opening hours of that weekday
        IF DATE(p_start) <> DATE(p_end) OR NOT EXISTS (
            SELECT 1 FROM arena_opening_hours h
             WHERE h.venue_id = p_venue_id
               AND h.day_of_week = DAYOFWEEK(p_start)
               AND TIME(p_start) >= h.open_time
               AND TIME(p_end) <= h.close_time) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'NX004 Arena is not available (outside opening hours)';
        END IF;
    END IF;

    -- NX005
    IF DATE(p_start) < v_t_start OR DATE(p_end) > v_t_end THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX005 Match must be scheduled within the tournament dates';
    END IF;

    -- NX001: half-open interval overlap [start, end)
    SELECT m.match_id INTO v_conflict
      FROM tournament_match m
     WHERE m.venue_id = p_venue_id
       AND m.match_id <> IFNULL(p_match_id, 0)
       AND m.status <> 'CANCELLED'
       AND m.scheduled_start < p_end
       AND m.scheduled_end > p_start
     LIMIT 1;
    IF v_conflict IS NOT NULL THEN
        SET v_msg = CONCAT('NX001 Venue double-booked: overlaps match #', v_conflict);
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
END $$

-- -----------------------------------------------------------------------------
-- Helper: people/teams of a match must be free during [p_start, p_end).
-- Used when a match is rescheduled.
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS nx_check_match_people $$
CREATE PROCEDURE nx_check_match_people(
    IN p_match_id INT UNSIGNED, IN p_start DATETIME, IN p_end DATETIME)
    READS SQL DATA
BEGIN
    IF EXISTS (
        SELECT 1
          FROM match_lineup l
          JOIN match_lineup l2 ON l2.person_id = l.person_id AND l2.match_id <> l.match_id
          JOIN tournament_match m2 ON m2.match_id = l2.match_id
         WHERE l.match_id = p_match_id
           AND m2.status <> 'CANCELLED'
           AND m2.scheduled_start < p_end AND m2.scheduled_end > p_start) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX010 Player double-booked: a lineup player has an overlapping match';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM official_assignment a
          JOIN official_assignment a2 ON a2.person_id = a.person_id AND a2.match_id <> a.match_id
          JOIN tournament_match m2 ON m2.match_id = a2.match_id
         WHERE a.match_id = p_match_id
           AND m2.status <> 'CANCELLED'
           AND m2.scheduled_start < p_end AND m2.scheduled_end > p_start) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX011 Official double-booked: an assigned official has an overlapping match';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM match_participant p
          JOIN match_participant p2 ON p2.team_id = p.team_id AND p2.match_id <> p.match_id
          JOIN tournament_match m2 ON m2.match_id = p2.match_id
         WHERE p.match_id = p_match_id
           AND m2.status <> 'CANCELLED'
           AND m2.scheduled_start < p_end AND m2.scheduled_end > p_start) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX012 Team double-booked: a participating team has an overlapping match';
    END IF;
END $$

-- =============================================================================
-- tournament_match
-- =============================================================================
DROP TRIGGER IF EXISTS trg_match_bi $$
CREATE TRIGGER trg_match_bi BEFORE INSERT ON tournament_match FOR EACH ROW
BEGIN
    IF NEW.status = 'CERTIFIED' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX021 A match cannot be created as certified';
    END IF;
    IF NEW.status <> 'CANCELLED' THEN
        CALL nx_check_match_slot(NULL, NEW.stage_id, NEW.venue_id, NEW.scheduled_start, NEW.scheduled_end);
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_match_bu $$
CREATE TRIGGER trg_match_bu BEFORE UPDATE ON tournament_match FOR EACH ROW
BEGIN
    DECLARE v_allows_draw BOOLEAN;
    DECLARE v_format VARCHAR(12);
    DECLARE v_sides INT;

    -- NX020: certified results are immutable
    IF OLD.status = 'CERTIFIED' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX020 Match result is certified and can no longer be modified';
    END IF;

    IF NEW.stage_id <> OLD.stage_id THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX021 A match cannot move to another stage';
    END IF;

    -- Rescheduling / moving venue: re-run every booking rule
    IF NEW.status <> 'CANCELLED' AND (NEW.venue_id <> OLD.venue_id
        OR NEW.scheduled_start <> OLD.scheduled_start OR NEW.scheduled_end <> OLD.scheduled_end
        OR OLD.status = 'CANCELLED') THEN
        CALL nx_check_match_slot(NEW.match_id, NEW.stage_id, NEW.venue_id, NEW.scheduled_start, NEW.scheduled_end);
        CALL nx_check_match_people(NEW.match_id, NEW.scheduled_start, NEW.scheduled_end);
    END IF;

    -- NX021: certification preconditions
    IF NEW.status = 'CERTIFIED' THEN
        IF NEW.certified_by IS NULL OR NOT EXISTS (
            SELECT 1 FROM official_assignment a
             WHERE a.match_id = NEW.match_id AND a.person_id = NEW.certified_by AND a.duty = 'REFEREE') THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'NX021 Only a referee assigned to this match can certify it';
        END IF;
        SELECT COUNT(team_id) INTO v_sides FROM match_participant WHERE match_id = NEW.match_id;
        IF v_sides < 2 THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX021 Both sides must be known before certification';
        END IF;
        IF NEW.outcome IS NULL THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX021 An outcome is required to certify';
        END IF;
        IF NEW.outcome = 'REGULAR' AND NOT EXISTS (SELECT 1 FROM segment_score WHERE match_id = NEW.match_id) THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX021 No segment scores recorded';
        END IF;
        SELECT d.allows_draw, s.format INTO v_allows_draw, v_format
          FROM stage s JOIN tournament t ON t.tournament_id = s.tournament_id
          JOIN discipline d ON d.discipline_id = t.discipline_id
         WHERE s.stage_id = NEW.stage_id;
        IF NEW.outcome = 'DRAW' AND (NOT v_allows_draw OR v_format <> 'ROUND_ROBIN' OR NEW.winner_slot IS NOT NULL) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'NX021 A draw is only possible in round-robin stages of disciplines that allow it';
        END IF;
        IF NEW.outcome <> 'DRAW' AND NEW.winner_slot IS NULL THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX021 A winner is required to certify';
        END IF;
        IF NEW.certified_at IS NULL THEN
            SET NEW.certified_at = NOW();
        END IF;
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_match_bd $$
CREATE TRIGGER trg_match_bd BEFORE DELETE ON tournament_match FOR EACH ROW
BEGIN
    IF OLD.status = 'CERTIFIED' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX020 Match result is certified and can no longer be modified';
    END IF;
END $$

-- =============================================================================
-- match_participant
-- =============================================================================
DROP PROCEDURE IF EXISTS nx_check_participant $$
CREATE PROCEDURE nx_check_participant(IN p_match_id INT UNSIGNED, IN p_team_id INT UNSIGNED)
    READS SQL DATA
BEGIN
    DECLARE v_stage INT UNSIGNED;
    DECLARE v_start DATETIME;
    DECLARE v_end DATETIME;
    IF p_team_id IS NOT NULL THEN
        SELECT stage_id, scheduled_start, scheduled_end INTO v_stage, v_start, v_end
          FROM tournament_match WHERE match_id = p_match_id;
        IF NOT EXISTS (SELECT 1 FROM stage_seed WHERE stage_id = v_stage AND team_id = p_team_id) THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX051 Team is not seeded in this stage';
        END IF;
        IF EXISTS (
            SELECT 1 FROM match_participant p JOIN tournament_match m ON m.match_id = p.match_id
             WHERE p.team_id = p_team_id AND p.match_id <> p_match_id AND m.status <> 'CANCELLED'
               AND m.scheduled_start < v_end AND m.scheduled_end > v_start) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'NX012 Team double-booked: it already plays an overlapping match';
        END IF;
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_mp_bi $$
CREATE TRIGGER trg_mp_bi BEFORE INSERT ON match_participant FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(NEW.match_id);
    CALL nx_check_participant(NEW.match_id, NEW.team_id);
END $$

DROP TRIGGER IF EXISTS trg_mp_bu $$
CREATE TRIGGER trg_mp_bu BEFORE UPDATE ON match_participant FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
    IF NOT (NEW.team_id <=> OLD.team_id) THEN
        CALL nx_check_participant(NEW.match_id, NEW.team_id);
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_mp_bd $$
CREATE TRIGGER trg_mp_bd BEFORE DELETE ON match_participant FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
END $$

-- =============================================================================
-- match_segment (weak entity) and segment_score
-- =============================================================================
DROP TRIGGER IF EXISTS trg_seg_bi $$
CREATE TRIGGER trg_seg_bi BEFORE INSERT ON match_segment FOR EACH ROW
BEGIN
    DECLARE v_mode VARCHAR(12);
    DECLARE v_best_of TINYINT UNSIGNED;
    CALL nx_assert_match_open(NEW.match_id);
    SELECT d.scoring_mode, s.best_of INTO v_mode, v_best_of
      FROM tournament_match m JOIN stage s ON s.stage_id = m.stage_id
      JOIN tournament t ON t.tournament_id = s.tournament_id
      JOIN discipline d ON d.discipline_id = t.discipline_id
     WHERE m.match_id = NEW.match_id;
    IF v_mode = 'SEGMENTS_WON' AND NEW.segment_number > v_best_of THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX017 Segment number exceeds the series length (best-of) of this stage';
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_seg_bu $$
CREATE TRIGGER trg_seg_bu BEFORE UPDATE ON match_segment FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
    IF NEW.match_id <> OLD.match_id OR NEW.segment_number <> OLD.segment_number THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX020 The key of a segment cannot change';
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_seg_bd $$
CREATE TRIGGER trg_seg_bd BEFORE DELETE ON match_segment FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
END $$

DROP TRIGGER IF EXISTS trg_score_bi $$
CREATE TRIGGER trg_score_bi BEFORE INSERT ON segment_score FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(NEW.match_id);
END $$

DROP TRIGGER IF EXISTS trg_score_bu $$
CREATE TRIGGER trg_score_bu BEFORE UPDATE ON segment_score FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
    CALL nx_assert_match_open(NEW.match_id);
END $$

DROP TRIGGER IF EXISTS trg_score_bd $$
CREATE TRIGGER trg_score_bd BEFORE DELETE ON segment_score FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
END $$

-- =============================================================================
-- match_lineup: contract at match date + player double booking
-- =============================================================================
DROP PROCEDURE IF EXISTS nx_check_lineup $$
CREATE PROCEDURE nx_check_lineup(IN p_match_id INT UNSIGNED, IN p_person_id INT UNSIGNED, IN p_slot TINYINT UNSIGNED)
    READS SQL DATA
BEGIN
    DECLARE v_team INT UNSIGNED;
    DECLARE v_start DATETIME;
    DECLARE v_end DATETIME;
    DECLARE v_conflict INT UNSIGNED;
    DECLARE v_msg VARCHAR(255);

    SELECT p.team_id, m.scheduled_start, m.scheduled_end INTO v_team, v_start, v_end
      FROM tournament_match m
      JOIN match_participant p ON p.match_id = m.match_id AND p.slot = p_slot
     WHERE m.match_id = p_match_id;
    IF v_team IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX016 This side of the match has no team yet';
    END IF;

    -- NX014: temporal roster - valid contract on the match date
    IF NOT EXISTS (
        SELECT 1 FROM contract c
         WHERE c.player_id = p_person_id AND c.team_id = v_team
           AND c.start_date <= DATE(v_start)
           AND (c.end_date IS NULL OR c.end_date >= DATE(v_start))) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX014 Player is not under contract with this team on the match date';
    END IF;

    -- NX010: player double booking
    SELECT m2.match_id INTO v_conflict
      FROM match_lineup l JOIN tournament_match m2 ON m2.match_id = l.match_id
     WHERE l.person_id = p_person_id AND l.match_id <> p_match_id AND m2.status <> 'CANCELLED'
       AND m2.scheduled_start < v_end AND m2.scheduled_end > v_start
     LIMIT 1;
    IF v_conflict IS NOT NULL THEN
        SET v_msg = CONCAT('NX010 Player double-booked: already in the lineup of overlapping match #', v_conflict);
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_lineup_bi $$
CREATE TRIGGER trg_lineup_bi BEFORE INSERT ON match_lineup FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(NEW.match_id);
    CALL nx_check_lineup(NEW.match_id, NEW.person_id, NEW.slot);
END $$

DROP TRIGGER IF EXISTS trg_lineup_bu $$
CREATE TRIGGER trg_lineup_bu BEFORE UPDATE ON match_lineup FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
    IF NEW.match_id <> OLD.match_id OR NEW.person_id <> OLD.person_id OR NEW.slot <> OLD.slot THEN
        CALL nx_assert_match_open(NEW.match_id);
        CALL nx_check_lineup(NEW.match_id, NEW.person_id, NEW.slot);
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_lineup_bd $$
CREATE TRIGGER trg_lineup_bd BEFORE DELETE ON match_lineup FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
END $$

-- =============================================================================
-- official_assignment (AGGREGATION): qualification + official double booking
-- =============================================================================
DROP PROCEDURE IF EXISTS nx_check_assignment $$
CREATE PROCEDURE nx_check_assignment(IN p_match_id INT UNSIGNED, IN p_person_id INT UNSIGNED, IN p_duty VARCHAR(15))
    READS SQL DATA
BEGIN
    DECLARE v_disc INT UNSIGNED;
    DECLARE v_start DATETIME;
    DECLARE v_end DATETIME;
    DECLARE v_conflict INT UNSIGNED;
    DECLARE v_msg VARCHAR(255);

    SELECT t.discipline_id, m.scheduled_start, m.scheduled_end INTO v_disc, v_start, v_end
      FROM tournament_match m JOIN stage s ON s.stage_id = m.stage_id
      JOIN tournament t ON t.tournament_id = s.tournament_id
     WHERE m.match_id = p_match_id;

    IF NOT EXISTS (
        SELECT 1 FROM official_qualification q
         WHERE q.person_id = p_person_id AND q.discipline_id = v_disc AND q.duty = p_duty
           AND q.qualified_since <= DATE(v_start)) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX013 Official is not qualified for this duty in this discipline';
    END IF;

    SELECT m2.match_id INTO v_conflict
      FROM official_assignment a JOIN tournament_match m2 ON m2.match_id = a.match_id
     WHERE a.person_id = p_person_id AND a.match_id <> p_match_id AND m2.status <> 'CANCELLED'
       AND m2.scheduled_start < v_end AND m2.scheduled_end > v_start
     LIMIT 1;
    IF v_conflict IS NOT NULL THEN
        SET v_msg = CONCAT('NX011 Official double-booked: already assigned to overlapping match #', v_conflict);
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_oa_bi $$
CREATE TRIGGER trg_oa_bi BEFORE INSERT ON official_assignment FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(NEW.match_id);
    CALL nx_check_assignment(NEW.match_id, NEW.person_id, NEW.duty);
END $$

DROP TRIGGER IF EXISTS trg_oa_bu $$
CREATE TRIGGER trg_oa_bu BEFORE UPDATE ON official_assignment FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
    CALL nx_assert_match_open(NEW.match_id);
    CALL nx_check_assignment(NEW.match_id, NEW.person_id, NEW.duty);
END $$

DROP TRIGGER IF EXISTS trg_oa_bd $$
CREATE TRIGGER trg_oa_bd BEFORE DELETE ON official_assignment FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
END $$

-- =============================================================================
-- match_event: recorder must be referee / table official of the match
-- =============================================================================
DROP PROCEDURE IF EXISTS nx_check_event $$
CREATE PROCEDURE nx_check_event(IN p_match_id INT UNSIGNED, IN p_recorder INT UNSIGNED,
                                IN p_person INT UNSIGNED, IN p_slot TINYINT UNSIGNED)
    READS SQL DATA
BEGIN
    IF NOT EXISTS (SELECT 1 FROM official_assignment
                    WHERE match_id = p_match_id AND person_id = p_recorder
                      AND duty IN ('REFEREE', 'TABLE_OFFICIAL')) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX015 Only the referee or a table official of this match can record events';
    END IF;
    IF p_person IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM match_lineup WHERE match_id = p_match_id AND person_id = p_person
           AND (p_slot IS NULL OR slot = p_slot)) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX016 Event player is not in the lineup of that side';
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_event_bi $$
CREATE TRIGGER trg_event_bi BEFORE INSERT ON match_event FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(NEW.match_id);
    CALL nx_check_event(NEW.match_id, NEW.recorded_by, NEW.person_id, NEW.slot);
END $$

DROP TRIGGER IF EXISTS trg_event_bu $$
CREATE TRIGGER trg_event_bu BEFORE UPDATE ON match_event FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
    CALL nx_assert_match_open(NEW.match_id);
    CALL nx_check_event(NEW.match_id, NEW.recorded_by, NEW.person_id, NEW.slot);
END $$

DROP TRIGGER IF EXISTS trg_event_bd $$
CREATE TRIGGER trg_event_bd BEFORE DELETE ON match_event FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
END $$

-- =============================================================================
-- player_match_stat: metric must belong to the match's discipline + typing
-- =============================================================================
DROP PROCEDURE IF EXISTS nx_check_stat $$
CREATE PROCEDURE nx_check_stat(IN p_match_id INT UNSIGNED, IN p_metric_id INT UNSIGNED, IN p_value DECIMAL(12,3))
    READS SQL DATA
BEGIN
    DECLARE v_match_disc INT UNSIGNED;
    DECLARE v_metric_disc INT UNSIGNED;
    DECLARE v_type VARCHAR(8);
    DECLARE v_min DECIMAL(12,3);
    DECLARE v_max DECIMAL(12,3);
    DECLARE v_code VARCHAR(30);
    DECLARE v_msg VARCHAR(255);

    SELECT t.discipline_id INTO v_match_disc
      FROM tournament_match m JOIN stage s ON s.stage_id = m.stage_id
      JOIN tournament t ON t.tournament_id = s.tournament_id
     WHERE m.match_id = p_match_id;
    SELECT discipline_id, value_type, min_value, max_value, code
      INTO v_metric_disc, v_type, v_min, v_max, v_code
      FROM metric_definition WHERE metric_id = p_metric_id;

    IF v_metric_disc <> v_match_disc THEN
        SET v_msg = CONCAT('NX030 Metric "', v_code, '" does not belong to the discipline of this match');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
    IF v_type = 'INTEGER' AND p_value <> FLOOR(p_value) THEN
        SET v_msg = CONCAT('NX031 Metric "', v_code, '" only accepts whole numbers');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
    IF p_value < v_min OR (v_max IS NOT NULL AND p_value > v_max) THEN
        SET v_msg = CONCAT('NX031 Value for "', v_code, '" is out of range');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_stat_bi $$
CREATE TRIGGER trg_stat_bi BEFORE INSERT ON player_match_stat FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(NEW.match_id);
    CALL nx_check_stat(NEW.match_id, NEW.metric_id, NEW.value);
END $$

DROP TRIGGER IF EXISTS trg_stat_bu $$
CREATE TRIGGER trg_stat_bu BEFORE UPDATE ON player_match_stat FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
    CALL nx_assert_match_open(NEW.match_id);
    CALL nx_check_stat(NEW.match_id, NEW.metric_id, NEW.value);
END $$

DROP TRIGGER IF EXISTS trg_stat_bd $$
CREATE TRIGGER trg_stat_bd BEFORE DELETE ON player_match_stat FOR EACH ROW
BEGIN
    CALL nx_assert_match_open(OLD.match_id);
END $$

-- =============================================================================
-- Temporal rosters: contract, contract_athlete, contract_esport, transfer
-- =============================================================================
DROP PROCEDURE IF EXISTS nx_check_contract $$
CREATE PROCEDURE nx_check_contract(IN p_contract_id INT UNSIGNED, IN p_player INT UNSIGNED,
                                   IN p_team INT UNSIGNED, IN p_start DATE, IN p_end DATE)
    READS SQL DATA
BEGIN
    DECLARE v_player_kind VARCHAR(10);
    DECLARE v_disc_kind VARCHAR(10);
    DECLARE v_disc INT UNSIGNED;
    DECLARE v_conflict INT UNSIGNED;
    DECLARE v_msg VARCHAR(255);

    SELECT kind INTO v_player_kind FROM player WHERE person_id = p_player;
    SELECT d.kind, d.discipline_id INTO v_disc_kind, v_disc
      FROM team t JOIN discipline d ON d.discipline_id = t.discipline_id WHERE t.team_id = p_team;
    IF (v_player_kind = 'ATHLETE' AND v_disc_kind <> 'PHYSICAL')
        OR (v_player_kind = 'ESPORT' AND v_disc_kind <> 'ESPORT') THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX040 Athletes sign with physical-sport teams, esports players with esports teams';
    END IF;

    -- NX041: one active contract per player and discipline at any date
    SELECT c.contract_id INTO v_conflict
      FROM contract c JOIN team t ON t.team_id = c.team_id
     WHERE c.player_id = p_player AND t.discipline_id = v_disc
       AND c.contract_id <> IFNULL(p_contract_id, 0)
       AND c.start_date <= IFNULL(p_end, '9999-12-31')
       AND IFNULL(c.end_date, '9999-12-31') >= p_start
     LIMIT 1;
    IF v_conflict IS NOT NULL THEN
        SET v_msg = CONCAT('NX041 Player already has an overlapping contract in this discipline (#', v_conflict, ')');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_contract_bi $$
CREATE TRIGGER trg_contract_bi BEFORE INSERT ON contract FOR EACH ROW
BEGIN
    CALL nx_check_contract(NULL, NEW.player_id, NEW.team_id, NEW.start_date, NEW.end_date);
END $$

DROP TRIGGER IF EXISTS trg_contract_bu $$
CREATE TRIGGER trg_contract_bu BEFORE UPDATE ON contract FOR EACH ROW
BEGIN
    IF NEW.player_id <> OLD.player_id OR NEW.team_id <> OLD.team_id THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX042 Player and team of a contract cannot change; end it and sign a new one';
    END IF;
    CALL nx_check_contract(NEW.contract_id, NEW.player_id, NEW.team_id, NEW.start_date, NEW.end_date);
END $$

DROP TRIGGER IF EXISTS trg_contract_bd $$
CREATE TRIGGER trg_contract_bd BEFORE DELETE ON contract FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'NX042 Contracts are history and are never deleted; set an end_date instead';
END $$

DROP PROCEDURE IF EXISTS nx_check_contract_athlete $$
CREATE PROCEDURE nx_check_contract_athlete(IN p_contract INT UNSIGNED, IN p_jersey TINYINT UNSIGNED,
                                           IN p_position INT UNSIGNED)
    READS SQL DATA
BEGIN
    DECLARE v_team INT UNSIGNED;
    DECLARE v_start DATE;
    DECLARE v_end DATE;
    DECLARE v_kind VARCHAR(10);
    DECLARE v_msg VARCHAR(255);

    SELECT c.team_id, c.start_date, c.end_date, p.kind INTO v_team, v_start, v_end, v_kind
      FROM contract c JOIN player p ON p.person_id = c.player_id WHERE c.contract_id = p_contract;
    IF v_kind <> 'ATHLETE' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX040 Jersey/position details are for athletes only';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM sport_position sp JOIN team t ON t.discipline_id = sp.discipline_id
                    WHERE sp.position_id = p_position AND t.team_id = v_team) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX044 Position does not belong to the team''s sport';
    END IF;
    IF EXISTS (
        SELECT 1 FROM contract c JOIN contract_athlete ca ON ca.contract_id = c.contract_id
         WHERE c.team_id = v_team AND ca.jersey_number = p_jersey AND c.contract_id <> p_contract
           AND c.start_date <= IFNULL(v_end, '9999-12-31')
           AND IFNULL(c.end_date, '9999-12-31') >= v_start) THEN
        SET v_msg = CONCAT('NX043 Jersey number ', p_jersey, ' is already taken in this team for that period');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_ca_bi $$
CREATE TRIGGER trg_ca_bi BEFORE INSERT ON contract_athlete FOR EACH ROW
BEGIN
    CALL nx_check_contract_athlete(NEW.contract_id, NEW.jersey_number, NEW.position_id);
END $$

DROP TRIGGER IF EXISTS trg_ca_bu $$
CREATE TRIGGER trg_ca_bu BEFORE UPDATE ON contract_athlete FOR EACH ROW
BEGIN
    CALL nx_check_contract_athlete(NEW.contract_id, NEW.jersey_number, NEW.position_id);
END $$

DROP PROCEDURE IF EXISTS nx_check_contract_esport $$
CREATE PROCEDURE nx_check_contract_esport(IN p_contract INT UNSIGNED, IN p_role INT UNSIGNED)
    READS SQL DATA
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM contract c
          JOIN player p ON p.person_id = c.player_id AND p.kind = 'ESPORT'
          JOIN team t ON t.team_id = c.team_id
          JOIN esport_role r ON r.discipline_id = t.discipline_id
         WHERE c.contract_id = p_contract AND r.role_id = p_role) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX044 In-game role does not belong to the team''s game (or player is not an esports player)';
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_ce_bi $$
CREATE TRIGGER trg_ce_bi BEFORE INSERT ON contract_esport FOR EACH ROW
BEGIN
    CALL nx_check_contract_esport(NEW.contract_id, NEW.role_id);
END $$

DROP TRIGGER IF EXISTS trg_ce_bu $$
CREATE TRIGGER trg_ce_bu BEFORE UPDATE ON contract_esport FOR EACH ROW
BEGIN
    CALL nx_check_contract_esport(NEW.contract_id, NEW.role_id);
END $$

DROP PROCEDURE IF EXISTS nx_check_transfer $$
CREATE PROCEDURE nx_check_transfer(IN p_from INT UNSIGNED, IN p_to INT UNSIGNED, IN p_date DATE)
    READS SQL DATA
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM contract f JOIN contract t ON t.player_id = f.player_id
         WHERE f.contract_id = p_from AND t.contract_id = p_to
           AND f.team_id <> t.team_id
           AND f.end_date IS NOT NULL AND f.end_date <= t.start_date
           AND p_date BETWEEN f.start_date AND t.start_date) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX045 Invalid transfer: contracts must be consecutive, same player, different teams';
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_transfer_bi $$
CREATE TRIGGER trg_transfer_bi BEFORE INSERT ON transfer FOR EACH ROW
BEGIN
    CALL nx_check_transfer(NEW.from_contract_id, NEW.to_contract_id, NEW.transfer_date);
END $$

DROP TRIGGER IF EXISTS trg_transfer_bu $$
CREATE TRIGGER trg_transfer_bu BEFORE UPDATE ON transfer FOR EACH ROW
BEGIN
    CALL nx_check_transfer(NEW.from_contract_id, NEW.to_contract_id, NEW.transfer_date);
END $$

-- =============================================================================
-- Tournament entries, seeds, prizes, accounts
-- =============================================================================
DROP TRIGGER IF EXISTS trg_entry_bi $$
CREATE TRIGGER trg_entry_bi BEFORE INSERT ON tournament_entry FOR EACH ROW
BEGIN
    IF NOT EXISTS (SELECT 1 FROM tournament t JOIN team tm ON tm.discipline_id = t.discipline_id
                    WHERE t.tournament_id = NEW.tournament_id AND tm.team_id = NEW.team_id) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX050 Team discipline differs from the tournament discipline';
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_seed_bi $$
CREATE TRIGGER trg_seed_bi BEFORE INSERT ON stage_seed FOR EACH ROW
BEGIN
    IF NOT EXISTS (SELECT 1 FROM stage s JOIN tournament_entry e ON e.tournament_id = s.tournament_id
                    WHERE s.stage_id = NEW.stage_id AND e.team_id = NEW.team_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX051 Team is not entered in this tournament';
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_prize_bi $$
CREATE TRIGGER trg_prize_bi BEFORE INSERT ON prize_distribution FOR EACH ROW
BEGIN
    IF (SELECT IFNULL(SUM(share_pct), 0) FROM prize_distribution
         WHERE tournament_id = NEW.tournament_id) + NEW.share_pct > 100 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX060 Prize shares of a tournament cannot exceed 100 %';
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_prize_bu $$
CREATE TRIGGER trg_prize_bu BEFORE UPDATE ON prize_distribution FOR EACH ROW
BEGIN
    IF (SELECT IFNULL(SUM(share_pct), 0) FROM prize_distribution
         WHERE tournament_id = NEW.tournament_id
           AND NOT (tournament_id = OLD.tournament_id AND placement = OLD.placement)) + NEW.share_pct > 100 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX060 Prize shares of a tournament cannot exceed 100 %';
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_user_bi $$
CREATE TRIGGER trg_user_bi BEFORE INSERT ON app_user FOR EACH ROW
BEGIN
    IF NEW.role = 'REFEREE' AND NOT EXISTS (SELECT 1 FROM official WHERE person_id = NEW.person_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX070 A referee account must be linked to an official';
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_user_bu $$
CREATE TRIGGER trg_user_bu BEFORE UPDATE ON app_user FOR EACH ROW
BEGIN
    IF NEW.role = 'REFEREE' AND NOT EXISTS (SELECT 1 FROM official WHERE person_id = NEW.person_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX070 A referee account must be linked to an official';
    END IF;
END $$

-- =============================================================================
-- AUDIT LOG (AFTER triggers). Rows of certified matches cannot reach these
-- triggers for UPDATE/DELETE because the BEFORE triggers reject them first,
-- so the log contains exactly the pre-certification history of every match.
-- =============================================================================
DROP TRIGGER IF EXISTS trg_match_ai $$
CREATE TRIGGER trg_match_ai AFTER INSERT ON tournament_match FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('tournament_match', NEW.match_id, NEW.match_id, 'INSERT', NULL,
            JSON_OBJECT('stage_id', NEW.stage_id, 'venue_id', NEW.venue_id, 'start', NEW.scheduled_start,
                        'end', NEW.scheduled_end, 'status', NEW.status),
            @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_match_au $$
CREATE TRIGGER trg_match_au AFTER UPDATE ON tournament_match FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('tournament_match', NEW.match_id, NEW.match_id, 'UPDATE',
            JSON_OBJECT('venue_id', OLD.venue_id, 'start', OLD.scheduled_start, 'end', OLD.scheduled_end,
                        'status', OLD.status, 'winner_slot', OLD.winner_slot, 'outcome', OLD.outcome),
            JSON_OBJECT('venue_id', NEW.venue_id, 'start', NEW.scheduled_start, 'end', NEW.scheduled_end,
                        'status', NEW.status, 'winner_slot', NEW.winner_slot, 'outcome', NEW.outcome,
                        'certified_by', NEW.certified_by),
            @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_match_ad $$
CREATE TRIGGER trg_match_ad AFTER DELETE ON tournament_match FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('tournament_match', OLD.match_id, OLD.match_id, 'DELETE',
            JSON_OBJECT('stage_id', OLD.stage_id, 'venue_id', OLD.venue_id, 'start', OLD.scheduled_start,
                        'status', OLD.status),
            NULL, @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_mp_ai $$
CREATE TRIGGER trg_mp_ai AFTER INSERT ON match_participant FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('match_participant', CONCAT(NEW.match_id, '/', NEW.slot), NEW.match_id, 'INSERT', NULL,
            JSON_OBJECT('slot', NEW.slot, 'team_id', NEW.team_id), @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_mp_au $$
CREATE TRIGGER trg_mp_au AFTER UPDATE ON match_participant FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('match_participant', CONCAT(NEW.match_id, '/', NEW.slot), NEW.match_id, 'UPDATE',
            JSON_OBJECT('slot', OLD.slot, 'team_id', OLD.team_id),
            JSON_OBJECT('slot', NEW.slot, 'team_id', NEW.team_id), @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_mp_ad $$
CREATE TRIGGER trg_mp_ad AFTER DELETE ON match_participant FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('match_participant', CONCAT(OLD.match_id, '/', OLD.slot), OLD.match_id, 'DELETE',
            JSON_OBJECT('slot', OLD.slot, 'team_id', OLD.team_id), NULL, @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_seg_ai $$
CREATE TRIGGER trg_seg_ai AFTER INSERT ON match_segment FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('match_segment', CONCAT(NEW.match_id, '/', NEW.segment_number), NEW.match_id, 'INSERT', NULL,
            JSON_OBJECT('segment_number', NEW.segment_number, 'label', NEW.label), @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_seg_au $$
CREATE TRIGGER trg_seg_au AFTER UPDATE ON match_segment FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('match_segment', CONCAT(NEW.match_id, '/', NEW.segment_number), NEW.match_id, 'UPDATE',
            JSON_OBJECT('label', OLD.label, 'started_at', OLD.started_at, 'ended_at', OLD.ended_at),
            JSON_OBJECT('label', NEW.label, 'started_at', NEW.started_at, 'ended_at', NEW.ended_at),
            @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_seg_ad $$
CREATE TRIGGER trg_seg_ad AFTER DELETE ON match_segment FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('match_segment', CONCAT(OLD.match_id, '/', OLD.segment_number), OLD.match_id, 'DELETE',
            JSON_OBJECT('segment_number', OLD.segment_number, 'label', OLD.label), NULL, @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_score_ai $$
CREATE TRIGGER trg_score_ai AFTER INSERT ON segment_score FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('segment_score', CONCAT(NEW.match_id, '/', NEW.segment_number, '/', NEW.slot), NEW.match_id,
            'INSERT', NULL, JSON_OBJECT('points', NEW.points), @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_score_au $$
CREATE TRIGGER trg_score_au AFTER UPDATE ON segment_score FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('segment_score', CONCAT(NEW.match_id, '/', NEW.segment_number, '/', NEW.slot), NEW.match_id,
            'UPDATE', JSON_OBJECT('points', OLD.points), JSON_OBJECT('points', NEW.points), @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_score_ad $$
CREATE TRIGGER trg_score_ad AFTER DELETE ON segment_score FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('segment_score', CONCAT(OLD.match_id, '/', OLD.segment_number, '/', OLD.slot), OLD.match_id,
            'DELETE', JSON_OBJECT('points', OLD.points), NULL, @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_lineup_ai $$
CREATE TRIGGER trg_lineup_ai AFTER INSERT ON match_lineup FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('match_lineup', CONCAT(NEW.match_id, '/', NEW.person_id), NEW.match_id, 'INSERT', NULL,
            JSON_OBJECT('person_id', NEW.person_id, 'slot', NEW.slot, 'is_starter', NEW.is_starter),
            @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_lineup_au $$
CREATE TRIGGER trg_lineup_au AFTER UPDATE ON match_lineup FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('match_lineup', CONCAT(NEW.match_id, '/', NEW.person_id), NEW.match_id, 'UPDATE',
            JSON_OBJECT('slot', OLD.slot, 'is_starter', OLD.is_starter),
            JSON_OBJECT('slot', NEW.slot, 'is_starter', NEW.is_starter), @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_lineup_ad $$
CREATE TRIGGER trg_lineup_ad AFTER DELETE ON match_lineup FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('match_lineup', CONCAT(OLD.match_id, '/', OLD.person_id), OLD.match_id, 'DELETE',
            JSON_OBJECT('person_id', OLD.person_id, 'slot', OLD.slot), NULL, @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_oa_ai $$
CREATE TRIGGER trg_oa_ai AFTER INSERT ON official_assignment FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('official_assignment', CONCAT(NEW.match_id, '/', NEW.person_id), NEW.match_id, 'INSERT', NULL,
            JSON_OBJECT('person_id', NEW.person_id, 'duty', NEW.duty), @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_oa_au $$
CREATE TRIGGER trg_oa_au AFTER UPDATE ON official_assignment FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('official_assignment', CONCAT(NEW.match_id, '/', NEW.person_id), NEW.match_id, 'UPDATE',
            JSON_OBJECT('person_id', OLD.person_id, 'duty', OLD.duty),
            JSON_OBJECT('person_id', NEW.person_id, 'duty', NEW.duty), @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_oa_ad $$
CREATE TRIGGER trg_oa_ad AFTER DELETE ON official_assignment FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('official_assignment', CONCAT(OLD.match_id, '/', OLD.person_id), OLD.match_id, 'DELETE',
            JSON_OBJECT('person_id', OLD.person_id, 'duty', OLD.duty), NULL, @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_event_ai $$
CREATE TRIGGER trg_event_ai AFTER INSERT ON match_event FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('match_event', NEW.event_id, NEW.match_id, 'INSERT', NULL,
            JSON_OBJECT('event_type', NEW.event_type, 'person_id', NEW.person_id, 'slot', NEW.slot,
                        'segment', NEW.segment_number, 'clock', NEW.game_clock, 'recorded_by', NEW.recorded_by),
            @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_event_au $$
CREATE TRIGGER trg_event_au AFTER UPDATE ON match_event FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('match_event', NEW.event_id, NEW.match_id, 'UPDATE',
            JSON_OBJECT('event_type', OLD.event_type, 'person_id', OLD.person_id, 'clock', OLD.game_clock,
                        'note', OLD.note),
            JSON_OBJECT('event_type', NEW.event_type, 'person_id', NEW.person_id, 'clock', NEW.game_clock,
                        'note', NEW.note),
            @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_event_ad $$
CREATE TRIGGER trg_event_ad AFTER DELETE ON match_event FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('match_event', OLD.event_id, OLD.match_id, 'DELETE',
            JSON_OBJECT('event_type', OLD.event_type, 'person_id', OLD.person_id), NULL, @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_stat_ai $$
CREATE TRIGGER trg_stat_ai AFTER INSERT ON player_match_stat FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('player_match_stat', CONCAT(NEW.match_id, '/', NEW.person_id, '/', NEW.metric_id), NEW.match_id,
            'INSERT', NULL, JSON_OBJECT('value', NEW.value), @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_stat_au $$
CREATE TRIGGER trg_stat_au AFTER UPDATE ON player_match_stat FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('player_match_stat', CONCAT(NEW.match_id, '/', NEW.person_id, '/', NEW.metric_id), NEW.match_id,
            'UPDATE', JSON_OBJECT('value', OLD.value), JSON_OBJECT('value', NEW.value), @app_user_id, USER()) $$

DROP TRIGGER IF EXISTS trg_stat_ad $$
CREATE TRIGGER trg_stat_ad AFTER DELETE ON player_match_stat FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('player_match_stat', CONCAT(OLD.match_id, '/', OLD.person_id, '/', OLD.metric_id), OLD.match_id,
            'DELETE', JSON_OBJECT('value', OLD.value), NULL, @app_user_id, USER()) $$

-- The audit log itself is append-only.
DROP TRIGGER IF EXISTS trg_audit_bu $$
CREATE TRIGGER trg_audit_bu BEFORE UPDATE ON audit_log FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX020 The audit log is append-only';
END $$

DROP TRIGGER IF EXISTS trg_audit_bd $$
CREATE TRIGGER trg_audit_bd BEFORE DELETE ON audit_log FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX020 The audit log is append-only';
END $$

DELIMITER ;
