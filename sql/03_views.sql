-- =============================================================================
-- NexusArena - 03_views.sql
-- Derived data. Match scores are never stored: they are computed here from the
-- weak entity match_segment / segment_score according to the discipline's
-- scoring_mode ('POINTS_SUM' = add the points, 'SEGMENTS_WON' = count won
-- sets / maps / games).
-- =============================================================================
USE nexusarena;

-- Discipline of every match (Match -> Stage -> Tournament -> Discipline).
CREATE OR REPLACE VIEW v_match_context AS
SELECT m.match_id, m.stage_id, s.tournament_id, t.discipline_id, d.kind AS discipline_kind,
       d.name AS discipline_name, d.scoring_mode, d.allows_draw, s.format, s.best_of,
       t.name AS tournament_name, t.season, s.name AS stage_name
  FROM tournament_match m
  JOIN stage s ON s.stage_id = m.stage_id
  JOIN tournament t ON t.tournament_id = s.tournament_id
  JOIN discipline d ON d.discipline_id = t.discipline_id;

-- One row per side of a match with its derived score.
CREATE OR REPLACE VIEW v_match_score AS
SELECT p.match_id,
       p.slot,
       p.team_id,
       COALESCE(SUM(sc.points), 0)                 AS points_total,
       COALESCE(SUM(sc.points > op.points), 0)     AS segments_won,
       COUNT(sc.segment_number)                    AS segments_played,
       CASE c.scoring_mode
           WHEN 'POINTS_SUM' THEN COALESCE(SUM(sc.points), 0)
           ELSE COALESCE(SUM(sc.points > op.points), 0)
       END                                         AS score
  FROM match_participant p
  JOIN v_match_context c ON c.match_id = p.match_id
  LEFT JOIN segment_score sc ON sc.match_id = p.match_id AND sc.slot = p.slot
  LEFT JOIN segment_score op ON op.match_id = sc.match_id
                            AND op.segment_number = sc.segment_number
                            AND op.slot <> sc.slot
 GROUP BY p.match_id, p.slot, p.team_id, c.scoring_mode;

-- One row per match, both sides side by side.
CREATE OR REPLACE VIEW v_match_summary AS
SELECT m.match_id, c.tournament_id, c.tournament_name, c.season, c.stage_id, c.stage_name,
       c.format, c.best_of, c.discipline_id, c.discipline_name, c.discipline_kind, c.scoring_mode,
       m.bracket, m.round_number, m.bracket_position,
       m.venue_id, v.name AS venue_name, v.kind AS venue_kind,
       m.scheduled_start, m.scheduled_end, m.status, m.outcome, m.winner_slot,
       s1.team_id AS team1_id, t1.name AS team1_name, t1.short_code AS team1_code, s1.score AS team1_score,
       s2.team_id AS team2_id, t2.name AS team2_name, t2.short_code AS team2_code, s2.score AS team2_score,
       CASE m.winner_slot WHEN 1 THEN s1.team_id WHEN 2 THEN s2.team_id END AS winner_team_id,
       CASE m.winner_slot WHEN 1 THEN t1.name WHEN 2 THEN t2.name END       AS winner_name,
       m.winner_to_match_id, m.winner_to_slot, m.loser_to_match_id, m.loser_to_slot,
       m.certified_by, m.certified_at
  FROM tournament_match m
  JOIN v_match_context c ON c.match_id = m.match_id
  JOIN venue v ON v.venue_id = m.venue_id
  LEFT JOIN v_match_score s1 ON s1.match_id = m.match_id AND s1.slot = 1
  LEFT JOIN v_match_score s2 ON s2.match_id = m.match_id AND s2.slot = 2
  LEFT JOIN team t1 ON t1.team_id = s1.team_id
  LEFT JOIN team t2 ON t2.team_id = s2.team_id;

-- Per team and certified match: result from that team's point of view.
CREATE OR REPLACE VIEW v_team_match_result AS
SELECT m.match_id, m.stage_id, m.scheduled_start, me.team_id, op.team_id AS opponent_id,
       me.score AS score_for, op.score AS score_against,
       me.points_total AS points_for, op.points_total AS points_against,
       CASE WHEN m.outcome = 'DRAW' THEN 'D'
            WHEN m.winner_slot = me.slot THEN 'W'
            ELSE 'L' END AS result
  FROM tournament_match m
  JOIN v_match_score me ON me.match_id = m.match_id
  JOIN v_match_score op ON op.match_id = m.match_id AND op.slot <> me.slot
 WHERE m.status = 'CERTIFIED';

-- Standings of every stage (meaningful for ROUND_ROBIN; works for any format).
CREATE OR REPLACE VIEW v_stage_standings AS
SELECT ss.stage_id, ss.team_id, tm.name AS team_name, tm.short_code, ss.seed,
       COUNT(r.match_id)                                     AS played,
       COALESCE(SUM(r.result = 'W'), 0)                      AS wins,
       COALESCE(SUM(r.result = 'D'), 0)                      AS draws,
       COALESCE(SUM(r.result = 'L'), 0)                      AS losses,
       COALESCE(SUM(r.score_for), 0)                         AS score_for,
       COALESCE(SUM(r.score_against), 0)                     AS score_against,
       COALESCE(SUM(r.score_for), 0) - COALESCE(SUM(r.score_against), 0) AS score_diff,
       COALESCE(SUM(CASE r.result WHEN 'W' THEN st.points_win
                                  WHEN 'D' THEN st.points_draw
                                  WHEN 'L' THEN st.points_loss END), 0) AS points
  FROM stage_seed ss
  JOIN stage st ON st.stage_id = ss.stage_id
  JOIN team tm ON tm.team_id = ss.team_id
  LEFT JOIN v_team_match_result r ON r.stage_id = ss.stage_id AND r.team_id = ss.team_id
 GROUP BY ss.stage_id, ss.team_id, tm.name, tm.short_code, ss.seed;

-- Full contract history (temporal roster) with subtype details.
CREATE OR REPLACE VIEW v_player_career AS
SELECT c.contract_id, c.player_id, pe.first_name, pe.last_name,
       CONCAT(pe.first_name, ' ', pe.last_name) AS player_name,
       pl.kind AS player_kind, ep.gamertag,
       c.team_id, t.name AS team_name, cl.club_id, cl.name AS club_name,
       d.discipline_id, d.name AS discipline_name,
       c.start_date, c.end_date, c.contract_type,
       ca.jersey_number, sp.name AS position_name, er.name AS role_name
  FROM contract c
  JOIN player pl ON pl.person_id = c.player_id
  JOIN person pe ON pe.person_id = c.player_id
  JOIN team t ON t.team_id = c.team_id
  JOIN club cl ON cl.club_id = t.club_id
  JOIN discipline d ON d.discipline_id = t.discipline_id
  LEFT JOIN esport_player ep ON ep.person_id = c.player_id
  LEFT JOIN contract_athlete ca ON ca.contract_id = c.contract_id
  LEFT JOIN sport_position sp ON sp.position_id = ca.position_id
  LEFT JOIN contract_esport ce ON ce.contract_id = c.contract_id
  LEFT JOIN esport_role er ON er.role_id = ce.role_id;

CREATE OR REPLACE VIEW v_current_roster AS
SELECT *
  FROM v_player_career
 WHERE start_date <= CURRENT_DATE
   AND (end_date IS NULL OR end_date >= CURRENT_DATE);

-- Aggregated statistics per player and metric (certified matches only).
CREATE OR REPLACE VIEW v_player_totals AS
SELECT s.person_id, CONCAT(pe.first_name, ' ', pe.last_name) AS player_name, ep.gamertag,
       md.discipline_id, md.metric_id, md.code, md.name AS metric_name, md.unit, md.higher_is_better,
       COUNT(*) AS matches, SUM(s.value) AS total, ROUND(AVG(s.value), 2) AS per_match,
       MAX(s.value) AS best
  FROM player_match_stat s
  JOIN tournament_match m ON m.match_id = s.match_id AND m.status = 'CERTIFIED'
  JOIN metric_definition md ON md.metric_id = s.metric_id
  JOIN person pe ON pe.person_id = s.person_id
  LEFT JOIN esport_player ep ON ep.person_id = s.person_id
 GROUP BY s.person_id, pe.first_name, pe.last_name, ep.gamertag, md.discipline_id, md.metric_id,
          md.code, md.name, md.unit, md.higher_is_better;

-- Prize money per final placement.
CREATE OR REPLACE VIEW v_prize_awards AS
SELECT t.tournament_id, t.name AS tournament_name, t.season, fs.placement, fs.team_id,
       tm.name AS team_name, cl.club_id, cl.name AS club_name,
       pd.share_pct, ROUND(t.prize_pool_total * pd.share_pct / 100, 2) AS amount, t.currency
  FROM final_standing fs
  JOIN tournament t ON t.tournament_id = fs.tournament_id
  JOIN team tm ON tm.team_id = fs.team_id
  JOIN club cl ON cl.club_id = tm.club_id
  LEFT JOIN prize_distribution pd ON pd.tournament_id = fs.tournament_id AND pd.placement = fs.placement;

-- Schedule of every official (aggregation: staff x match).
CREATE OR REPLACE VIEW v_official_schedule AS
SELECT a.person_id, CONCAT(pe.first_name, ' ', pe.last_name) AS official_name, a.duty,
       ms.match_id, ms.tournament_name, ms.discipline_name, ms.stage_name, ms.venue_name,
       ms.scheduled_start, ms.scheduled_end, ms.status, ms.team1_name, ms.team2_name
  FROM official_assignment a
  JOIN person pe ON pe.person_id = a.person_id
  JOIN v_match_summary ms ON ms.match_id = a.match_id;

-- Bookings per venue.
CREATE OR REPLACE VIEW v_venue_utilization AS
SELECT v.venue_id, v.name AS venue_name, v.kind,
       COUNT(m.match_id)                                                       AS matches,
       COUNT(DISTINCT DATE(m.scheduled_start))                                 AS active_days,
       COALESCE(SUM(TIMESTAMPDIFF(MINUTE, m.scheduled_start, m.scheduled_end)), 0) AS booked_minutes,
       MIN(m.scheduled_start)                                                  AS first_booking,
       MAX(m.scheduled_end)                                                    AS last_booking
  FROM venue v
  LEFT JOIN tournament_match m ON m.venue_id = v.venue_id AND m.status <> 'CANCELLED'
 GROUP BY v.venue_id, v.name, v.kind;
