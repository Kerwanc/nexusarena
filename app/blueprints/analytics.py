"""Read-only analytics for the Spectator/Analyst role (also open to staff)."""

from __future__ import annotations

from datetime import date

from flask import Blueprint, render_template, request

from .. import db
from ..auth import role_required

bp = Blueprint("analytics", __name__, url_prefix="/analytics")

ANY_ROLE = ("ANALYST", "ADMIN", "MANAGER", "REFEREE")


@bp.route("/")
@role_required(*ANY_ROLE)
def index():
    disciplines = db.query("SELECT discipline_id, name, kind FROM discipline ORDER BY kind, name")
    discipline_id = request.args.get("discipline", type=int) or (
        disciplines[0]["discipline_id"] if disciplines else None
    )
    metrics = db.query(
        "SELECT metric_id, code, name, unit, higher_is_better FROM metric_definition"
        " WHERE discipline_id = %s ORDER BY metric_id",
        (discipline_id,),
    )
    metric_id = request.args.get("metric", type=int)
    if metric_id not in {m["metric_id"] for m in metrics}:
        metric_id = metrics[0]["metric_id"] if metrics else None
    sort = "per_match" if request.args.get("sort") == "per_match" else "total"
    metric = next((m for m in metrics if m["metric_id"] == metric_id), None)
    sign = 1 if metric is None or metric["higher_is_better"] else -1  # fouls/deaths: lower is better
    leaders = db.query(
        """
        SELECT pt.*,
               RANK() OVER (ORDER BY (CASE WHEN %s = 'per_match' THEN pt.per_match ELSE pt.total END) * %s DESC)
                   AS rnk,
               (SELECT t.name FROM contract c JOIN team t ON t.team_id = c.team_id
                 WHERE c.player_id = pt.person_id AND t.discipline_id = pt.discipline_id
                 ORDER BY c.start_date DESC LIMIT 1) AS team_name
          FROM v_player_totals pt
         WHERE pt.metric_id = %s AND pt.matches >= %s
         ORDER BY rnk LIMIT 25
        """,
        (sort, sign, metric_id, request.args.get("min_matches", default=1, type=int)),
    )
    return render_template(
        "analytics/index.html",
        disciplines=disciplines,
        discipline_id=discipline_id,
        metrics=metrics,
        metric_id=metric_id,
        leaders=leaders,
        sort=sort,
        metric=metric,
    )


@bp.route("/head-to-head")
@role_required(*ANY_ROLE)
def head_to_head():
    teams = db.query(
        """
        SELECT t.team_id, t.name, d.name AS discipline FROM team t
          JOIN discipline d ON d.discipline_id = t.discipline_id ORDER BY d.name, t.name
        """
    )
    a = request.args.get("a", type=int)
    b = request.args.get("b", type=int)
    summary, meetings = None, []
    if a and b and a != b:
        rows = db.call("sp_head_to_head", (a, b))
        summary = rows[0] if rows else None
        meetings = db.query(
            """
            SELECT r.match_id, r.scheduled_start, r.result, r.score_for, r.score_against,
                   c.tournament_name, c.stage_name
              FROM v_team_match_result r JOIN v_match_context c ON c.match_id = r.match_id
             WHERE r.team_id = %s AND r.opponent_id = %s ORDER BY r.scheduled_start DESC
            """,
            (a, b),
        )
    names = {t["team_id"]: t["name"] for t in teams}
    return render_template(
        "analytics/head_to_head.html", teams=teams, a=a, b=b, summary=summary, meetings=meetings, names=names
    )


@bp.route("/rosters")
@role_required(*ANY_ROLE)
def rosters():
    teams = db.query(
        "SELECT t.team_id, t.name, d.name AS discipline FROM team t"
        " JOIN discipline d ON d.discipline_id = t.discipline_id ORDER BY d.name, t.name"
    )
    team_id = request.args.get("team", type=int) or (teams[0]["team_id"] if teams else None)
    try:
        on_date = date.fromisoformat(request.args.get("on", ""))
    except ValueError:
        on_date = date.today()
    roster = db.call("sp_roster_at", (team_id, on_date)) if team_id else []
    transfers = db.query(
        """
        SELECT tr.transfer_date, CONCAT(pe.first_name, ' ', pe.last_name) AS player, cf.player_id,
               tf.name AS from_team, tt.name AS to_team, ct.contract_type, tr.fee, tr.currency,
               d.name AS discipline
          FROM transfer tr
          JOIN contract cf ON cf.contract_id = tr.from_contract_id
          JOIN contract ct ON ct.contract_id = tr.to_contract_id
          JOIN person pe ON pe.person_id = cf.player_id
          JOIN team tf ON tf.team_id = cf.team_id
          JOIN team tt ON tt.team_id = ct.team_id
          JOIN discipline d ON d.discipline_id = tf.discipline_id
         ORDER BY tr.transfer_date DESC
        """
    )
    return render_template(
        "analytics/rosters.html", teams=teams, team_id=team_id, on_date=on_date, roster=roster, transfers=transfers
    )


@bp.route("/venues")
@role_required(*ANY_ROLE)
def venues():
    rows = db.query(
        """
        SELECT u.*, ROUND(u.booked_minutes / 60, 1) AS booked_hours,
               ROUND(100 * u.booked_minutes / NULLIF(CASE u.kind
                   WHEN 'ARENA' THEN u.active_days *
                        (SELECT AVG(TIME_TO_SEC(TIMEDIFF(h.close_time, h.open_time))) / 60
                           FROM arena_opening_hours h WHERE h.venue_id = u.venue_id)
                   ELSE u.active_days * 24 * 60 END, 0), 1) AS utilization_pct
          FROM v_venue_utilization u ORDER BY utilization_pct DESC
        """
    )
    workload = db.query(
        """
        SELECT official_name, duty, COUNT(*) AS assignments, SUM(status = 'CERTIFIED') AS certified
          FROM v_official_schedule GROUP BY person_id, official_name, duty ORDER BY assignments DESC
        """
    )
    return render_template("analytics/venues.html", venues=rows, workload=workload)
