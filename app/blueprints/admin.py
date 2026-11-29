"""Admin / Organizer: catalogue, venues, tournaments, brackets, officials, audit."""

from __future__ import annotations

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .. import db
from ..auth import role_required
from ..forms import (
    AssignOfficialForm,
    DisciplineForm,
    GenerateBracketForm,
    MetricForm,
    PrizeForm,
    ScheduleForm,
    StageForm,
    TournamentForm,
    UserForm,
    VenueForm,
)
from ..helpers import form_errors, get_or_404, run_write

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
@role_required("ADMIN")
def _admin_only():
    return None


# ---------------------------------------------------------------------------
# Dashboard and audit log
# ---------------------------------------------------------------------------
@bp.route("/")
def dashboard():
    pending = db.query(
        """
        SELECT ms.*, (SELECT CONCAT(p.first_name, ' ', p.last_name) FROM official_assignment a
                       JOIN person p ON p.person_id = a.person_id
                      WHERE a.match_id = ms.match_id AND a.duty = 'REFEREE' LIMIT 1) AS referee
          FROM v_match_summary ms WHERE ms.status IN ('COMPLETED', 'LIVE') ORDER BY ms.scheduled_start
        """
    )
    unstaffed = db.query(
        """
        SELECT ms.* FROM v_match_summary ms
         WHERE ms.status = 'SCHEDULED' AND ms.scheduled_start >= NOW()
           AND NOT EXISTS (SELECT 1 FROM official_assignment a WHERE a.match_id = ms.match_id AND a.duty = 'REFEREE')
         ORDER BY ms.scheduled_start LIMIT 10
        """
    )
    tournaments = db.query(
        """
        SELECT t.tournament_id, t.name, t.season, t.status, d.name AS discipline,
               COUNT(m.match_id) AS matches, SUM(m.status = 'CERTIFIED') AS certified
          FROM tournament t JOIN discipline d ON d.discipline_id = t.discipline_id
          LEFT JOIN stage s ON s.tournament_id = t.tournament_id
          LEFT JOIN tournament_match m ON m.stage_id = s.stage_id
         GROUP BY t.tournament_id, t.name, t.season, t.status, d.name
         ORDER BY t.start_date DESC
        """
    )
    audit = db.query(
        """
        SELECT al.*, u.username FROM audit_log al LEFT JOIN app_user u ON u.user_id = al.changed_by
         ORDER BY al.audit_id DESC LIMIT 12
        """
    )
    return render_template(
        "admin/dashboard.html", pending=pending, unstaffed=unstaffed, tournaments=tournaments, audit=audit
    )


@bp.route("/audit")
def audit():
    match_id = request.args.get("match", type=int)
    table = request.args.get("table") or None
    page = max(1, request.args.get("page", default=1, type=int))
    rows = db.query(
        """
        SELECT al.*, u.username FROM audit_log al LEFT JOIN app_user u ON u.user_id = al.changed_by
         WHERE (%s IS NULL OR al.match_id = %s) AND (%s IS NULL OR al.table_name = %s)
         ORDER BY al.audit_id DESC LIMIT 50 OFFSET %s
        """,
        (match_id, match_id, table, table, (page - 1) * 50),
    )
    tables = [r["table_name"] for r in db.query("SELECT DISTINCT table_name FROM audit_log ORDER BY 1")]
    return render_template("admin/audit.html", rows=rows, match_id=match_id, table=table, tables=tables, page=page)


# ---------------------------------------------------------------------------
# Disciplines and metric definitions
# ---------------------------------------------------------------------------
@bp.route("/disciplines", methods=["GET", "POST"])
def disciplines():
    form = DisciplineForm()
    if form.validate_on_submit():

        def create():
            new_id = db.execute(
                """
                INSERT INTO discipline (name, kind, players_per_side, segment_label, scoring_mode, allows_draw)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    form.name.data,
                    form.kind.data,
                    form.players_per_side.data,
                    form.segment_label.data,
                    form.scoring_mode.data,
                    form.allows_draw.data,
                ),
            )
            if form.kind.data == "PHYSICAL":
                db.execute(
                    """
                    INSERT INTO physical_sport (discipline_id, governing_body, regulation_periods, period_minutes,
                                                required_surface)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        new_id,
                        form.governing_body.data,
                        form.regulation_periods.data or 1,
                        form.period_minutes.data,
                        form.required_surface.data or "Multi-sport",
                    ),
                )
            else:
                db.execute(
                    "INSERT INTO esport_game (discipline_id, publisher, game_version, platform)"
                    " VALUES (%s, %s, %s, %s)",
                    (new_id, form.governing_body.data, form.game_version.data or "1.0", form.platform.data or "PC"),
                )

        if run_write(create, f"Discipline {form.name.data} created."):
            return redirect(url_for("admin.disciplines"))
    elif request.method == "POST":
        form_errors(form)
    rows = db.query(
        """
        SELECT d.*, ps.governing_body, ps.regulation_periods, ps.period_minutes, ps.required_surface,
               eg.publisher, eg.game_version, eg.platform
          FROM discipline d
          LEFT JOIN physical_sport ps ON ps.discipline_id = d.discipline_id
          LEFT JOIN esport_game eg ON eg.discipline_id = d.discipline_id
         ORDER BY d.kind, d.name
        """
    )
    metrics = db.query("SELECT * FROM metric_definition ORDER BY discipline_id, metric_id")
    by_disc: dict[int, list] = {}
    for m in metrics:
        by_disc.setdefault(m["discipline_id"], []).append(m)
    return render_template(
        "admin/disciplines.html", form=form, disciplines=rows, metrics=by_disc, metric_form=MetricForm(formdata=None)
    )


@bp.route("/disciplines/<int:discipline_id>/metrics", methods=["POST"])
def add_metric(discipline_id: int):
    form = MetricForm()
    if form.validate_on_submit():
        run_write(
            lambda: db.execute(
                """
                INSERT INTO metric_definition (discipline_id, code, name, value_type, unit, min_value, max_value,
                                               higher_is_better)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    discipline_id,
                    form.code.data.upper(),
                    form.name.data,
                    form.value_type.data,
                    form.unit.data or None,
                    form.min_value.data or 0,
                    form.max_value.data,
                    form.higher_is_better.data,
                ),
            ),
            f"Metric {form.code.data.upper()} added.",
        )
    else:
        form_errors(form)
    return redirect(url_for("admin.disciplines"))


# ---------------------------------------------------------------------------
# Venues (arena | server)
# ---------------------------------------------------------------------------
@bp.route("/venues", methods=["GET", "POST"])
def venues():
    form = VenueForm()
    if form.validate_on_submit():

        def create():
            vid = db.execute(
                "INSERT INTO venue (name, kind, timezone) VALUES (%s, %s, %s)",
                (form.name.data, form.kind.data, form.timezone.data),
            )
            if form.kind.data == "ARENA":
                db.execute(
                    """
                    INSERT INTO physical_arena (venue_id, city, country, address, capacity, surface_type, indoor)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        vid,
                        form.city.data,
                        (form.country.data or "").upper(),
                        form.address.data,
                        form.capacity.data,
                        form.surface_type.data,
                        form.indoor.data,
                    ),
                )
                for day in range(1, 8):
                    db.execute(
                        "INSERT INTO arena_opening_hours (venue_id, day_of_week, open_time, close_time)"
                        " VALUES (%s, %s, %s, %s)",
                        (vid, day, form.open_time.data or "09:00", form.close_time.data or "23:00"),
                    )
            else:
                db.execute(
                    """
                    INSERT INTO virtual_server (venue_id, ip_address, port, region, tick_rate, broadcast_channel)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        vid,
                        form.ip_address.data,
                        form.port.data,
                        form.region.data,
                        form.tick_rate.data,
                        form.broadcast_channel.data or None,
                    ),
                )

        if run_write(create, f"Venue {form.name.data} created."):
            return redirect(url_for("admin.venues"))
    elif request.method == "POST":
        form_errors(form)
    rows = db.query(
        """
        SELECT v.*, a.city, a.country, a.capacity, a.surface_type, a.indoor, s.ip_address, s.port, s.region,
               s.tick_rate, s.broadcast_channel, u.matches
          FROM venue v LEFT JOIN physical_arena a ON a.venue_id = v.venue_id
          LEFT JOIN virtual_server s ON s.venue_id = v.venue_id
          JOIN v_venue_utilization u ON u.venue_id = v.venue_id
         ORDER BY v.kind, v.name
        """
    )
    return render_template("admin/venues.html", form=form, venues=rows)


# ---------------------------------------------------------------------------
# Tournaments
# ---------------------------------------------------------------------------
def _discipline_choices():
    return [
        (d["discipline_id"], d["name"]) for d in db.query("SELECT discipline_id, name FROM discipline ORDER BY name")
    ]


@bp.route("/tournaments/new", methods=["GET", "POST"])
def tournament_new():
    form = TournamentForm()
    form.discipline_id.choices = _discipline_choices()
    if form.validate_on_submit():
        holder = {}

        def create():
            holder["id"] = db.execute(
                """
                INSERT INTO tournament (name, season, discipline_id, start_date, end_date, status, prize_pool_total,
                                        currency, organizer_id)
                VALUES (%s, %s, %s, %s, %s, 'DRAFT', %s, %s, %s)
                """,
                (
                    form.name.data,
                    form.season.data,
                    form.discipline_id.data,
                    form.start_date.data,
                    form.end_date.data,
                    form.prize_pool_total.data,
                    form.currency.data.upper(),
                    g.user["user_id"],
                ),
            )

        if run_write(create, "Tournament created."):
            return redirect(url_for("admin.tournament_manage", tournament_id=holder["id"]))
    elif request.method == "POST":
        form_errors(form)
    return render_template("admin/tournament_new.html", form=form)


def _tournament(tournament_id: int) -> dict:
    return get_or_404(
        """
        SELECT t.*, d.name AS discipline, d.kind FROM tournament t
          JOIN discipline d ON d.discipline_id = t.discipline_id WHERE t.tournament_id = %s
        """,
        (tournament_id,),
    )


@bp.route("/tournaments/<int:tournament_id>")
def tournament_manage(tournament_id: int):
    t = _tournament(tournament_id)
    entries = db.query(
        """
        SELECT e.team_id, tm.name, c.name AS club, e.registered_at
          FROM tournament_entry e JOIN team tm ON tm.team_id = e.team_id JOIN club c ON c.club_id = tm.club_id
         WHERE e.tournament_id = %s ORDER BY tm.name
        """,
        (tournament_id,),
    )
    available = db.query(
        """
        SELECT tm.team_id, tm.name FROM team tm
         WHERE tm.discipline_id = %s
           AND tm.team_id NOT IN (SELECT team_id FROM tournament_entry WHERE tournament_id = %s)
         ORDER BY tm.name
        """,
        (t["discipline_id"], tournament_id),
    )
    stages = db.query(
        """
        SELECT s.*, (SELECT COUNT(*) FROM tournament_match m WHERE m.stage_id = s.stage_id) AS matches,
               (SELECT COUNT(*) FROM stage_seed ss WHERE ss.stage_id = s.stage_id) AS seeded
          FROM stage s WHERE s.tournament_id = %s ORDER BY s.stage_order
        """,
        (tournament_id,),
    )
    seeds = {
        s["stage_id"]: {
            r["team_id"]: r["seed"]
            for r in db.query("SELECT team_id, seed FROM stage_seed WHERE stage_id = %s", (s["stage_id"],))
        }
        for s in stages
    }
    matches = db.query(
        """
        SELECT ms.*, (SELECT COUNT(*) FROM official_assignment a WHERE a.match_id = ms.match_id) AS officials
          FROM v_match_summary ms WHERE ms.tournament_id = %s ORDER BY ms.scheduled_start
        """,
        (tournament_id,),
    )
    prizes = db.query("SELECT * FROM prize_distribution WHERE tournament_id = %s ORDER BY placement", (tournament_id,))
    standing = db.query("SELECT * FROM v_prize_awards WHERE tournament_id = %s ORDER BY placement", (tournament_id,))
    gen_form = GenerateBracketForm(formdata=None)
    gen_form.venue_id.choices = _venue_choices(t["kind"])
    return render_template(
        "admin/tournament_manage.html",
        t=t,
        entries=entries,
        available=available,
        stages=stages,
        seeds=seeds,
        matches=matches,
        prizes=prizes,
        standing=standing,
        stage_form=StageForm(formdata=None),
        gen_form=gen_form,
        prize_form=PrizeForm(formdata=None),
    )


def _venue_choices(kind: str):
    # physical sports: arenas only; esports: servers and LAN arenas
    rows = db.query(
        """
        SELECT v.venue_id, v.name, v.kind, a.surface_type FROM venue v
          LEFT JOIN physical_arena a ON a.venue_id = v.venue_id
         WHERE (%s = 'ESPORT' OR v.kind = 'ARENA') ORDER BY v.kind DESC, v.name
        """,
        (kind,),
    )
    return [
        (r["venue_id"], f"{r['name']} ({r['kind'].lower()}{', ' + r['surface_type'] if r['surface_type'] else ''})")
        for r in rows
    ]


@bp.route("/tournaments/<int:tournament_id>/status", methods=["POST"])
def tournament_status(tournament_id: int):
    status = request.form.get("status")
    if status not in ("DRAFT", "OPEN", "RUNNING", "FINISHED"):
        abort(400)
    run_write(
        lambda: db.execute("UPDATE tournament SET status = %s WHERE tournament_id = %s", (status, tournament_id)),
        f"Status set to {status}.",
    )
    return redirect(url_for("admin.tournament_manage", tournament_id=tournament_id))


@bp.route("/tournaments/<int:tournament_id>/entries", methods=["POST"])
def add_entry(tournament_id: int):
    team_id = request.form.get("team_id", type=int)
    run_write(
        lambda: db.execute(
            "INSERT INTO tournament_entry (tournament_id, team_id) VALUES (%s, %s)", (tournament_id, team_id)
        ),
        "Team entered.",
    )
    return redirect(url_for("admin.tournament_manage", tournament_id=tournament_id))


@bp.route("/tournaments/<int:tournament_id>/entries/<int:team_id>/delete", methods=["POST"])
def remove_entry(tournament_id: int, team_id: int):
    run_write(
        lambda: db.execute(
            "DELETE FROM tournament_entry WHERE tournament_id = %s AND team_id = %s", (tournament_id, team_id)
        ),
        "Entry removed.",
    )
    return redirect(url_for("admin.tournament_manage", tournament_id=tournament_id))


@bp.route("/tournaments/<int:tournament_id>/stages", methods=["POST"])
def add_stage(tournament_id: int):
    form = StageForm()
    if form.validate_on_submit():
        run_write(
            lambda: db.execute(
                """
                INSERT INTO stage (tournament_id, stage_order, name, format, best_of, points_win, points_draw,
                                   points_loss)
                SELECT %s, COALESCE(MAX(stage_order), 0) + 1, %s, %s, %s, %s, %s, %s
                  FROM stage WHERE tournament_id = %s
                """,
                (
                    tournament_id,
                    form.name.data,
                    form.format.data,
                    form.best_of.data,
                    form.points_win.data,
                    form.points_draw.data,
                    form.points_loss.data,
                    tournament_id,
                ),
            ),
            "Stage added.",
        )
    else:
        form_errors(form)
    return redirect(url_for("admin.tournament_manage", tournament_id=tournament_id))


@bp.route("/stages/<int:stage_id>/seeds", methods=["POST"])
def save_seeds(stage_id: int):
    stage = get_or_404("SELECT * FROM stage WHERE stage_id = %s", (stage_id,))
    seeds: list[tuple[int, int]] = []
    for key, value in request.form.items():
        if key.startswith("seed_") and value.strip():
            try:
                seeds.append((int(key[5:]), int(value)))
            except ValueError:
                flash("Seeds must be whole numbers.", "warning")
                return redirect(url_for("admin.tournament_manage", tournament_id=stage["tournament_id"]))

    def save():
        if db.scalar("SELECT COUNT(*) FROM tournament_match WHERE stage_id = %s", (stage_id,)):
            raise db.RuleViolation("Seeds cannot change once the bracket has been generated.", "NX080")
        db.execute("DELETE FROM stage_seed WHERE stage_id = %s", (stage_id,))
        for team_id, seed in seeds:
            db.execute(
                "INSERT INTO stage_seed (stage_id, team_id, seed) VALUES (%s, %s, %s)", (stage_id, team_id, seed)
            )

    run_write(save, f"{len(seeds)} seeds saved.")
    return redirect(url_for("admin.tournament_manage", tournament_id=stage["tournament_id"]))


@bp.route("/stages/<int:stage_id>/seed-from-standings", methods=["POST"])
def seed_from_standings(stage_id: int):
    stage = get_or_404("SELECT * FROM stage WHERE stage_id = %s", (stage_id,))
    prev = db.query_one(
        "SELECT stage_id FROM stage WHERE tournament_id = %s AND stage_order = %s",
        (stage["tournament_id"], stage["stage_order"] - 1),
    )
    top = request.form.get("top", type=int) or 4
    if prev:
        run_write(
            lambda: db.call("sp_seed_from_standings", (prev["stage_id"], stage_id, top)),
            f"Top {top} teams seeded from the previous stage.",
        )
    else:
        flash("There is no previous stage.", "warning")
    return redirect(url_for("admin.tournament_manage", tournament_id=stage["tournament_id"]))


@bp.route("/stages/<int:stage_id>/generate", methods=["POST"])
def generate_bracket(stage_id: int):
    stage = get_or_404(
        "SELECT s.*, d.kind FROM stage s JOIN tournament t ON t.tournament_id = s.tournament_id"
        " JOIN discipline d ON d.discipline_id = t.discipline_id WHERE s.stage_id = %s",
        (stage_id,),
    )
    form = GenerateBracketForm()
    form.venue_id.choices = _venue_choices(stage["kind"])
    if form.validate_on_submit():
        run_write(
            lambda: db.call(
                "sp_generate_bracket",
                (stage_id, form.first_start.data, form.slot_minutes.data, form.venue_id.data, form.gap_days.data),
            ),
            "Bracket generated and scheduled.",
        )
    else:
        form_errors(form)
    return redirect(url_for("admin.tournament_manage", tournament_id=stage["tournament_id"]))


@bp.route("/tournaments/<int:tournament_id>/prizes", methods=["POST"])
def add_prize(tournament_id: int):
    form = PrizeForm()
    if form.validate_on_submit():
        run_write(
            lambda: db.execute(
                """
                INSERT INTO prize_distribution (tournament_id, placement, share_pct) VALUES (%s, %s, %s)
                ON DUPLICATE KEY UPDATE share_pct = VALUES(share_pct)
                """,
                (tournament_id, form.placement.data, form.share_pct.data),
            ),
            "Prize share saved.",
        )
    else:
        form_errors(form)
    return redirect(url_for("admin.tournament_manage", tournament_id=tournament_id))


@bp.route("/tournaments/<int:tournament_id>/prizes/<int:placement>/delete", methods=["POST"])
def delete_prize(tournament_id: int, placement: int):
    run_write(
        lambda: db.execute(
            "DELETE FROM prize_distribution WHERE tournament_id = %s AND placement = %s", (tournament_id, placement)
        ),
        "Prize share removed.",
    )
    return redirect(url_for("admin.tournament_manage", tournament_id=tournament_id))


@bp.route("/tournaments/<int:tournament_id>/finalize", methods=["POST"])
def finalize(tournament_id: int):
    run_write(
        lambda: db.call("sp_finalize_tournament", (tournament_id,)),
        "Final standings computed and prize money allocated.",
    )
    return redirect(url_for("admin.tournament_manage", tournament_id=tournament_id))


# ---------------------------------------------------------------------------
# Match administration: schedule, cancel, officials (aggregation)
# ---------------------------------------------------------------------------
@bp.route("/matches/<int:match_id>", methods=["GET"])
def match_manage(match_id: int):
    m = get_or_404("SELECT * FROM v_match_summary WHERE match_id = %s", (match_id,))
    officials = db.query(
        """
        SELECT a.*, CONCAT(p.first_name, ' ', p.last_name) AS name FROM official_assignment a
          JOIN person p ON p.person_id = a.person_id WHERE a.match_id = %s
        """,
        (match_id,),
    )
    sched = ScheduleForm(
        formdata=None, venue_id=m["venue_id"], scheduled_start=m["scheduled_start"], scheduled_end=m["scheduled_end"]
    )
    sched.venue_id.choices = _venue_choices(m["discipline_kind"])
    assign = AssignOfficialForm(formdata=None)
    assign.person_id.choices = _official_choices(m["discipline_id"])
    history = db.query(
        "SELECT al.*, u.username FROM audit_log al LEFT JOIN app_user u ON u.user_id = al.changed_by"
        " WHERE al.match_id = %s ORDER BY al.audit_id DESC LIMIT 100",
        (match_id,),
    )
    return render_template(
        "admin/match_manage.html", m=m, officials=officials, sched=sched, assign=assign, history=history
    )


def _official_choices(discipline_id: int):
    rows = db.query(
        """
        SELECT o.person_id, CONCAT(p.first_name, ' ', p.last_name) AS name,
               GROUP_CONCAT(q.duty ORDER BY q.duty SEPARATOR ', ') AS duties
          FROM official o JOIN person p ON p.person_id = o.person_id
          LEFT JOIN official_qualification q ON q.person_id = o.person_id AND q.discipline_id = %s
         GROUP BY o.person_id, p.first_name, p.last_name
         ORDER BY COUNT(q.duty) = 0, name
        """,
        (discipline_id,),
    )
    return [(r["person_id"], f"{r['name']} - {r['duties'] or 'not qualified'}") for r in rows]


@bp.route("/matches/<int:match_id>/schedule", methods=["POST"])
def match_schedule(match_id: int):
    m = get_or_404("SELECT * FROM v_match_summary WHERE match_id = %s", (match_id,))
    form = ScheduleForm()
    form.venue_id.choices = _venue_choices(m["discipline_kind"])
    if form.validate_on_submit():
        run_write(
            lambda: db.execute(
                "UPDATE tournament_match SET venue_id = %s, scheduled_start = %s, scheduled_end = %s"
                " WHERE match_id = %s",
                (form.venue_id.data, form.scheduled_start.data, form.scheduled_end.data, match_id),
            ),
            "Match rescheduled.",
        )
    else:
        form_errors(form)
    return redirect(url_for("admin.match_manage", match_id=match_id))


@bp.route("/matches/<int:match_id>/cancel", methods=["POST"])
def match_cancel(match_id: int):
    run_write(
        lambda: db.execute("UPDATE tournament_match SET status = 'CANCELLED' WHERE match_id = %s", (match_id,)),
        "Match cancelled.",
    )
    return redirect(url_for("admin.match_manage", match_id=match_id))


@bp.route("/matches/<int:match_id>/officials", methods=["POST"])
def assign_official(match_id: int):
    m = get_or_404("SELECT discipline_id FROM v_match_summary WHERE match_id = %s", (match_id,))
    form = AssignOfficialForm()
    form.person_id.choices = _official_choices(m["discipline_id"])
    if form.validate_on_submit():
        run_write(
            lambda: db.execute(
                "INSERT INTO official_assignment (match_id, person_id, duty, assigned_by) VALUES (%s, %s, %s, %s)",
                (match_id, form.person_id.data, form.duty.data, g.user["user_id"]),
            ),
            "Official assigned.",
        )
    else:
        form_errors(form)
    return redirect(url_for("admin.match_manage", match_id=match_id))


@bp.route("/matches/<int:match_id>/officials/<int:person_id>/delete", methods=["POST"])
def remove_official(match_id: int, person_id: int):
    run_write(
        lambda: db.execute(
            "DELETE FROM official_assignment WHERE match_id = %s AND person_id = %s", (match_id, person_id)
        ),
        "Assignment removed.",
    )
    return redirect(url_for("admin.match_manage", match_id=match_id))


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------
@bp.route("/users", methods=["GET", "POST"])
def users():
    form = UserForm()
    form.person_id.choices = [(0, "-")] + [
        (r["person_id"], r["name"])
        for r in db.query(
            "SELECT o.person_id, CONCAT(p.first_name, ' ', p.last_name) AS name FROM official o"
            " JOIN person p ON p.person_id = o.person_id"
            " WHERE o.person_id NOT IN (SELECT person_id FROM app_user WHERE person_id IS NOT NULL) ORDER BY name"
        )
    ]
    form.club_id.choices = [(0, "-")] + [
        (r["club_id"], r["name"]) for r in db.query("SELECT club_id, name FROM club ORDER BY name")
    ]
    if form.validate_on_submit():

        def create():
            uid = db.execute(
                "INSERT INTO app_user (username, email, password_hash, role, person_id) VALUES (%s, %s, %s, %s, %s)",
                (
                    form.username.data,
                    form.email.data.lower(),
                    generate_password_hash(form.password.data),
                    form.role.data,
                    form.person_id.data or None if form.role.data == "REFEREE" else None,
                ),
            )
            if form.role.data == "MANAGER" and form.club_id.data:
                db.execute("INSERT INTO club_manager (user_id, club_id) VALUES (%s, %s)", (uid, form.club_id.data))

        if run_write(create, f"User {form.username.data} created."):
            return redirect(url_for("admin.users"))
    elif request.method == "POST":
        form_errors(form)
    rows = db.query(
        """
        SELECT u.user_id, u.username, u.email, u.role, u.is_active, u.created_at,
               CONCAT(p.first_name, ' ', p.last_name) AS official,
               (SELECT GROUP_CONCAT(c.name SEPARATOR ', ') FROM club_manager cm JOIN club c ON c.club_id = cm.club_id
                 WHERE cm.user_id = u.user_id) AS clubs
          FROM app_user u LEFT JOIN person p ON p.person_id = u.person_id ORDER BY u.role, u.username
        """
    )
    return render_template("admin/users.html", form=form, users=rows)
