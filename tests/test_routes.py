"""HTTP routes: rendering, authentication, RBAC, CSRF and the main role flows."""

from __future__ import annotations

import pytest

from app import create_app

from .conftest import DEMO_PASSWORD, TEST_DB, login

PUBLIC_PAGES = [
    "/",
    "/tournaments",
    "/tournaments?discipline=5",
    "/tournaments/1",
    "/tournaments/3",
    "/tournaments/4",
    "/tournaments/6",
    "/matches/1",
    "/clubs",
    "/teams/1",
    "/teams/2?on=2025-09-01",
    "/players/101",
    "/venues",
    "/auth/login",
    "/auth/register",
]


@pytest.mark.parametrize("url", PUBLIC_PAGES)
def test_public_pages_render(client, url):
    assert client.get(url).status_code == 200


def test_unknown_pages_return_404(client):
    assert client.get("/tournaments/999999").status_code == 404
    assert client.get("/matches/999999").status_code == 404


def test_login_success_redirects_to_role_home(client):
    response = login(client, "admin")
    assert response.status_code == 302 and response.headers["Location"].endswith("/admin/")


def test_login_with_wrong_password_fails(client):
    response = client.post("/auth/login", data={"username": "admin", "password": "wrong-password"})
    assert response.status_code == 200
    assert b"Invalid username or password" in response.data


def test_register_creates_read_only_analyst(client, app):
    response = client.post(
        "/auth/register",
        data={"username": "fan42", "email": "fan42@example.com", "password": "longpassword", "confirm": "longpassword"},
    )
    assert response.status_code == 302
    login(client, "fan42", "longpassword")
    assert client.get("/analytics/").status_code == 200
    assert client.get("/admin/").status_code == 403


@pytest.mark.parametrize(
    ("user", "url", "expected"),
    [
        (None, "/admin/", 302),
        (None, "/analytics/", 302),
        ("analyst", "/admin/", 403),
        ("analyst", "/manager/", 403),
        ("analyst", "/referee/", 403),
        ("manager1", "/admin/users", 403),
        ("manager1", "/referee/", 403),
        ("referee1", "/manager/", 403),
        ("referee1", "/admin/tournaments/1", 403),
        ("admin", "/referee/", 403),
        ("manager1", "/manager/teams/5", 403),  # Ironclad SC belongs to manager2
        ("referee1", "/referee/matches/1", 403),  # not assigned to that match
        ("analyst", "/analytics/head-to-head?a=1&b=30", 200),
        ("admin", "/admin/audit?match=56", 200),
        ("manager1", "/manager/teams/1", 200),
        ("referee2", "/referee/", 200),
    ],
)
def test_role_based_access_control(client, user, url, expected):
    if user:
        login(client, user)
    assert client.get(url).status_code == expected


def test_csrf_token_required_for_posts():
    csrf_app = create_app({"TESTING": True, "DB_NAME": TEST_DB, "SECRET_KEY": "test"})
    c = csrf_app.test_client()
    response = c.post("/auth/login", data={"username": "admin", "password": DEMO_PASSWORD})
    assert response.status_code == 400
    assert b"Form expired" in response.data or b"CSRF" in response.data


def test_passwords_are_hashed(app):
    from app import db

    with app.test_request_context():
        stored = db.scalar("SELECT password_hash FROM app_user WHERE username = 'admin'")
    assert stored.startswith(("scrypt:", "pbkdf2:")) and DEMO_PASSWORD not in stored


# ---------------------------------------------------------------------------
# Flows that write data (database reloaded first)
# ---------------------------------------------------------------------------


def _query(app, sql, params=()):
    from app import db

    with app.test_request_context():
        return db.query(sql, params)


def test_referee_corrects_then_certifies_and_result_locks(app, client, fresh_db):
    match = _query(
        app,
        "SELECT ms.* FROM v_match_summary ms JOIN official_assignment a ON a.match_id = ms.match_id"
        " WHERE ms.status = 'COMPLETED' AND a.person_id = 7 AND a.duty = 'REFEREE' ORDER BY ms.match_id LIMIT 1",
    )[0]
    mid = match["match_id"]
    login(client, "referee2")
    assert client.get(f"/referee/matches/{mid}").status_code == 200

    seg = _query(app, "SELECT * FROM segment_score WHERE match_id = %s AND segment_number = 1 ORDER BY slot", (mid,))
    label = _query(app, "SELECT label FROM match_segment WHERE match_id = %s AND segment_number = 1", (mid,))[0]
    p1, p2 = seg[0]["points"], seg[1]["points"]
    if p1 > p2:  # correct the loser's score by one point so the segment winner is unchanged
        p2 -= 1
    else:
        p1 -= 1
    client.post(f"/referee/matches/{mid}/segments/1", data={"label": label["label"], "points1": p1, "points2": p2})
    audit = _query(
        app,
        "SELECT * FROM audit_log WHERE match_id = %s AND table_name = 'segment_score' AND action = 'UPDATE'"
        " ORDER BY audit_id DESC LIMIT 1",
        (mid,),
    )
    assert audit and audit[0]["changed_by"] == 5  # referee2's user id

    response = client.post(f"/referee/matches/{mid}/certify", data={})
    assert response.status_code == 302
    after = _query(app, "SELECT * FROM v_match_summary WHERE match_id = %s", (mid,))[0]
    assert after["status"] == "CERTIFIED"
    winner = after["winner_team_id"]
    assert (
        _query(
            app,
            "SELECT team_id FROM match_participant WHERE match_id = %s AND slot = %s",
            (after["winner_to_match_id"], after["winner_to_slot"]),
        )[0]["team_id"]
        == winner
    )

    # any later change through the app is refused by the database
    before = _query(app, "SELECT points FROM segment_score WHERE match_id = %s ORDER BY segment_number, slot", (mid,))
    response = client.post(
        f"/referee/matches/{mid}/segments/1", data={"label": "x", "points1": 0, "points2": 99}, follow_redirects=True
    )
    assert b"NX020" in response.data
    assert (
        _query(app, "SELECT points FROM segment_score WHERE match_id = %s ORDER BY segment_number, slot", (mid,))
        == before
    )


def test_referee_cannot_record_metric_of_wrong_discipline_via_grid(app, client, fresh_db):
    mid = _query(
        app,
        "SELECT ms.match_id FROM v_match_summary ms JOIN official_assignment a ON a.match_id = ms.match_id"
        " WHERE ms.status = 'COMPLETED' AND a.person_id = 7 ORDER BY ms.match_id LIMIT 1",
    )[0]["match_id"]
    person = _query(app, "SELECT MIN(person_id) AS p FROM match_lineup WHERE match_id = %s", (mid,))[0]["p"]
    pts = _query(app, "SELECT metric_id FROM metric_definition WHERE code = 'PTS'")[0]["metric_id"]
    login(client, "referee2")
    response = client.post(f"/referee/matches/{mid}/stats", data={f"stat_{person}_{pts}": "12"}, follow_redirects=True)
    assert b"NX030" in response.data
    assert not _query(app, "SELECT 1 FROM player_match_stat WHERE match_id = %s AND metric_id = %s", (mid, pts))


def test_admin_generates_bracket_for_open_tournament(app, client, fresh_db):
    stage = _query(
        app,
        "SELECT s.stage_id FROM stage s JOIN tournament t ON t.tournament_id = s.tournament_id"
        " WHERE t.name = 'Winter Rocket Invitational'",
    )[0]["stage_id"]
    login(client, "admin")
    client.post(
        f"/admin/stages/{stage}/generate",
        data={"venue_id": 7, "first_start": "2026-12-12T15:00", "slot_minutes": 90, "gap_days": 1},
    )
    rows = _query(app, "SELECT * FROM tournament_match WHERE stage_id = %s", (stage,))
    assert len(rows) == 3  # 4 teams single elimination


def test_admin_double_booking_shows_database_message(app, client, fresh_db):
    a, b = _query(
        app, "SELECT * FROM tournament_match WHERE stage_id = 1 AND status = 'SCHEDULED' ORDER BY match_id LIMIT 2"
    )
    login(client, "admin")
    response = client.post(
        f"/admin/matches/{a['match_id']}/schedule",
        data={
            "venue_id": b["venue_id"],
            "scheduled_start": b["scheduled_start"].strftime("%Y-%m-%dT%H:%M"),
            "scheduled_end": b["scheduled_end"].strftime("%Y-%m-%dT%H:%M"),
        },
        follow_redirects=True,
    )
    assert b"NX001" in response.data and b"double-booked" in response.data


def test_manager_sets_lineup(app, client, fresh_db):
    match = _query(
        app,
        "SELECT ms.match_id, mp.slot, mp.team_id FROM v_match_summary ms"
        " JOIN match_participant mp ON mp.match_id = ms.match_id"
        " JOIN team t ON t.team_id = mp.team_id JOIN club_manager cm ON cm.club_id = t.club_id AND cm.user_id = 2"
        " WHERE ms.status = 'SCHEDULED' ORDER BY ms.scheduled_start LIMIT 1",
    )[0]
    day = _query(
        app, "SELECT DATE(scheduled_start) AS d FROM tournament_match WHERE match_id = %s", (match["match_id"],)
    )[0]["d"]
    roster = _query(
        app,
        "SELECT player_id FROM contract WHERE team_id = %s AND start_date <= %s"
        " AND (end_date IS NULL OR end_date >= %s)",
        (match["team_id"], day, day),
    )
    chosen = [str(r["player_id"]) for r in roster[:3]]
    login(client, "manager1")
    assert client.get(f"/manager/matches/{match['match_id']}/lineup").status_code == 200
    client.post(f"/manager/matches/{match['match_id']}/lineup", data={"players": chosen, "starters": chosen})
    saved = _query(
        app, "SELECT person_id FROM match_lineup WHERE match_id = %s AND slot = %s", (match["match_id"], match["slot"])
    )
    assert sorted(str(r["person_id"]) for r in saved) == sorted(chosen)


def test_manager_transfer_keeps_history(app, client, fresh_db):
    # manager1 runs Aurora Athletic; bring in a basketball player from another club
    target = _query(
        app,
        "SELECT c.player_id, c.contract_id FROM contract c JOIN team t ON t.team_id = c.team_id"
        " WHERE t.discipline_id = 1 AND t.club_id <> 1 AND c.end_date IS NULL ORDER BY c.contract_id LIMIT 1",
    )[0]
    position = _query(app, "SELECT MIN(position_id) AS p FROM sport_position WHERE discipline_id = 1")[0]["p"]
    login(client, "manager1")
    client.post(
        "/manager/teams/1/transfer",
        data={
            "player_id": target["player_id"],
            "start_date": "2026-12-01",
            "contract_type": "PERMANENT",
            "jersey_number": 88,
            "position_id": position,
            "fee": "125000",
            "currency": "EUR",
        },
    )
    old = _query(app, "SELECT end_date FROM contract WHERE contract_id = %s", (target["contract_id"],))[0]
    assert str(old["end_date"]) == "2026-11-30"
    transfer = _query(app, "SELECT * FROM transfer WHERE from_contract_id = %s", (target["contract_id"],))
    assert transfer and float(transfer[0]["fee"]) == 125000
