-- =============================================================================
-- NexusArena - 06_demo_queries.sql
-- Analytical queries on the seeded data. Run after 01..05:
--     mysql -h 127.0.0.1 -P 3307 -u nexus -p nexusarena < sql/06_demo_queries.sql
-- Parameters are session variables so each query can be re-run with other values.
-- =============================================================================
USE nexusarena;

-- Q1. Head-to-head record between two basketball teams (all competitions).
SET @team_a = (SELECT team_id FROM team WHERE name = 'Aurora Athletic Basketball');
SET @team_b = (SELECT team_id FROM team WHERE name = 'Ember Sports Club Basketball');
SELECT ta.name AS team_a, tb.name AS team_b,
       COUNT(*)                 AS meetings,
       SUM(r.result = 'W')      AS a_wins,
       SUM(r.result = 'D')      AS draws,
       SUM(r.result = 'L')      AS b_wins,
       SUM(r.points_for)        AS a_points,
       SUM(r.points_against)    AS b_points
  FROM v_team_match_result r
  JOIN team ta ON ta.team_id = r.team_id
  JOIN team tb ON tb.team_id = r.opponent_id
 WHERE r.team_id = @team_a AND r.opponent_id = @team_b
 GROUP BY ta.name, tb.name;

-- Q2. Top 3 scorers per discipline (primary scoring metric), window function.
WITH primary_metric AS (
    SELECT metric_id, discipline_id FROM metric_definition
     WHERE (discipline_id, code) IN ((1, 'PTS'), (2, 'GOALS'), (3, 'KILLS'), (4, 'GOALS'), (5, 'KILLS'))
), totals AS (
    SELECT d.name AS discipline, pt.player_name, pt.gamertag, pt.code, pt.total, pt.matches, pt.per_match,
           RANK() OVER (PARTITION BY pt.discipline_id ORDER BY pt.total DESC) AS rnk
      FROM v_player_totals pt
      JOIN primary_metric pm ON pm.metric_id = pt.metric_id
      JOIN discipline d ON d.discipline_id = pt.discipline_id
)
SELECT discipline, rnk, player_name, gamertag, code AS metric, total, matches, per_match
  FROM totals WHERE rnk <= 3 ORDER BY discipline, rnk;

-- Q3. Roster of a team at a given date (temporal query on contracts).
SET @team = (SELECT team_id FROM team WHERE name = 'Ironclad SC');
SET @on_date = '2025-09-01';
SELECT c.player_name, c.jersey_number, c.position_name, c.start_date, c.end_date, c.contract_type
  FROM v_player_career c
 WHERE c.team_id = @team
   AND c.start_date <= @on_date AND (c.end_date IS NULL OR c.end_date >= @on_date)
 ORDER BY c.jersey_number;

-- Q4. Roster difference: who left / joined that team between two dates.
SET @d1 = '2025-09-01';
SET @d2 = '2026-02-01';
SELECT 'left' AS change_type, player_name, end_date AS change_date
  FROM v_player_career WHERE team_id = @team AND start_date <= @d1
   AND (end_date IS NULL OR end_date >= @d1) AND end_date < @d2
UNION ALL
SELECT 'joined', player_name, start_date
  FROM v_player_career WHERE team_id = @team AND start_date > @d1 AND start_date <= @d2
 ORDER BY change_date;

-- Q5. Complete transfer history with fees, most expensive first.
SELECT tr.transfer_date, CONCAT(pe.first_name, ' ', pe.last_name) AS player, d.name AS discipline,
       tf.name AS from_team, tt.name AS to_team, ct.contract_type AS new_contract, tr.fee, tr.currency
  FROM transfer tr
  JOIN contract cf ON cf.contract_id = tr.from_contract_id
  JOIN contract ct ON ct.contract_id = tr.to_contract_id
  JOIN person pe ON pe.person_id = cf.player_id
  JOIN team tf ON tf.team_id = cf.team_id
  JOIN team tt ON tt.team_id = ct.team_id
  JOIN discipline d ON d.discipline_id = tf.discipline_id
 ORDER BY tr.fee DESC;

-- Q6. Venue utilization in 2026: booked hours vs. available opening hours
--     (arenas) or vs. 24h per active day (servers).
SELECT v.venue_id, v.name, v.kind, u.matches, u.active_days,
       ROUND(u.booked_minutes / 60, 1) AS booked_hours,
       ROUND(100 * u.booked_minutes /
             NULLIF(CASE v.kind
                        WHEN 'ARENA' THEN u.active_days *
                             (SELECT AVG(TIME_TO_SEC(TIMEDIFF(h.close_time, h.open_time))) / 60
                                FROM arena_opening_hours h WHERE h.venue_id = v.venue_id)
                        ELSE u.active_days * 24 * 60 END, 0), 1) AS utilization_pct_on_active_days
  FROM v_venue_utilization u
  JOIN venue v ON v.venue_id = u.venue_id
 ORDER BY utilization_pct_on_active_days DESC;

-- Q7. Round-robin standings of the basketball league (stored procedure).
CALL sp_stage_standings(1);

-- Q8. Path of each finished tournament's champion: every match it won.
SELECT fs.tournament_id, t.name AS tournament, tm.name AS champion, ms.stage_name, ms.bracket,
       ms.round_number, ms.scheduled_start,
       IF(ms.team1_id = fs.team_id, ms.team2_name, ms.team1_name) AS opponent,
       CONCAT(IF(ms.team1_id = fs.team_id, ms.team1_score, ms.team2_score), ' - ',
              IF(ms.team1_id = fs.team_id, ms.team2_score, ms.team1_score)) AS score
  FROM final_standing fs
  JOIN tournament t ON t.tournament_id = fs.tournament_id
  JOIN team tm ON tm.team_id = fs.team_id
  JOIN v_match_summary ms ON ms.tournament_id = fs.tournament_id AND ms.winner_team_id = fs.team_id
 WHERE fs.placement = 1
 ORDER BY fs.tournament_id, ms.scheduled_start;

-- Q9. Recursive CTE: from a first-round match, follow the winner wiring up to
--     the final (the "road to the final" of a bracket position).
SET @start_match = (SELECT match_id FROM tournament_match
                     WHERE stage_id = 3 AND bracket = 'UPPER' AND round_number = 1 AND bracket_position = 1);
WITH RECURSIVE path AS (
    SELECT m.match_id, m.bracket, m.round_number, m.winner_to_match_id, 1 AS depth
      FROM tournament_match m WHERE m.match_id = @start_match
    UNION ALL
    SELECT n.match_id, n.bracket, n.round_number, n.winner_to_match_id, p.depth + 1
      FROM path p JOIN tournament_match n ON n.match_id = p.winner_to_match_id
)
SELECT p.depth, p.match_id, p.bracket, p.round_number, ms.team1_name, ms.team1_score, ms.team2_score,
       ms.team2_name, ms.status
  FROM path p JOIN v_match_summary ms ON ms.match_id = p.match_id
 ORDER BY p.depth;

-- Q10. Players who represented more than one club (career mobility).
SELECT player_name, gamertag, discipline_name,
       COUNT(DISTINCT club_id) AS clubs,
       GROUP_CONCAT(DISTINCT club_name ORDER BY start_date SEPARATOR ' -> ') AS career
  FROM v_player_career
 GROUP BY player_id, player_name, gamertag, discipline_name
HAVING COUNT(DISTINCT club_id) > 1
 ORDER BY clubs DESC, player_name;

-- Q11. Prize money earned per club across every discipline.
SELECT club_name, currency, COUNT(*) AS paid_placements, SUM(amount) AS total_prize
  FROM v_prize_awards
 WHERE amount IS NOT NULL
 GROUP BY club_name, currency
 ORDER BY currency, total_prize DESC;

-- Q12. Metric leaders vs. discipline average (CTE + join on aggregate):
--      players at least 50 % above the average per-match value of a metric.
WITH avg_metric AS (
    SELECT metric_id, AVG(per_match) AS avg_per_match FROM v_player_totals GROUP BY metric_id
)
SELECT d.name AS discipline, pt.metric_name, pt.player_name, pt.gamertag, pt.matches,
       pt.per_match, ROUND(a.avg_per_match, 2) AS discipline_avg,
       ROUND(100 * (pt.per_match / a.avg_per_match - 1), 0) AS pct_above
  FROM v_player_totals pt
  JOIN avg_metric a ON a.metric_id = pt.metric_id
  JOIN discipline d ON d.discipline_id = pt.discipline_id
 WHERE pt.higher_is_better AND pt.matches >= 3 AND pt.per_match >= 1.5 * a.avg_per_match
 ORDER BY d.name, pt.metric_name, pct_above DESC;

-- Q13. Upsets: certified matches won by the lower seed (seed difference >= 2).
SELECT ms.tournament_name, ms.stage_name, ms.round_number, ms.winner_name,
       sw.seed AS winner_seed, sl.seed AS loser_seed,
       IF(ms.winner_slot = 1, ms.team2_name, ms.team1_name) AS favourite
  FROM v_match_summary ms
  JOIN stage_seed sw ON sw.stage_id = ms.stage_id AND sw.team_id = ms.winner_team_id
  JOIN stage_seed sl ON sl.stage_id = ms.stage_id
                    AND sl.team_id = IF(ms.winner_slot = 1, ms.team2_id, ms.team1_id)
 WHERE ms.status = 'CERTIFIED' AND CAST(sw.seed AS SIGNED) - CAST(sl.seed AS SIGNED) >= 2
 ORDER BY CAST(sw.seed AS SIGNED) - CAST(sl.seed AS SIGNED) DESC;

-- Q14. Matches waiting for certification (played but not certified) and the
--      referee who has to certify them.
SELECT ms.match_id, ms.tournament_name, ms.scheduled_start, ms.team1_name, ms.team1_score,
       ms.team2_score, ms.team2_name, CONCAT(pe.first_name, ' ', pe.last_name) AS referee
  FROM v_match_summary ms
  JOIN official_assignment a ON a.match_id = ms.match_id AND a.duty = 'REFEREE'
  JOIN person pe ON pe.person_id = a.person_id
 WHERE ms.status = 'COMPLETED'
 ORDER BY ms.scheduled_start;

-- Q15. Audit trail of one uncertified match: every change, who and when.
SET @audit_match = (SELECT MIN(match_id) FROM tournament_match WHERE status = 'COMPLETED' AND stage_id = 3);
SELECT al.changed_at, al.table_name, al.row_key, al.action, u.username, al.old_data, al.new_data
  FROM audit_log al
  LEFT JOIN app_user u ON u.user_id = al.changed_by
 WHERE al.match_id = @audit_match
 ORDER BY al.audit_id
 LIMIT 40;

-- Q16. Clubs active in more than one discipline, with the list (relational division style).
SELECT c.name AS club, COUNT(*) AS disciplines,
       GROUP_CONCAT(d.name ORDER BY d.name SEPARATOR ', ') AS fielded_in,
       SUM(d.kind = 'PHYSICAL') AS physical, SUM(d.kind = 'ESPORT') AS esports
  FROM club c
  JOIN team t ON t.club_id = c.club_id
  JOIN discipline d ON d.discipline_id = t.discipline_id
 GROUP BY c.club_id, c.name
HAVING COUNT(*) > 1
 ORDER BY disciplines DESC, club;

-- Q17. Clubs fielding a team in EVERY esport (relational division with NOT EXISTS).
SELECT c.name AS club
  FROM club c
 WHERE NOT EXISTS (
        SELECT 1 FROM discipline d
         WHERE d.kind = 'ESPORT'
           AND NOT EXISTS (SELECT 1 FROM team t WHERE t.club_id = c.club_id AND t.discipline_id = d.discipline_id));

-- Q18. Official workload: assignments per official and duty, and next assignment.
SELECT os.official_name, os.duty, COUNT(*) AS assignments,
       SUM(os.status = 'CERTIFIED') AS certified,
       MIN(CASE WHEN os.scheduled_start >= NOW() THEN os.scheduled_start END) AS next_assignment
  FROM v_official_schedule os
 GROUP BY os.person_id, os.official_name, os.duty
 ORDER BY assignments DESC;

-- Q19. Esports: average series length per tournament (maps/games played per match)
--      and how often a series went the distance.
SELECT ms.tournament_name, ms.best_of,
       ROUND(AVG(sg.segments), 2) AS avg_segments,
       SUM(sg.segments = ms.best_of) AS went_the_distance,
       COUNT(*) AS series
  FROM v_match_summary ms
  JOIN (SELECT match_id, COUNT(*) AS segments FROM match_segment GROUP BY match_id) sg
    ON sg.match_id = ms.match_id
 WHERE ms.discipline_kind = 'ESPORT' AND ms.status = 'CERTIFIED'
 GROUP BY ms.tournament_name, ms.best_of;

-- Q20. Basketball: quarter-by-quarter scoring average (pivot on the weak entity).
SELECT ms.tournament_name,
       ROUND(AVG(CASE WHEN seg.segment_number = 1 THEN sc.points END), 1) AS q1,
       ROUND(AVG(CASE WHEN seg.segment_number = 2 THEN sc.points END), 1) AS q2,
       ROUND(AVG(CASE WHEN seg.segment_number = 3 THEN sc.points END), 1) AS q3,
       ROUND(AVG(CASE WHEN seg.segment_number = 4 THEN sc.points END), 1) AS q4,
       SUM(seg.segment_number > 4) / 2 AS overtime_periods
  FROM v_match_summary ms
  JOIN match_segment seg ON seg.match_id = ms.match_id
  JOIN segment_score sc ON sc.match_id = seg.match_id AND sc.segment_number = seg.segment_number
 WHERE ms.discipline_name = 'Basketball' AND ms.status IN ('COMPLETED', 'CERTIFIED')
 GROUP BY ms.tournament_name;
