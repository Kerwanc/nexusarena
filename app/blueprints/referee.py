"""Referee / Match admin: record segments, scores, events and stats; certify."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import db
from ..auth import role_required
from ..forms import EventForm, SegmentForm
from ..helpers import form_errors, get_or_404, run_write

bp = Blueprint("referee", __name__, url_prefix="/referee")


@bp.before_request
@role_required("REFEREE")
def _referee_only():
    return None


def _assignment(match_id: int) -> tuple[dict, dict]:
    """Match + my assignment; 403 if I am not an official of that match."""
    m = get_or_404("SELECT * FROM v_match_summary WHERE match_id = %s", (match_id,))
    a = db.query_one(
        "SELECT * FROM official_assignment WHERE match_id = %s AND person_id = %s", (match_id, g.user["person_id"])
    )
    if a is None:
        abort(403)
    return m, a


def _back(match_id: int):
    return redirect(url_for("referee.console", match_id=match_id))


@bp.route("/")
def dashboard():
    rows = db.query(
        """
        SELECT ms.*, a.duty FROM official_assignment a JOIN v_match_summary ms ON ms.match_id = a.match_id
         WHERE a.person_id = %s ORDER BY ms.scheduled_start
        """,
        (g.user["person_id"],),
    )
    to_certify = [r for r in rows if r["status"] == "COMPLETED" and r["duty"] == "REFEREE"]
    active = [r for r in rows if r["status"] in ("SCHEDULED", "LIVE")]
    done = [r for r in rows if r["status"] == "CERTIFIED"][-10:][::-1]
    qualifications = db.query(
        """
        SELECT d.name AS discipline, q.duty, q.qualified_since FROM official_qualification q
          JOIN discipline d ON d.discipline_id = q.discipline_id WHERE q.person_id = %s ORDER BY d.name
        """,
        (g.user["person_id"],),
    )
    return render_template(
        "referee/dashboard.html", to_certify=to_certify, active=active, done=done, qualifications=qualifications
    )


@bp.route("/matches/<int:match_id>")
def console(match_id: int):
    m, a = _assignment(match_id)
    segments = db.query(
        """
        SELECT seg.segment_number, seg.label,
               MAX(CASE WHEN sc.slot = 1 THEN sc.points END) AS p1,
               MAX(CASE WHEN sc.slot = 2 THEN sc.points END) AS p2
          FROM match_segment seg LEFT JOIN segment_score sc
            ON sc.match_id = seg.match_id AND sc.segment_number = seg.segment_number
         WHERE seg.match_id = %s GROUP BY seg.segment_number, seg.label ORDER BY seg.segment_number
        """,
        (match_id,),
    )
    lineup = db.query(
        """
        SELECT l.person_id, l.slot, CONCAT(p.first_name, ' ', p.last_name) AS name, ep.gamertag
          FROM match_lineup l JOIN person p ON p.person_id = l.person_id
          LEFT JOIN esport_player ep ON ep.person_id = l.person_id
         WHERE l.match_id = %s ORDER BY l.slot, name
        """,
        (match_id,),
    )
    metrics = db.query(
        "SELECT * FROM metric_definition WHERE discipline_id = %s ORDER BY metric_id", (m["discipline_id"],)
    )
    stats = {
        (r["person_id"], r["metric_id"]): r["value"]
        for r in db.query("SELECT person_id, metric_id, value FROM player_match_stat WHERE match_id = %s", (match_id,))
    }
    events = db.query(
        """
        SELECT e.*, CONCAT(p.first_name, ' ', p.last_name) AS player FROM match_event e
          LEFT JOIN person p ON p.person_id = e.person_id WHERE e.match_id = %s ORDER BY e.event_id
        """,
        (match_id,),
    )
    next_no = (segments[-1]["segment_number"] + 1) if segments else 1
    seg_form = SegmentForm(formdata=None, label=f"{m['scoring_mode'] == 'POINTS_SUM' and 'P' or ''}{next_no}")
    ev_form = EventForm(formdata=None)
    _event_choices(ev_form, segments, lineup)
    return render_template(
        "referee/console.html",
        m=m,
        a=a,
        segments=segments,
        lineup=lineup,
        metrics=metrics,
        stats=stats,
        events=events,
        seg_form=seg_form,
        ev_form=ev_form,
        next_no=next_no,
    )


def _event_choices(form: EventForm, segments, lineup) -> None:
    form.segment_number.choices = [(0, "-")] + [(s["segment_number"], s["label"]) for s in segments]
    form.person_id.choices = [(0, "-")] + [
        (p["person_id"], f"[{p['slot']}] {p['gamertag'] or p['name']}") for p in lineup
    ]


@bp.route("/matches/<int:match_id>/status", methods=["POST"])
def set_status(match_id: int):
    m, _a = _assignment(match_id)
    target = request.form.get("status")
    allowed = {"SCHEDULED": {"LIVE"}, "LIVE": {"COMPLETED"}, "COMPLETED": {"LIVE"}}
    if target not in allowed.get(m["status"], set()):
        flash(f"Cannot move a {m['status'].lower()} match to {str(target).lower()}.", "warning")
        return _back(match_id)
    run_write(
        lambda: db.execute("UPDATE tournament_match SET status = %s WHERE match_id = %s", (target, match_id)),
        f"Match is now {target.lower()}.",
    )
    return _back(match_id)


@bp.route("/matches/<int:match_id>/segments", methods=["POST"])
def add_segment(match_id: int):
    _assignment(match_id)
    form = SegmentForm()
    if form.validate_on_submit():

        def add():
            n = db.scalar(
                "SELECT COALESCE(MAX(segment_number), 0) + 1 FROM match_segment WHERE match_id = %s", (match_id,)
            )
            db.execute(
                "INSERT INTO match_segment (match_id, segment_number, label) VALUES (%s, %s, %s)",
                (match_id, n, form.label.data),
            )
            db.execute(
                "INSERT INTO segment_score (match_id, segment_number, slot, points) VALUES"
                " (%s, %s, 1, %s), (%s, %s, 2, %s)",
                (match_id, n, form.points1.data, match_id, n, form.points2.data),
            )

        run_write(add, "Segment recorded.")
    else:
        form_errors(form)
    return _back(match_id)


@bp.route("/matches/<int:match_id>/segments/<int:number>", methods=["POST"])
def update_segment(match_id: int, number: int):
    _assignment(match_id)
    form = SegmentForm()
    if form.validate_on_submit():

        def update():
            db.execute(
                "UPDATE match_segment SET label = %s WHERE match_id = %s AND segment_number = %s",
                (form.label.data, match_id, number),
            )
            for slot, pts in ((1, form.points1.data), (2, form.points2.data)):
                db.execute(
                    """
                    INSERT INTO segment_score (match_id, segment_number, slot, points) VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE points = VALUES(points)
                    """,
                    (match_id, number, slot, pts),
                )

        run_write(update, "Segment corrected (logged in the audit trail).")
    else:
        form_errors(form)
    return _back(match_id)


@bp.route("/matches/<int:match_id>/segments/<int:number>/delete", methods=["POST"])
def delete_segment(match_id: int, number: int):
    _assignment(match_id)

    def delete():
        if db.scalar(
            "SELECT COUNT(*) FROM match_event WHERE match_id = %s AND segment_number = %s", (match_id, number)
        ):
            raise db.RuleViolation("Delete the events of this segment first.", "FK")
        db.execute("DELETE FROM segment_score WHERE match_id = %s AND segment_number = %s", (match_id, number))
        db.execute("DELETE FROM match_segment WHERE match_id = %s AND segment_number = %s", (match_id, number))

    run_write(delete, "Segment removed.")
    return _back(match_id)


@bp.route("/matches/<int:match_id>/events", methods=["POST"])
def add_event(match_id: int):
    _m, _a = _assignment(match_id)
    form = EventForm()
    form.segment_number.choices = [(0, "-")] + [
        (r["segment_number"], "")
        for r in db.query("SELECT segment_number FROM match_segment WHERE match_id = %s", (match_id,))
    ]
    lineup = db.query("SELECT person_id, slot FROM match_lineup WHERE match_id = %s", (match_id,))
    form.person_id.choices = [(0, "-")] + [(r["person_id"], "") for r in lineup]
    if form.validate_on_submit():
        slot = next((r["slot"] for r in lineup if r["person_id"] == form.person_id.data), None)
        run_write(
            lambda: db.execute(
                """
                INSERT INTO match_event (match_id, segment_number, slot, person_id, event_type, game_clock, note,
                                         recorded_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    match_id,
                    form.segment_number.data or None,
                    slot,
                    form.person_id.data or None,
                    form.event_type.data,
                    form.game_clock.data or None,
                    form.note.data or None,
                    g.user["person_id"],
                ),
            ),
            "Event recorded.",
        )
    else:
        form_errors(form)
    return _back(match_id)


@bp.route("/matches/<int:match_id>/events/<int:event_id>/delete", methods=["POST"])
def delete_event(match_id: int, event_id: int):
    _assignment(match_id)
    run_write(
        lambda: db.execute("DELETE FROM match_event WHERE event_id = %s AND match_id = %s", (event_id, match_id)),
        "Event removed.",
    )
    return _back(match_id)


@bp.route("/matches/<int:match_id>/stats", methods=["POST"])
def save_stats(match_id: int):
    """Grid of inputs named stat_<person>_<metric>; empty cells delete the value."""
    _assignment(match_id)
    cells: list[tuple[int, int, Decimal | None]] = []
    for key, raw in request.form.items():
        if not key.startswith("stat_"):
            continue
        try:
            _, person_id, metric_id = key.split("_")
            value = Decimal(raw.strip()) if raw.strip() else None
            cells.append((int(person_id), int(metric_id), value))
        except (ValueError, InvalidOperation):
            flash(f"Invalid number: {raw!r}", "warning")
            return _back(match_id)

    def save():
        existing = {
            (r["person_id"], r["metric_id"]): r["value"]
            for r in db.query(
                "SELECT person_id, metric_id, value FROM player_match_stat WHERE match_id = %s", (match_id,)
            )
        }
        for person_id, metric_id, value in cells:
            old = existing.get((person_id, metric_id))
            if value is None and old is not None:
                db.execute(
                    "DELETE FROM player_match_stat WHERE match_id = %s AND person_id = %s AND metric_id = %s",
                    (match_id, person_id, metric_id),
                )
            elif value is not None and old is None:
                db.execute(
                    "INSERT INTO player_match_stat (match_id, person_id, metric_id, value) VALUES (%s, %s, %s, %s)",
                    (match_id, person_id, metric_id, value),
                )
            elif value is not None and value != old:
                db.execute(
                    "UPDATE player_match_stat SET value = %s WHERE match_id = %s AND person_id = %s AND metric_id = %s",
                    (value, match_id, person_id, metric_id),
                )

    run_write(save, "Statistics saved.")
    return _back(match_id)


@bp.route("/matches/<int:match_id>/certify", methods=["POST"])
def certify(match_id: int):
    _m, a = _assignment(match_id)
    if a["duty"] != "REFEREE":
        abort(403)
    forfeit = request.form.get("forfeit_slot", type=int)
    if forfeit not in (None, 1, 2):
        abort(400)
    if run_write(
        lambda: db.call("sp_certify_match", (match_id, g.user["person_id"], forfeit)),
        "Result certified - it is now immutable and the bracket advanced.",
    ):
        return redirect(url_for("public.match", match_id=match_id))
    return _back(match_id)
