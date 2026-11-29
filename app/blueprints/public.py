"""Public pages (spectators): tournaments, brackets, matches, teams, players."""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from flask import Blueprint, render_template, request

from .. import db
from ..helpers import get_or_404

bp = Blueprint("public", __name__)


@bp.route("/")
def index():
    stats = db.query_one(
        """
        SELECT (SELECT COUNT(*) FROM tournament)                               AS tournaments,
               (SELECT COUNT(*) FROM team)                                     AS teams,
               (SELECT COUNT(*) FROM player)                                   AS players,
               (SELECT COUNT(*) FROM tournament_match WHERE status = 'CERTIFIED') AS certified,
               (SELECT COUNT(*) FROM discipline)                               AS disciplines
        """
    )
    upcoming = db.query(
        """
        SELECT * FROM v_match_summary
         WHERE status IN ('SCHEDULED', 'LIVE') AND scheduled_end >= NOW()
         ORDER BY scheduled_start LIMIT 8
        """
    )
    recent = db.query(
        """
        SELECT * FROM v_match_summary
         WHERE status IN ('COMPLETED', 'CERTIFIED')
         ORDER BY scheduled_start DESC LIMIT 8
        """
    )
    tournaments = db.query(
        """
        SELECT t.tournament_id, t.name, t.season, t.status, t.start_date, t.end_date, t.prize_pool_total,
               t.currency, d.name AS discipline, d.kind
          FROM tournament t JOIN discipline d ON d.discipline_id = t.discipline_id
         ORDER BY FIELD(t.status, 'RUNNING', 'OPEN', 'DRAFT', 'FINISHED'), t.start_date DESC
        """
    )
    return render_template("public/index.html", stats=stats, upcoming=upcoming, recent=recent, tournaments=tournaments)


@bp.route("/tournaments")
def tournaments():
    discipline = request.args.get("discipline", type=int)
    rows = db.query(
        """
        SELECT t.tournament_id, t.name, t.season, t.status, t.start_date, t.end_date,
               t.prize_pool_total, t.currency, d.name AS discipline, d.kind,
               (SELECT COUNT(*) FROM tournament_entry e WHERE e.tournament_id = t.tournament_id) AS teams,
               (SELECT GROUP_CONCAT(s.format ORDER BY s.stage_order SEPARATOR ' > ')
                  FROM stage s WHERE s.tournament_id = t.tournament_id)                       AS formats
          FROM tournament t JOIN discipline d ON d.discipline_id = t.discipline_id
         WHERE (%s IS NULL OR t.discipline_id = %s)
         ORDER BY t.start_date DESC
        """,
        (discipline, discipline),
    )
    disciplines = db.query("SELECT discipline_id, name, kind FROM discipline ORDER BY kind, name")
    return render_template("public/tournaments.html", tournaments=rows, disciplines=disciplines, current=discipline)


def bracket_columns(matches: list[dict]) -> dict[str, list[tuple[int, list[dict]]]]:
    """Group elimination matches by bracket then round, for the bracket view."""
    grouped: dict[str, dict[int, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for m in matches:
        grouped[m["bracket"]][m["round_number"]].append(m)
    order = ["UPPER", "LOWER", "GRAND_FINAL", "GROUP"]
    return {
        b: [(r, sorted(ms, key=lambda x: x["bracket_position"])) for r, ms in sorted(grouped[b].items())]
        for b in order
        if b in grouped
    }


@bp.route("/tournaments/<int:tournament_id>")
def tournament(tournament_id: int):
    t = get_or_404(
        """
        SELECT t.*, d.name AS discipline, d.kind, d.segment_label, d.scoring_mode, u.username AS organizer
          FROM tournament t
          JOIN discipline d ON d.discipline_id = t.discipline_id
          JOIN app_user u ON u.user_id = t.organizer_id
         WHERE t.tournament_id = %s
        """,
        (tournament_id,),
    )
    stages = db.query("SELECT * FROM stage WHERE tournament_id = %s ORDER BY stage_order", (tournament_id,))
    for s in stages:
        s["matches"] = db.query(
            "SELECT * FROM v_match_summary WHERE stage_id = %s ORDER BY scheduled_start, match_id",
            (s["stage_id"],),
        )
        s["seeds"] = db.query(
            """
            SELECT ss.seed, tm.team_id, tm.name, tm.short_code
              FROM stage_seed ss JOIN team tm ON tm.team_id = ss.team_id
             WHERE ss.stage_id = %s ORDER BY ss.seed
            """,
            (s["stage_id"],),
        )
        if s["format"] == "ROUND_ROBIN":
            s["standings"] = db.call("sp_stage_standings", (s["stage_id"],))
        else:
            s["columns"] = bracket_columns(s["matches"])
    prizes = db.query(
        """
        SELECT pd.placement, pd.share_pct, ROUND(t.prize_pool_total * pd.share_pct / 100, 2) AS amount,
               fs.team_id, tm.name AS team_name
          FROM prize_distribution pd
          JOIN tournament t ON t.tournament_id = pd.tournament_id
          LEFT JOIN final_standing fs ON fs.tournament_id = pd.tournament_id AND fs.placement = pd.placement
          LEFT JOIN team tm ON tm.team_id = fs.team_id
         WHERE pd.tournament_id = %s ORDER BY pd.placement
        """,
        (tournament_id,),
    )
    standing = db.query("SELECT * FROM v_prize_awards WHERE tournament_id = %s ORDER BY placement", (tournament_id,))
    return render_template("public/tournament.html", t=t, stages=stages, prizes=prizes, standing=standing)


@bp.route("/matches/<int:match_id>")
def match(match_id: int):
    m = get_or_404("SELECT * FROM v_match_summary WHERE match_id = %s", (match_id,))
    segments = db.query(
        """
        SELECT seg.segment_number, seg.label, seg.started_at, seg.ended_at,
               MAX(CASE WHEN sc.slot = 1 THEN sc.points END) AS p1,
               MAX(CASE WHEN sc.slot = 2 THEN sc.points END) AS p2
          FROM match_segment seg
          LEFT JOIN segment_score sc ON sc.match_id = seg.match_id AND sc.segment_number = seg.segment_number
         WHERE seg.match_id = %s
         GROUP BY seg.segment_number, seg.label, seg.started_at, seg.ended_at
         ORDER BY seg.segment_number
        """,
        (match_id,),
    )
    metrics = db.query(
        "SELECT metric_id, code, name, unit FROM metric_definition WHERE discipline_id = %s ORDER BY metric_id",
        (m["discipline_id"],),
    )
    lineup = db.query(
        """
        SELECT l.slot, l.person_id, l.is_starter, CONCAT(pe.first_name, ' ', pe.last_name) AS name,
               ep.gamertag, ca.jersey_number, sp.name AS position_name, er.name AS role_name
          FROM match_lineup l
          JOIN person pe ON pe.person_id = l.person_id
          JOIN match_participant mp ON mp.match_id = l.match_id AND mp.slot = l.slot
          JOIN tournament_match tm ON tm.match_id = l.match_id
          LEFT JOIN esport_player ep ON ep.person_id = l.person_id
          LEFT JOIN contract c ON c.player_id = l.person_id AND c.team_id = mp.team_id
                              AND c.start_date <= DATE(tm.scheduled_start)
                              AND (c.end_date IS NULL OR c.end_date >= DATE(tm.scheduled_start))
          LEFT JOIN contract_athlete ca ON ca.contract_id = c.contract_id
          LEFT JOIN sport_position sp ON sp.position_id = ca.position_id
          LEFT JOIN contract_esport ce ON ce.contract_id = c.contract_id
          LEFT JOIN esport_role er ON er.role_id = ce.role_id
         WHERE l.match_id = %s
         ORDER BY l.slot, ca.jersey_number, ep.gamertag
        """,
        (match_id,),
    )
    stats = {
        (r["person_id"], r["metric_id"]): r["value"]
        for r in db.query("SELECT person_id, metric_id, value FROM player_match_stat WHERE match_id = %s", (match_id,))
    }
    events = db.query(
        """
        SELECT e.*, seg.label AS segment_label, CONCAT(pe.first_name, ' ', pe.last_name) AS player,
               CONCAT(o.first_name, ' ', o.last_name) AS recorder
          FROM match_event e
          LEFT JOIN match_segment seg ON seg.match_id = e.match_id AND seg.segment_number = e.segment_number
          LEFT JOIN person pe ON pe.person_id = e.person_id
          JOIN person o ON o.person_id = e.recorded_by
         WHERE e.match_id = %s ORDER BY e.segment_number, e.event_id
        """,
        (match_id,),
    )
    officials = db.query(
        """
        SELECT a.duty, a.person_id, CONCAT(pe.first_name, ' ', pe.last_name) AS name, o.license_level
          FROM official_assignment a JOIN person pe ON pe.person_id = a.person_id
          JOIN official o ON o.person_id = a.person_id
         WHERE a.match_id = %s ORDER BY FIELD(a.duty, 'REFEREE', 'TABLE_OFFICIAL', 'CASTER')
        """,
        (match_id,),
    )
    venue = db.query_one(
        """
        SELECT v.*, a.city, a.country, a.capacity, a.surface_type, s.ip_address, s.port, s.region,
               s.tick_rate, s.broadcast_channel
          FROM venue v LEFT JOIN physical_arena a ON a.venue_id = v.venue_id
          LEFT JOIN virtual_server s ON s.venue_id = v.venue_id
         WHERE v.venue_id = %s
        """,
        (m["venue_id"],),
    )
    certifier = None
    if m["certified_by"]:
        certifier = db.scalar(
            "SELECT CONCAT(first_name, ' ', last_name) FROM person WHERE person_id = %s", (m["certified_by"],)
        )
    return render_template(
        "public/match.html",
        m=m,
        segments=segments,
        metrics=metrics,
        lineup=lineup,
        stats=stats,
        events=events,
        officials=officials,
        venue=venue,
        certifier=certifier,
    )


@bp.route("/clubs")
def clubs():
    rows = db.query(
        """
        SELECT c.club_id, c.name, c.country, c.founded_year, t.team_id, t.name AS team_name, t.short_code,
               d.name AS discipline, d.kind,
               (SELECT COUNT(*) FROM contract k WHERE k.team_id = t.team_id AND k.start_date <= CURRENT_DATE
                   AND (k.end_date IS NULL OR k.end_date >= CURRENT_DATE)) AS squad
          FROM club c JOIN team t ON t.club_id = c.club_id
          JOIN discipline d ON d.discipline_id = t.discipline_id
         ORDER BY c.name, d.kind, d.name
        """
    )
    grouped: dict[int, dict] = {}
    for r in rows:
        club = grouped.setdefault(r["club_id"], {**r, "teams": []})
        club["teams"].append(r)
    return render_template("public/clubs.html", clubs=list(grouped.values()))


@bp.route("/teams/<int:team_id>")
def team(team_id: int):
    t = get_or_404(
        """
        SELECT t.*, c.name AS club_name, c.country, d.name AS discipline, d.kind
          FROM team t JOIN club c ON c.club_id = t.club_id JOIN discipline d ON d.discipline_id = t.discipline_id
         WHERE t.team_id = %s
        """,
        (team_id,),
    )
    on = request.args.get("on") or date.today().isoformat()
    try:
        on_date = date.fromisoformat(on)
    except ValueError:
        on_date = date.today()
    roster = db.call("sp_roster_at", (team_id, on_date))
    history = db.query(
        "SELECT * FROM v_player_career WHERE team_id = %s ORDER BY start_date DESC, player_name", (team_id,)
    )
    results = db.query(
        """
        SELECT r.match_id, r.scheduled_start, r.result, r.score_for, r.score_against, o.team_id AS opponent_id,
               o.name AS opponent, c.tournament_name, c.stage_name
          FROM v_team_match_result r
          JOIN team o ON o.team_id = r.opponent_id
          JOIN v_match_context c ON c.match_id = r.match_id
         WHERE r.team_id = %s ORDER BY r.scheduled_start DESC
        """,
        (team_id,),
    )
    return render_template("public/team.html", t=t, roster=roster, history=history, results=results, on_date=on_date)


@bp.route("/players/<int:person_id>")
def player(person_id: int):
    p = get_or_404(
        """
        SELECT pe.*, pl.kind, a.height_cm, a.dominant_side, ep.gamertag
          FROM person pe JOIN player pl ON pl.person_id = pe.person_id
          LEFT JOIN athlete a ON a.person_id = pe.person_id
          LEFT JOIN esport_player ep ON ep.person_id = pe.person_id
         WHERE pe.person_id = %s
        """,
        (person_id,),
    )
    career = db.query("SELECT * FROM v_player_career WHERE player_id = %s ORDER BY start_date", (person_id,))
    transfers = db.query(
        """
        SELECT tr.transfer_date, tr.fee, tr.currency, tf.name AS from_team, tt.name AS to_team,
               ct.contract_type
          FROM transfer tr
          JOIN contract cf ON cf.contract_id = tr.from_contract_id
          JOIN contract ct ON ct.contract_id = tr.to_contract_id
          JOIN team tf ON tf.team_id = cf.team_id JOIN team tt ON tt.team_id = ct.team_id
         WHERE cf.player_id = %s ORDER BY tr.transfer_date
        """,
        (person_id,),
    )
    totals = db.query("SELECT * FROM v_player_totals WHERE person_id = %s ORDER BY metric_id", (person_id,))
    matches = db.query(
        """
        SELECT ms.match_id, ms.scheduled_start, ms.tournament_name, ms.team1_name, ms.team1_score,
               ms.team2_score, ms.team2_name, ms.status, l.slot
          FROM match_lineup l JOIN v_match_summary ms ON ms.match_id = l.match_id
         WHERE l.person_id = %s ORDER BY ms.scheduled_start DESC LIMIT 15
        """,
        (person_id,),
    )
    return render_template(
        "public/player.html", p=p, career=career, transfers=transfers, totals=totals, matches=matches
    )


@bp.route("/venues")
def venues():
    rows = db.query(
        """
        SELECT v.venue_id, v.name, v.kind, v.timezone, a.city, a.country, a.capacity, a.surface_type, a.indoor,
               s.ip_address, s.port, s.region, s.tick_rate, s.broadcast_channel, u.matches, u.booked_minutes
          FROM venue v
          LEFT JOIN physical_arena a ON a.venue_id = v.venue_id
          LEFT JOIN virtual_server s ON s.venue_id = v.venue_id
          JOIN v_venue_utilization u ON u.venue_id = v.venue_id
         ORDER BY v.kind, v.name
        """
    )
    return render_template("public/venues.html", venues=rows)
