"""Team Manager: club teams, temporal rosters (contracts, transfers), lineups."""

from __future__ import annotations

from datetime import date, timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import db
from ..auth import role_required
from ..forms import ContractForm, EndContractForm, PlayerForm, TransferForm
from ..helpers import form_errors, get_or_404, run_write

bp = Blueprint("manager", __name__, url_prefix="/manager")


@bp.before_request
@role_required("MANAGER")
def _manager_only():
    return None


def _my_team(team_id: int) -> dict:
    """The team, if it belongs to a club managed by the current user (else 403/404)."""
    team = get_or_404(
        """
        SELECT t.*, c.name AS club_name, d.name AS discipline, d.kind, d.players_per_side
          FROM team t JOIN club c ON c.club_id = t.club_id JOIN discipline d ON d.discipline_id = t.discipline_id
         WHERE t.team_id = %s
        """,
        (team_id,),
    )
    owns = db.scalar(
        "SELECT COUNT(*) FROM club_manager WHERE user_id = %s AND club_id = %s", (g.user["user_id"], team["club_id"])
    )
    if not owns:
        abort(403)
    return team


@bp.route("/")
def dashboard():
    teams = db.query(
        """
        SELECT t.team_id, t.name, t.short_code, c.name AS club_name, d.name AS discipline, d.kind,
               (SELECT COUNT(*) FROM contract k WHERE k.team_id = t.team_id AND k.start_date <= CURRENT_DATE
                   AND (k.end_date IS NULL OR k.end_date >= CURRENT_DATE)) AS squad,
               d.players_per_side
          FROM club_manager cm JOIN club c ON c.club_id = cm.club_id
          JOIN team t ON t.club_id = c.club_id JOIN discipline d ON d.discipline_id = t.discipline_id
         WHERE cm.user_id = %s ORDER BY c.name, d.name
        """,
        (g.user["user_id"],),
    )
    upcoming = db.query(
        """
        SELECT ms.*, mp.slot AS my_slot, mp.team_id AS my_team,
               (SELECT COUNT(*) FROM match_lineup l WHERE l.match_id = ms.match_id AND l.slot = mp.slot) AS lineup
          FROM match_participant mp
          JOIN team t ON t.team_id = mp.team_id
          JOIN club_manager cm ON cm.club_id = t.club_id AND cm.user_id = %s
          JOIN v_match_summary ms ON ms.match_id = mp.match_id
         WHERE ms.status IN ('SCHEDULED', 'LIVE') ORDER BY ms.scheduled_start
        """,
        (g.user["user_id"],),
    )
    return render_template("manager/dashboard.html", teams=teams, upcoming=upcoming)


def _detail_choices(team: dict, form: ContractForm) -> None:
    if team["kind"] == "PHYSICAL":
        form.position_id.choices = [
            (r["position_id"], r["name"])
            for r in db.query(
                "SELECT position_id, name FROM sport_position WHERE discipline_id = %s ORDER BY position_id",
                (team["discipline_id"],),
            )
        ]
        form.role_id.choices = [(0, "-")]
    else:
        form.role_id.choices = [
            (r["role_id"], r["name"])
            for r in db.query(
                "SELECT role_id, name FROM esport_role WHERE discipline_id = %s ORDER BY role_id",
                (team["discipline_id"],),
            )
        ]
        form.position_id.choices = [(0, "-")]


def _insert_contract(team: dict, form: ContractForm, player_id: int, start, end, ctype: str) -> int:
    contract_id = db.execute(
        "INSERT INTO contract (player_id, team_id, start_date, end_date, contract_type) VALUES (%s, %s, %s, %s, %s)",
        (player_id, team["team_id"], start, end, ctype),
    )
    if team["kind"] == "PHYSICAL":
        if form.jersey_number.data is None:
            raise db.RuleViolation("A jersey number is required for athletes.", "NX043")
        db.execute(
            "INSERT INTO contract_athlete (contract_id, jersey_number, position_id) VALUES (%s, %s, %s)",
            (contract_id, form.jersey_number.data, form.position_id.data),
        )
    else:
        db.execute(
            "INSERT INTO contract_esport (contract_id, role_id) VALUES (%s, %s)", (contract_id, form.role_id.data)
        )
    return contract_id


@bp.route("/teams/<int:team_id>")
def team(team_id: int):
    t = _my_team(team_id)
    try:
        on_date = date.fromisoformat(request.args.get("on", ""))
    except ValueError:
        on_date = date.today()
    roster = db.query(
        """
        SELECT * FROM v_player_career
         WHERE team_id = %s AND start_date <= %s AND (end_date IS NULL OR end_date >= %s)
         ORDER BY jersey_number, gamertag
        """,
        (team_id, on_date, on_date),
    )
    history = db.query("SELECT * FROM v_player_career WHERE team_id = %s ORDER BY start_date DESC", (team_id,))
    player_kind = "ATHLETE" if t["kind"] == "PHYSICAL" else "ESPORT"
    free_agents = db.query(
        """
        SELECT pl.person_id, CONCAT(pe.first_name, ' ', pe.last_name) AS name, ep.gamertag
          FROM player pl JOIN person pe ON pe.person_id = pl.person_id
          LEFT JOIN esport_player ep ON ep.person_id = pl.person_id
         WHERE pl.kind = %s AND NOT EXISTS (
                SELECT 1 FROM contract c JOIN team tt ON tt.team_id = c.team_id
                 WHERE c.player_id = pl.person_id AND tt.discipline_id = %s
                   AND (c.end_date IS NULL OR c.end_date >= CURRENT_DATE))
         ORDER BY name
        """,
        (player_kind, t["discipline_id"]),
    )
    transfer_targets = db.query(
        """
        SELECT c.player_id, CONCAT(pe.first_name, ' ', pe.last_name) AS name, ep.gamertag, tt.name AS team_name
          FROM contract c JOIN team tt ON tt.team_id = c.team_id
          JOIN person pe ON pe.person_id = c.player_id LEFT JOIN esport_player ep ON ep.person_id = c.player_id
         WHERE tt.discipline_id = %s AND tt.team_id <> %s
           AND c.start_date <= CURRENT_DATE AND (c.end_date IS NULL OR c.end_date >= CURRENT_DATE)
         ORDER BY tt.name, name
        """,
        (t["discipline_id"], team_id),
    )
    sign_form = ContractForm(formdata=None, start_date=date.today())
    sign_form.player_id.choices = [
        (p["person_id"], p["name"] + (f" ({p['gamertag']})" if p["gamertag"] else "")) for p in free_agents
    ]
    _detail_choices(t, sign_form)
    transfer_form = TransferForm(formdata=None, start_date=date.today())
    transfer_form.player_id.choices = [
        (p["player_id"], f"{p['name']}{' (' + p['gamertag'] + ')' if p['gamertag'] else ''} - {p['team_name']}")
        for p in transfer_targets
    ]
    _detail_choices(t, transfer_form)
    new_form = ContractForm(formdata=None, start_date=date.today())
    _detail_choices(t, new_form)
    return render_template(
        "manager/team.html",
        t=t,
        roster=roster,
        history=history,
        on_date=on_date,
        sign_form=sign_form,
        transfer_form=transfer_form,
        new_form=new_form,
        player_form=PlayerForm(formdata=None),
        end_form=EndContractForm(formdata=None),
    )


@bp.route("/teams/<int:team_id>/sign", methods=["POST"])
def sign(team_id: int):
    t = _my_team(team_id)
    form = ContractForm()
    form.player_id.choices = [(int(request.form.get("player_id", 0) or 0), "")]
    _detail_choices(t, form)
    if form.validate_on_submit():
        run_write(
            lambda: _insert_contract(
                t, form, form.player_id.data, form.start_date.data, form.end_date.data, form.contract_type.data
            ),
            "Contract signed.",
        )
    else:
        form_errors(form)
    return redirect(url_for("manager.team", team_id=team_id))


@bp.route("/teams/<int:team_id>/new-player", methods=["POST"])
def new_player(team_id: int):
    t = _my_team(team_id)
    pform = PlayerForm()
    cform = ContractForm()
    cform.player_id.choices = [(0, "")]
    _detail_choices(t, cform)
    if pform.validate() and cform.start_date.validate(cform) and cform.contract_type.validate(cform):

        def create():
            pid = db.execute(
                "INSERT INTO person (first_name, last_name, birth_date, nationality) VALUES (%s, %s, %s, %s)",
                (
                    pform.first_name.data,
                    pform.last_name.data,
                    pform.birth_date.data,
                    (pform.nationality.data or "").upper() or None,
                ),
            )
            if t["kind"] == "PHYSICAL":
                db.execute("INSERT INTO player (person_id, kind) VALUES (%s, 'ATHLETE')", (pid,))
                db.execute(
                    "INSERT INTO athlete (person_id, height_cm, dominant_side) VALUES (%s, %s, %s)",
                    (pid, pform.height_cm.data, pform.dominant_side.data or None),
                )
            else:
                if not pform.gamertag.data:
                    raise db.RuleViolation("Esports players need a gamertag.", "NOT NULL")
                db.execute("INSERT INTO player (person_id, kind) VALUES (%s, 'ESPORT')", (pid,))
                db.execute(
                    "INSERT INTO esport_player (person_id, gamertag) VALUES (%s, %s)", (pid, pform.gamertag.data)
                )
            _insert_contract(t, cform, pid, cform.start_date.data, cform.end_date.data, cform.contract_type.data)

        run_write(create, f"{pform.first_name.data} {pform.last_name.data} created and signed.")
    else:
        form_errors(pform)
        form_errors(cform)
    return redirect(url_for("manager.team", team_id=team_id))


@bp.route("/teams/<int:team_id>/transfer", methods=["POST"])
def transfer(team_id: int):
    """Transfer in: ends the player's current contract the day before and links both contracts."""
    t = _my_team(team_id)
    form = TransferForm()
    form.player_id.choices = [(int(request.form.get("player_id", 0) or 0), "")]
    _detail_choices(t, form)
    if not form.validate_on_submit():
        form_errors(form)
        return redirect(url_for("manager.team", team_id=team_id))
    start = form.start_date.data

    def do_transfer():
        current = db.query_one(
            """
            SELECT c.contract_id, c.start_date FROM contract c JOIN team tt ON tt.team_id = c.team_id
             WHERE c.player_id = %s AND tt.discipline_id = %s AND c.start_date < %s
               AND (c.end_date IS NULL OR c.end_date >= %s)
             FOR UPDATE
            """,
            (form.player_id.data, t["discipline_id"], start, start),
        )
        if current is None:
            raise db.RuleViolation("The player has no running contract to transfer from.", "NX045")
        db.execute(
            "UPDATE contract SET end_date = %s WHERE contract_id = %s",
            (start - timedelta(days=1), current["contract_id"]),
        )
        new_id = _insert_contract(t, form, form.player_id.data, start, form.end_date.data, form.contract_type.data)
        db.execute(
            "INSERT INTO transfer (from_contract_id, to_contract_id, transfer_date, fee, currency)"
            " VALUES (%s, %s, %s, %s, %s)",
            (current["contract_id"], new_id, start, form.fee.data, form.currency.data.upper()),
        )

    run_write(do_transfer, "Transfer completed.")
    return redirect(url_for("manager.team", team_id=team_id))


@bp.route("/contracts/<int:contract_id>/end", methods=["POST"])
def end_contract(contract_id: int):
    contract = get_or_404("SELECT * FROM contract WHERE contract_id = %s", (contract_id,))
    _my_team(contract["team_id"])
    form = EndContractForm()
    if form.validate_on_submit():
        run_write(
            lambda: db.execute(
                "UPDATE contract SET end_date = %s WHERE contract_id = %s", (form.end_date.data, contract_id)
            ),
            "Contract ended.",
        )
    else:
        form_errors(form)
    return redirect(url_for("manager.team", team_id=contract["team_id"]))


@bp.route("/matches/<int:match_id>/lineup", methods=["GET", "POST"])
def lineup(match_id: int):
    m = get_or_404("SELECT * FROM v_match_summary WHERE match_id = %s", (match_id,))
    side = db.query_one(
        """
        SELECT mp.slot, mp.team_id FROM match_participant mp JOIN team t ON t.team_id = mp.team_id
          JOIN club_manager cm ON cm.club_id = t.club_id AND cm.user_id = %s
         WHERE mp.match_id = %s ORDER BY mp.slot LIMIT 1
        """,
        (g.user["user_id"], match_id),
    )
    if side is None:
        abort(403)
    team_ = _my_team(side["team_id"])
    match_day = m["scheduled_start"].date()
    if request.method == "POST":
        selected = {int(x) for x in request.form.getlist("players") if x.isdigit()}
        starters = {int(x) for x in request.form.getlist("starters") if x.isdigit()}

        def save():
            db.execute("DELETE FROM match_lineup WHERE match_id = %s AND slot = %s", (match_id, side["slot"]))
            for pid in sorted(selected):
                db.execute(
                    "INSERT INTO match_lineup (match_id, person_id, slot, is_starter) VALUES (%s, %s, %s, %s)",
                    (match_id, pid, side["slot"], pid in starters),
                )

        if m["status"] not in ("SCHEDULED", "LIVE"):
            flash("The lineup can only change before the match is completed.", "warning")
        elif run_write(save, f"Lineup saved ({len(selected)} players)."):
            return redirect(url_for("manager.dashboard"))
    roster = db.query(
        """
        SELECT * FROM v_player_career
         WHERE team_id = %s AND start_date <= %s AND (end_date IS NULL OR end_date >= %s)
         ORDER BY jersey_number, gamertag
        """,
        (side["team_id"], match_day, match_day),
    )
    current = {
        r["person_id"]: r["is_starter"]
        for r in db.query(
            "SELECT person_id, is_starter FROM match_lineup WHERE match_id = %s AND slot = %s", (match_id, side["slot"])
        )
    }
    return render_template("manager/lineup.html", m=m, team=team_, roster=roster, current=current, slot=side["slot"])
