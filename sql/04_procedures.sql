-- =============================================================================
-- NexusArena - 04_procedures.sql
-- Bracket generation, certification/advancement, standings and reports.
--
-- Procedures do NOT open or commit transactions themselves: the caller
-- (Flask, a test, or the mysql client) controls the transaction, so a failing
-- trigger inside a generator can be rolled back as a whole.
-- =============================================================================
USE nexusarena;

DELIMITER $$

-- -----------------------------------------------------------------------------
-- nx_next_slot: first start >= p_start where a match of p_minutes fits the
-- venue (arena opening hours, no overlap with existing bookings).
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS nx_next_slot $$
CREATE PROCEDURE nx_next_slot(IN p_venue INT UNSIGNED, IN p_minutes INT, INOUT p_start DATETIME)
    READS SQL DATA
BEGIN
    DECLARE v_kind VARCHAR(10);
    DECLARE v_open TIME;
    DECLARE v_close TIME;
    DECLARE v_conflict_end DATETIME;
    DECLARE v_guard INT DEFAULT 0;

    SELECT kind INTO v_kind FROM venue WHERE venue_id = p_venue;

    slot_loop: WHILE v_guard < 2000 DO
        SET v_guard = v_guard + 1;
        IF v_kind = 'ARENA' THEN
            SET v_open = NULL;
            SET v_close = NULL;
            SELECT open_time, close_time INTO v_open, v_close
              FROM arena_opening_hours WHERE venue_id = p_venue AND day_of_week = DAYOFWEEK(p_start);
            IF v_open IS NULL
               OR DATE(p_start + INTERVAL p_minutes MINUTE) <> DATE(p_start)
               OR TIME(p_start + INTERVAL p_minutes MINUTE) > v_close THEN
                SET p_start = TIMESTAMP(DATE(p_start) + INTERVAL 1 DAY);
                ITERATE slot_loop;
            END IF;
            IF TIME(p_start) < v_open THEN
                SET p_start = TIMESTAMP(DATE(p_start), v_open);
                ITERATE slot_loop;
            END IF;
        END IF;
        SET v_conflict_end = NULL;
        SELECT MAX(scheduled_end) INTO v_conflict_end
          FROM tournament_match
         WHERE venue_id = p_venue AND status <> 'CANCELLED'
           AND scheduled_start < p_start + INTERVAL p_minutes MINUTE
           AND scheduled_end > p_start;
        IF v_conflict_end IS NOT NULL THEN
            SET p_start = v_conflict_end;
            ITERATE slot_loop;
        END IF;
        LEAVE slot_loop;
    END WHILE slot_loop;
END $$

-- -----------------------------------------------------------------------------
-- nx_add_match: schedule + insert one match with two (empty) sides.
-- p_cursor advances to the end of the created match.
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS nx_add_match $$
CREATE PROCEDURE nx_add_match(IN p_stage INT UNSIGNED, IN p_bracket VARCHAR(11), IN p_round INT,
                              IN p_pos INT, IN p_venue INT UNSIGNED, IN p_minutes INT,
                              INOUT p_cursor DATETIME, OUT p_match_id INT UNSIGNED)
    MODIFIES SQL DATA
BEGIN
    CALL nx_next_slot(p_venue, p_minutes, p_cursor);
    INSERT INTO tournament_match (stage_id, bracket, round_number, bracket_position, venue_id,
                                  scheduled_start, scheduled_end)
    VALUES (p_stage, p_bracket, p_round, p_pos, p_venue, p_cursor, p_cursor + INTERVAL p_minutes MINUTE);
    SET p_match_id = LAST_INSERT_ID();
    INSERT INTO match_participant (match_id, slot, team_id) VALUES (p_match_id, 1, NULL), (p_match_id, 2, NULL);
    SET p_cursor = p_cursor + INTERVAL p_minutes MINUTE;
END $$

-- Helper: team holding a given seed in a stage.
DROP PROCEDURE IF EXISTS nx_team_by_seed $$
CREATE PROCEDURE nx_team_by_seed(IN p_stage INT UNSIGNED, IN p_seed INT, OUT p_team INT UNSIGNED)
    READS SQL DATA
BEGIN
    SET p_team = NULL;
    SELECT team_id INTO p_team FROM stage_seed WHERE stage_id = p_stage AND seed = p_seed;
END $$

-- Helper: fill side p_slot of match (stage, bracket, round, pos) with a team.
DROP PROCEDURE IF EXISTS nx_place_team $$
CREATE PROCEDURE nx_place_team(IN p_stage INT UNSIGNED, IN p_bracket VARCHAR(11), IN p_round INT,
                               IN p_pos INT, IN p_slot INT, IN p_team INT UNSIGNED)
    MODIFIES SQL DATA
BEGIN
    UPDATE match_participant p
      JOIN tournament_match m ON m.match_id = p.match_id
       SET p.team_id = p_team
     WHERE m.stage_id = p_stage AND m.bracket = p_bracket AND m.round_number = p_round
       AND m.bracket_position = p_pos AND p.slot = p_slot;
END $$

-- -----------------------------------------------------------------------------
-- ROUND ROBIN - circle method. With an odd number of teams a virtual team is
-- added and whoever meets it has a bye that round.
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_gen_round_robin $$
CREATE PROCEDURE sp_gen_round_robin(IN p_stage INT UNSIGNED, IN p_start DATETIME,
                                    IN p_minutes INT, IN p_venue INT UNSIGNED, IN p_gap_days INT)
    MODIFIES SQL DATA
BEGIN
    DECLARE v_n INT;
    DECLARE v_np INT;           -- n rounded up to even
    DECLARE v_m INT;            -- rotating positions
    DECLARE v_r INT DEFAULT 0;
    DECLARE v_i INT;
    DECLARE v_a INT;
    DECLARE v_b INT;
    DECLARE v_tmp INT;
    DECLARE v_pos INT;
    DECLARE v_team_a INT UNSIGNED;
    DECLARE v_team_b INT UNSIGNED;
    DECLARE v_match INT UNSIGNED;
    DECLARE v_cursor DATETIME;

    SET v_cursor = p_start;
    SELECT COUNT(*) INTO v_n FROM stage_seed WHERE stage_id = p_stage;
    SET v_np = v_n + MOD(v_n, 2);
    SET v_m = v_np - 1;

    WHILE v_r < v_m DO
        SET v_cursor = GREATEST(v_cursor, p_start + INTERVAL (v_r * IFNULL(p_gap_days, 0)) DAY);
        SET v_pos = 0;
        SET v_i = 0;
        WHILE v_i < v_np / 2 DO
            IF v_i = 0 THEN
                SET v_a = v_m;            -- fixed position (seed v_np)
                SET v_b = v_r;
                IF MOD(v_r, 2) = 1 THEN   -- alternate sides of the fixed team
                    SET v_tmp = v_a; SET v_a = v_b; SET v_b = v_tmp;
                END IF;
            ELSE
                SET v_a = MOD(v_r + v_i, v_m);
                SET v_b = MOD(v_r + v_m - v_i, v_m);
            END IF;
            -- positions 0..m-1 hold seeds 1..m, position m holds seed v_np
            IF v_a + 1 <= v_n AND v_b + 1 <= v_n THEN
                SET v_pos = v_pos + 1;
                CALL nx_team_by_seed(p_stage, v_a + 1, v_team_a);
                CALL nx_team_by_seed(p_stage, v_b + 1, v_team_b);
                CALL nx_add_match(p_stage, 'GROUP', v_r + 1, v_pos, p_venue, p_minutes, v_cursor, v_match);
                UPDATE match_participant SET team_id = v_team_a WHERE match_id = v_match AND slot = 1;
                UPDATE match_participant SET team_id = v_team_b WHERE match_id = v_match AND slot = 2;
            END IF;
            SET v_i = v_i + 1;
        END WHILE;
        SET v_r = v_r + 1;
    END WHILE;
END $$

-- -----------------------------------------------------------------------------
-- nx_seed_order: fills temporary table nx_order(pos, seed) with the standard
-- bracket order for p_size slots (1 v 8, 4 v 5, 2 v 7, 3 v 6 for 8 slots), so
-- the top seeds can only meet in the latest possible round.
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS nx_seed_order $$
CREATE PROCEDURE nx_seed_order(IN p_size INT)
    MODIFIES SQL DATA
BEGIN
    DECLARE v_len INT DEFAULT 1;
    DROP TEMPORARY TABLE IF EXISTS nx_order;
    DROP TEMPORARY TABLE IF EXISTS nx_order_next;
    CREATE TEMPORARY TABLE nx_order (pos INT PRIMARY KEY, seed INT) ENGINE = MEMORY;
    CREATE TEMPORARY TABLE nx_order_next (pos INT PRIMARY KEY, seed INT) ENGINE = MEMORY;
    INSERT INTO nx_order VALUES (1, 1);
    WHILE v_len < p_size DO
        -- each seed s is paired with (2*len + 1 - s)
        INSERT INTO nx_order_next SELECT pos * 2 - 1, seed FROM nx_order;
        INSERT INTO nx_order_next SELECT pos * 2, 2 * v_len + 1 - seed FROM nx_order;
        DELETE FROM nx_order;
        INSERT INTO nx_order SELECT pos, seed FROM nx_order_next;
        DELETE FROM nx_order_next;
        SET v_len = v_len * 2;
    END WHILE;
    DROP TEMPORARY TABLE nx_order_next;
END $$

-- -----------------------------------------------------------------------------
-- SINGLE ELIMINATION for any n >= 2. The bracket is padded to the next power
-- of two; top seeds receive byes and go straight into round 2.
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_gen_single_elim $$
CREATE PROCEDURE sp_gen_single_elim(IN p_stage INT UNSIGNED, IN p_start DATETIME,
                                    IN p_minutes INT, IN p_venue INT UNSIGNED, IN p_gap_days INT)
    MODIFIES SQL DATA
BEGIN
    DECLARE v_n INT;
    DECLARE v_size INT DEFAULT 1;
    DECLARE v_rounds INT DEFAULT 0;
    DECLARE v_r INT;
    DECLARE v_k INT;
    DECLARE v_cnt INT;
    DECLARE v_seed_a INT;
    DECLARE v_seed_b INT;
    DECLARE v_team_a INT UNSIGNED;
    DECLARE v_team_b INT UNSIGNED;
    DECLARE v_match INT UNSIGNED;
    DECLARE v_cursor DATETIME;

    SET v_cursor = p_start;
    SELECT COUNT(*) INTO v_n FROM stage_seed WHERE stage_id = p_stage;
    WHILE v_size < v_n DO
        SET v_size = v_size * 2;
        SET v_rounds = v_rounds + 1;
    END WHILE;
    CALL nx_seed_order(v_size);

    -- 1) create matches round by round (chronological), skipping bye matches
    SET v_r = 1;
    WHILE v_r <= v_rounds DO
        SET v_cursor = GREATEST(v_cursor, p_start + INTERVAL ((v_r - 1) * IFNULL(p_gap_days, 0)) DAY);
        SET v_cnt = v_size DIV POW(2, v_r);
        SET v_k = 1;
        WHILE v_k <= v_cnt DO
            IF v_r = 1 THEN
                SELECT seed INTO v_seed_a FROM nx_order WHERE pos = 2 * v_k - 1;
                SELECT seed INTO v_seed_b FROM nx_order WHERE pos = 2 * v_k;
                IF v_seed_b <= v_n THEN
                    CALL nx_add_match(p_stage, 'UPPER', 1, v_k, p_venue, p_minutes, v_cursor, v_match);
                END IF;
            ELSE
                CALL nx_add_match(p_stage, 'UPPER', v_r, v_k, p_venue, p_minutes, v_cursor, v_match);
            END IF;
            SET v_k = v_k + 1;
        END WHILE;
        SET v_r = v_r + 1;
    END WHILE;

    -- 2) wiring: winner of (r, k) -> (r+1, ceil(k/2)), slot 1 if k odd else 2
    UPDATE tournament_match m
      JOIN tournament_match nx ON nx.stage_id = m.stage_id AND nx.bracket = 'UPPER'
                              AND nx.round_number = m.round_number + 1
                              AND nx.bracket_position = (m.bracket_position + 1) DIV 2
       SET m.winner_to_match_id = nx.match_id,
           m.winner_to_slot = 2 - MOD(m.bracket_position, 2)
     WHERE m.stage_id = p_stage AND m.bracket = 'UPPER';

    -- 3) place teams: round 1 from the seeding order; byes go to round 2
    SET v_k = 1;
    WHILE v_k <= v_size DIV 2 DO
        SELECT seed INTO v_seed_a FROM nx_order WHERE pos = 2 * v_k - 1;
        SELECT seed INTO v_seed_b FROM nx_order WHERE pos = 2 * v_k;
        CALL nx_team_by_seed(p_stage, v_seed_a, v_team_a);
        IF v_seed_b <= v_n THEN
            CALL nx_team_by_seed(p_stage, v_seed_b, v_team_b);
            CALL nx_place_team(p_stage, 'UPPER', 1, v_k, 1, v_team_a);
            CALL nx_place_team(p_stage, 'UPPER', 1, v_k, 2, v_team_b);
        ELSE
            CALL nx_place_team(p_stage, 'UPPER', 2, (v_k + 1) DIV 2, 2 - MOD(v_k, 2), v_team_a);
        END IF;
        SET v_k = v_k + 1;
    END WHILE;
    DROP TEMPORARY TABLE IF EXISTS nx_order;
END $$

-- -----------------------------------------------------------------------------
-- DOUBLE ELIMINATION for n = 4, 8, 16, 32 (power of two).
--   Upper bracket  : R = log2(n) rounds.
--   Lower bracket  : 2(R-1) rounds. Odd LB rounds pair LB survivors, even LB
--                    rounds bring in the losers dropping from the upper bracket
--                    (in reversed order to delay rematches).
--   Grand final    : UB champion (slot 1) vs LB champion (slot 2), no reset.
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_gen_double_elim $$
CREATE PROCEDURE sp_gen_double_elim(IN p_stage INT UNSIGNED, IN p_start DATETIME,
                                    IN p_minutes INT, IN p_venue INT UNSIGNED, IN p_gap_days INT)
    MODIFIES SQL DATA
BEGIN
    DECLARE v_n INT;
    DECLARE v_size INT DEFAULT 1;
    DECLARE v_rounds INT DEFAULT 0;
    DECLARE v_r INT;
    DECLARE v_k INT;
    DECLARE v_lb INT;
    DECLARE v_seed_a INT;
    DECLARE v_seed_b INT;
    DECLARE v_team_a INT UNSIGNED;
    DECLARE v_team_b INT UNSIGNED;
    DECLARE v_match INT UNSIGNED;
    DECLARE v_cursor DATETIME;

    SET v_cursor = p_start;
    SELECT COUNT(*) INTO v_n FROM stage_seed WHERE stage_id = p_stage;
    WHILE v_size < v_n DO
        SET v_size = v_size * 2;
        SET v_rounds = v_rounds + 1;
    END WHILE;
    IF v_size <> v_n OR v_n < 4 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX080 Double elimination needs 4, 8, 16 or 32 seeded teams';
    END IF;

    -- 1) create matches in playing order: UB1, then (UB r, LB 2r-3, LB 2r-2) ...
    SET v_k = 1;
    WHILE v_k <= v_n DIV 2 DO
        CALL nx_add_match(p_stage, 'UPPER', 1, v_k, p_venue, p_minutes, v_cursor, v_match);
        SET v_k = v_k + 1;
    END WHILE;
    SET v_r = 2;
    WHILE v_r <= v_rounds DO
        SET v_cursor = GREATEST(v_cursor, p_start + INTERVAL ((v_r - 1) * IFNULL(p_gap_days, 0)) DAY);
        SET v_k = 1;
        WHILE v_k <= v_n DIV POW(2, v_r) DO
            CALL nx_add_match(p_stage, 'UPPER', v_r, v_k, p_venue, p_minutes, v_cursor, v_match);
            SET v_k = v_k + 1;
        END WHILE;
        SET v_lb = 2 * v_r - 3;           -- odd LB round: n / 2^(r) matches
        SET v_k = 1;
        WHILE v_k <= v_n DIV POW(2, v_r) DO
            CALL nx_add_match(p_stage, 'LOWER', v_lb, v_k, p_venue, p_minutes, v_cursor, v_match);
            SET v_k = v_k + 1;
        END WHILE;
        SET v_lb = 2 * v_r - 2;           -- even LB round: same number of matches
        SET v_k = 1;
        WHILE v_k <= v_n DIV POW(2, v_r) DO
            CALL nx_add_match(p_stage, 'LOWER', v_lb, v_k, p_venue, p_minutes, v_cursor, v_match);
            SET v_k = v_k + 1;
        END WHILE;
        SET v_r = v_r + 1;
    END WHILE;
    SET v_cursor = GREATEST(v_cursor, p_start + INTERVAL (v_rounds * IFNULL(p_gap_days, 0)) DAY);
    CALL nx_add_match(p_stage, 'GRAND_FINAL', 1, 1, p_venue, p_minutes, v_cursor, v_match);

    -- 2) wiring ------------------------------------------------------------
    -- UB winners -> next UB round
    UPDATE tournament_match m
      JOIN tournament_match nx ON nx.stage_id = m.stage_id AND nx.bracket = 'UPPER'
                              AND nx.round_number = m.round_number + 1
                              AND nx.bracket_position = (m.bracket_position + 1) DIV 2
       SET m.winner_to_match_id = nx.match_id, m.winner_to_slot = 2 - MOD(m.bracket_position, 2)
     WHERE m.stage_id = p_stage AND m.bracket = 'UPPER';
    -- UB final winner -> grand final slot 1
    UPDATE tournament_match m
      JOIN tournament_match gf ON gf.stage_id = m.stage_id AND gf.bracket = 'GRAND_FINAL'
       SET m.winner_to_match_id = gf.match_id, m.winner_to_slot = 1
     WHERE m.stage_id = p_stage AND m.bracket = 'UPPER' AND m.round_number = v_rounds;
    -- UB round 1 losers -> LB round 1 (pairs)
    UPDATE tournament_match m
      JOIN tournament_match lb ON lb.stage_id = m.stage_id AND lb.bracket = 'LOWER' AND lb.round_number = 1
                              AND lb.bracket_position = (m.bracket_position + 1) DIV 2
       SET m.loser_to_match_id = lb.match_id, m.loser_to_slot = 2 - MOD(m.bracket_position, 2)
     WHERE m.stage_id = p_stage AND m.bracket = 'UPPER' AND m.round_number = 1;
    -- UB round r >= 2 losers -> LB round 2(r-1), reversed position, slot 2
    UPDATE tournament_match m
      JOIN tournament_match lb ON lb.stage_id = m.stage_id AND lb.bracket = 'LOWER'
                              AND lb.round_number = 2 * (m.round_number - 1)
                              AND lb.bracket_position = (v_n DIV POW(2, m.round_number)) + 1 - m.bracket_position
       SET m.loser_to_match_id = lb.match_id, m.loser_to_slot = 2
     WHERE m.stage_id = p_stage AND m.bracket = 'UPPER' AND m.round_number >= 2;
    -- LB odd round winners -> LB next (even) round, same position, slot 1
    UPDATE tournament_match m
      JOIN tournament_match lb ON lb.stage_id = m.stage_id AND lb.bracket = 'LOWER'
                              AND lb.round_number = m.round_number + 1
                              AND lb.bracket_position = m.bracket_position
       SET m.winner_to_match_id = lb.match_id, m.winner_to_slot = 1
     WHERE m.stage_id = p_stage AND m.bracket = 'LOWER' AND MOD(m.round_number, 2) = 1;
    -- LB even round winners (not the LB final) -> next odd round, paired
    UPDATE tournament_match m
      JOIN tournament_match lb ON lb.stage_id = m.stage_id AND lb.bracket = 'LOWER'
                              AND lb.round_number = m.round_number + 1
                              AND lb.bracket_position = (m.bracket_position + 1) DIV 2
       SET m.winner_to_match_id = lb.match_id, m.winner_to_slot = 2 - MOD(m.bracket_position, 2)
     WHERE m.stage_id = p_stage AND m.bracket = 'LOWER' AND MOD(m.round_number, 2) = 0
       AND m.round_number < 2 * (v_rounds - 1);
    -- LB final winner -> grand final slot 2
    UPDATE tournament_match m
      JOIN tournament_match gf ON gf.stage_id = m.stage_id AND gf.bracket = 'GRAND_FINAL'
       SET m.winner_to_match_id = gf.match_id, m.winner_to_slot = 2
     WHERE m.stage_id = p_stage AND m.bracket = 'LOWER' AND m.round_number = 2 * (v_rounds - 1);

    -- 3) seed the upper bracket ---------------------------------------------
    CALL nx_seed_order(v_size);
    SET v_k = 1;
    WHILE v_k <= v_n DIV 2 DO
        SELECT seed INTO v_seed_a FROM nx_order WHERE pos = 2 * v_k - 1;
        SELECT seed INTO v_seed_b FROM nx_order WHERE pos = 2 * v_k;
        CALL nx_team_by_seed(p_stage, v_seed_a, v_team_a);
        CALL nx_team_by_seed(p_stage, v_seed_b, v_team_b);
        CALL nx_place_team(p_stage, 'UPPER', 1, v_k, 1, v_team_a);
        CALL nx_place_team(p_stage, 'UPPER', 1, v_k, 2, v_team_b);
        SET v_k = v_k + 1;
    END WHILE;
    DROP TEMPORARY TABLE IF EXISTS nx_order;
END $$

-- -----------------------------------------------------------------------------
-- sp_generate_bracket: entry point used by the application.
--   p_minutes  : length of a match slot
--   p_gap_days : minimum days between consecutive rounds (0 = back to back)
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_generate_bracket $$
CREATE PROCEDURE sp_generate_bracket(IN p_stage INT UNSIGNED, IN p_start DATETIME,
                                     IN p_minutes INT, IN p_venue INT UNSIGNED, IN p_gap_days INT)
    MODIFIES SQL DATA
BEGIN
    DECLARE v_format VARCHAR(12);
    DECLARE v_n INT;
    DECLARE v_max INT;

    SELECT format INTO v_format FROM stage WHERE stage_id = p_stage;
    IF v_format IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX080 Unknown stage';
    END IF;
    IF EXISTS (SELECT 1 FROM tournament_match WHERE stage_id = p_stage) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX080 This stage already has matches';
    END IF;
    SELECT COUNT(*), MAX(seed) INTO v_n, v_max FROM stage_seed WHERE stage_id = p_stage;
    IF v_n < 2 OR v_max <> v_n THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX080 A stage needs at least 2 teams seeded 1..n without gaps';
    END IF;
    IF p_minutes IS NULL OR p_minutes < 10 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX080 Match slot must be at least 10 minutes';
    END IF;

    CASE v_format
        WHEN 'ROUND_ROBIN' THEN CALL sp_gen_round_robin(p_stage, p_start, p_minutes, p_venue, p_gap_days);
        WHEN 'SINGLE_ELIM' THEN CALL sp_gen_single_elim(p_stage, p_start, p_minutes, p_venue, p_gap_days);
        WHEN 'DOUBLE_ELIM' THEN CALL sp_gen_double_elim(p_stage, p_start, p_minutes, p_venue, p_gap_days);
    END CASE;
END $$

-- -----------------------------------------------------------------------------
-- sp_certify_match: the assigned referee certifies the result.
--   * winner computed from the derived score (v_match_score), or forced for a
--     forfeit with p_forfeit_winner_slot (1 or 2)
--   * the row becomes immutable (triggers NX020)
--   * winner / loser are advanced through the bracket wiring
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_certify_match $$
CREATE PROCEDURE sp_certify_match(IN p_match INT UNSIGNED, IN p_official INT UNSIGNED,
                                  IN p_forfeit_winner_slot TINYINT UNSIGNED)
    MODIFIES SQL DATA
BEGIN
    DECLARE v_status VARCHAR(10);
    DECLARE v_s1 INT;
    DECLARE v_s2 INT;
    DECLARE v_t1 INT UNSIGNED;
    DECLARE v_t2 INT UNSIGNED;
    DECLARE v_winner TINYINT UNSIGNED;
    DECLARE v_outcome VARCHAR(8);
    DECLARE v_allows_draw BOOLEAN;
    DECLARE v_format VARCHAR(12);
    DECLARE v_wto INT UNSIGNED;
    DECLARE v_wslot TINYINT UNSIGNED;
    DECLARE v_lto INT UNSIGNED;
    DECLARE v_lslot TINYINT UNSIGNED;

    SELECT status, winner_to_match_id, winner_to_slot, loser_to_match_id, loser_to_slot
      INTO v_status, v_wto, v_wslot, v_lto, v_lslot
      FROM tournament_match WHERE match_id = p_match FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX021 Unknown match';
    END IF;
    IF v_status = 'CERTIFIED' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX020 Match result is certified and can no longer be modified';
    END IF;
    IF v_status = 'CANCELLED' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX021 A cancelled match cannot be certified';
    END IF;

    SELECT MAX(CASE WHEN slot = 1 THEN score END), MAX(CASE WHEN slot = 2 THEN score END),
           MAX(CASE WHEN slot = 1 THEN team_id END), MAX(CASE WHEN slot = 2 THEN team_id END)
      INTO v_s1, v_s2, v_t1, v_t2
      FROM v_match_score WHERE match_id = p_match;
    SELECT allows_draw, format INTO v_allows_draw, v_format FROM v_match_context WHERE match_id = p_match;

    IF p_forfeit_winner_slot IS NOT NULL THEN
        SET v_winner = p_forfeit_winner_slot;
        SET v_outcome = 'FORFEIT';
    ELSEIF v_s1 > v_s2 THEN
        SET v_winner = 1;
        SET v_outcome = 'REGULAR';
    ELSEIF v_s2 > v_s1 THEN
        SET v_winner = 2;
        SET v_outcome = 'REGULAR';
    ELSEIF v_allows_draw AND v_format = 'ROUND_ROBIN' THEN
        SET v_winner = NULL;
        SET v_outcome = 'DRAW';
    ELSE
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX021 Scores are level: a decisive segment (overtime, extra map) is required';
    END IF;

    UPDATE tournament_match
       SET status = 'CERTIFIED', winner_slot = v_winner, outcome = v_outcome,
           certified_by = p_official, certified_at = NOW()
     WHERE match_id = p_match;

    IF v_wto IS NOT NULL THEN
        UPDATE match_participant SET team_id = IF(v_winner = 1, v_t1, v_t2)
         WHERE match_id = v_wto AND slot = v_wslot;
    END IF;
    IF v_lto IS NOT NULL THEN
        UPDATE match_participant SET team_id = IF(v_winner = 1, v_t2, v_t1)
         WHERE match_id = v_lto AND slot = v_lslot;
    END IF;
END $$

-- -----------------------------------------------------------------------------
-- sp_seed_from_standings: multi-tier tournaments. Seeds the top p_top teams of
-- a (round-robin) stage into a later stage, best first.
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_seed_from_standings $$
CREATE PROCEDURE sp_seed_from_standings(IN p_from_stage INT UNSIGNED, IN p_to_stage INT UNSIGNED, IN p_top INT)
    MODIFIES SQL DATA
BEGIN
    IF EXISTS (SELECT 1 FROM tournament_match WHERE stage_id = p_from_stage AND status <> 'CERTIFIED'
                                                AND status <> 'CANCELLED') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX080 The previous stage still has uncertified matches';
    END IF;
    INSERT INTO stage_seed (stage_id, team_id, seed)
    SELECT p_to_stage, team_id, rn
      FROM (SELECT team_id,
                   ROW_NUMBER() OVER (ORDER BY points DESC, score_diff DESC, score_for DESC, seed) AS rn
              FROM v_stage_standings WHERE stage_id = p_from_stage) ranked
     WHERE rn <= p_top;
END $$

-- -----------------------------------------------------------------------------
-- sp_finalize_tournament: computes final_standing and marks it FINISHED.
--   last stage, elimination: champion, then by how late a team was eliminated
--   last stage, round robin: by standings
--   teams that did not reach the last stage follow, by earlier standings
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_finalize_tournament $$
CREATE PROCEDURE sp_finalize_tournament(IN p_tournament INT UNSIGNED)
    MODIFIES SQL DATA
BEGIN
    DECLARE v_last_stage INT UNSIGNED;
    DECLARE v_format VARCHAR(12);

    SELECT stage_id, format INTO v_last_stage, v_format
      FROM stage WHERE tournament_id = p_tournament ORDER BY stage_order DESC LIMIT 1;
    IF EXISTS (SELECT 1 FROM tournament_match m JOIN stage s ON s.stage_id = m.stage_id
                WHERE s.tournament_id = p_tournament AND m.status NOT IN ('CERTIFIED', 'CANCELLED')) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NX080 All matches must be certified before finalizing';
    END IF;

    DELETE FROM final_standing WHERE tournament_id = p_tournament;

    DROP TEMPORARY TABLE IF EXISTS nx_rank;
    CREATE TEMPORARY TABLE nx_rank (team_id INT UNSIGNED PRIMARY KEY, k1 INT, k2 BIGINT, k3 INT, k4 INT);

    IF v_format = 'ROUND_ROBIN' THEN
        INSERT INTO nx_rank
        SELECT team_id, 0, -points, -score_diff, seed FROM v_stage_standings WHERE stage_id = v_last_stage;
    ELSE
        -- k2 = -(time of elimination): the later a team went out, the better.
        -- champion = winner of the match that feeds nothing (final / grand final)
        INSERT INTO nx_rank
        SELECT ss.team_id, 0,
               COALESCE(-(SELECT MAX(UNIX_TIMESTAMP(r.scheduled_start))
                            FROM v_team_match_result r JOIN tournament_match m ON m.match_id = r.match_id
                           WHERE r.team_id = ss.team_id AND r.stage_id = v_last_stage
                             AND r.result = 'L' AND m.loser_to_match_id IS NULL),
                        -9999999999),
               0, ss.seed
          FROM stage_seed ss WHERE ss.stage_id = v_last_stage;
    END IF;

    INSERT INTO nx_rank
    SELECT st.team_id, 1, -st.points, -st.score_diff, st.seed
      FROM v_stage_standings st
      JOIN stage s ON s.stage_id = st.stage_id
     WHERE s.tournament_id = p_tournament AND s.stage_id <> v_last_stage
       AND st.team_id NOT IN (SELECT team_id FROM stage_seed WHERE stage_id = v_last_stage)
    ON DUPLICATE KEY UPDATE k1 = k1;

    INSERT INTO final_standing (tournament_id, placement, team_id)
    SELECT p_tournament, ROW_NUMBER() OVER (ORDER BY k1, k2, k3, k4), team_id FROM nx_rank;
    DROP TEMPORARY TABLE nx_rank;

    UPDATE tournament SET status = 'FINISHED' WHERE tournament_id = p_tournament;
END $$

-- -----------------------------------------------------------------------------
-- Reports
-- -----------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_stage_standings $$
CREATE PROCEDURE sp_stage_standings(IN p_stage INT UNSIGNED)
    READS SQL DATA
BEGIN
    SELECT RANK() OVER (ORDER BY points DESC, score_diff DESC, score_for DESC) AS pos,
           team_id, team_name, played, wins, draws, losses, score_for, score_against, score_diff, points
      FROM v_stage_standings
     WHERE stage_id = p_stage
     ORDER BY pos, seed;
END $$

DROP PROCEDURE IF EXISTS sp_roster_at $$
CREATE PROCEDURE sp_roster_at(IN p_team INT UNSIGNED, IN p_date DATE)
    READS SQL DATA
BEGIN
    SELECT player_id, player_name, gamertag, jersey_number, position_name, role_name,
           start_date, end_date, contract_type
      FROM v_player_career
     WHERE team_id = p_team AND start_date <= p_date AND (end_date IS NULL OR end_date >= p_date)
     ORDER BY jersey_number, gamertag, player_name;
END $$

DROP PROCEDURE IF EXISTS sp_head_to_head $$
CREATE PROCEDURE sp_head_to_head(IN p_team_a INT UNSIGNED, IN p_team_b INT UNSIGNED)
    READS SQL DATA
BEGIN
    SELECT COUNT(*) AS meetings,
           COALESCE(SUM(result = 'W'), 0) AS a_wins,
           COALESCE(SUM(result = 'D'), 0) AS draws,
           COALESCE(SUM(result = 'L'), 0) AS b_wins,
           COALESCE(SUM(score_for), 0) AS a_score,
           COALESCE(SUM(score_against), 0) AS b_score
      FROM v_team_match_result
     WHERE team_id = p_team_a AND opponent_id = p_team_b;
END $$

DELIMITER ;
