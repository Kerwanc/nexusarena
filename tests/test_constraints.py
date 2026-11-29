"""Database-level integrity rules (triggers, CHECK, FK). Every test runs in a
transaction that is rolled back by the `conn` fixture."""

from __future__ import annotations

import json

import pymysql
import pytest

from .helpers import (
    certified_match,
    completed_match,
    discipline_id,
    expect_rule,
    ins,
    make_match,
    make_stage,
    one,
    q,
    teams_of,
    val,
    venue_id,
)

# ---------------------------------------------------------------------------
# Double booking
# ---------------------------------------------------------------------------


def test_venue_double_booking_rejected(conn):
    existing = one(conn, "SELECT * FROM tournament_match WHERE stage_id = 1 ORDER BY match_id LIMIT 1")
    msg = expect_rule(
        conn,
        "NX001",
        "INSERT INTO tournament_match (stage_id, round_number, bracket_position, venue_id, scheduled_start,"
        " scheduled_end) VALUES (1, 99, 1, %s, %s + INTERVAL 30 MINUTE, %s + INTERVAL 30 MINUTE)",
        (existing["venue_id"], existing["scheduled_start"], existing["scheduled_end"]),
    )
    assert f"#{existing['match_id']}" in msg


def test_back_to_back_booking_is_allowed(conn):
    """Intervals are half-open: a match may start exactly when the previous one ends."""
    stage = make_stage(conn, "Rocket League", teams_of(conn, "Rocket League", 2))
    server = venue_id(conn, "NA-East Invitational Node")
    make_match(conn, stage, server, "2027-03-02 10:00", "2027-03-02 11:00", None, None, pos=1)
    make_match(conn, stage, server, "2027-03-02 11:00", "2027-03-02 12:00", None, None, pos=2)


def test_rescheduling_into_an_occupied_slot_rejected(conn):
    a, b = q(
        conn, "SELECT * FROM tournament_match WHERE stage_id = 1 AND status = 'SCHEDULED' ORDER BY match_id LIMIT 2"
    )
    expect_rule(
        conn,
        "NX001",
        "UPDATE tournament_match SET venue_id = %s, scheduled_start = %s, scheduled_end = %s WHERE match_id = %s",
        (b["venue_id"], b["scheduled_start"], b["scheduled_end"], a["match_id"]),
    )


def test_team_double_booking_rejected(conn):
    rl = teams_of(conn, "Rocket League", 3)
    stage = make_stage(conn, "Rocket League", rl)
    make_match(
        conn,
        stage,
        venue_id(conn, "NA-East Invitational Node"),
        "2027-03-05 18:00",
        "2027-03-05 19:00",
        rl[0],
        rl[1],
        pos=1,
    )
    m2 = ins(
        conn,
        "INSERT INTO tournament_match (stage_id, round_number, bracket_position, venue_id, scheduled_start,"
        " scheduled_end) VALUES (%s, 1, 2, %s, '2027-03-05 18:30', '2027-03-05 19:30')",
        (stage, venue_id(conn, "EU-West RL Server 01")),
    )
    expect_rule(conn, "NX012", "INSERT INTO match_participant VALUES (%s, 1, %s)", (m2, rl[0]))


def test_player_double_booking_rejected(conn):
    """A multi-sport athlete (basketball + football contracts) cannot play two overlapping matches."""
    bb_match = one(
        conn,
        "SELECT * FROM v_match_summary WHERE discipline_name = 'Basketball' AND status = 'SCHEDULED'"
        " AND team1_id IS NOT NULL ORDER BY scheduled_start LIMIT 1",
    )
    athlete = val(
        conn,
        "SELECT c.player_id FROM contract c WHERE c.team_id = %s AND c.start_date <= DATE(%s)"
        " AND (c.end_date IS NULL OR c.end_date >= DATE(%s)) ORDER BY c.player_id LIMIT 1",
        (bb_match["team1_id"], bb_match["scheduled_start"], bb_match["scheduled_start"]),
    )
    q(conn, "INSERT INTO match_lineup (match_id, person_id, slot) VALUES (%s, %s, 1)", (bb_match["match_id"], athlete))

    # same athlete also signs for a football team (different discipline -> allowed)
    fb = teams_of(conn, "Football", 2)
    contract = ins(
        conn, "INSERT INTO contract (player_id, team_id, start_date) VALUES (%s, %s, '2026-01-01')", (athlete, fb[0])
    )
    q(
        conn,
        "INSERT INTO contract_athlete VALUES (%s, 77, (SELECT MIN(position_id) FROM sport_position"
        " WHERE discipline_id = %s))",
        (contract, discipline_id(conn, "Football")),
    )

    day = bb_match["scheduled_start"].date().isoformat()
    stage = make_stage(conn, "Football", fb, start=day, end=day)
    start = bb_match["scheduled_start"]
    fb_match = make_match(
        conn, stage, venue_id(conn, "Civic Sports Hall"), start, start.replace(hour=start.hour + 1), fb[0], fb[1]
    )
    expect_rule(
        conn, "NX010", "INSERT INTO match_lineup (match_id, person_id, slot) VALUES (%s, %s, 1)", (fb_match, athlete)
    )


def test_official_double_booking_rejected(conn):
    """Marta Kowalska referees basketball and volleyball: she cannot be at two overlapping matches."""
    busy = one(
        conn,
        "SELECT m.* FROM official_assignment a JOIN tournament_match m ON m.match_id = a.match_id"
        " WHERE a.person_id = 1 AND m.status = 'SCHEDULED' ORDER BY m.scheduled_start LIMIT 1",
    )
    vb = teams_of(conn, "Volleyball", 2)
    day = busy["scheduled_start"].date().isoformat()
    stage = make_stage(conn, "Volleyball", vb, start=day, end=day)
    start = busy["scheduled_start"]
    vb_match = make_match(
        conn, stage, venue_id(conn, "Civic Sports Hall"), start, start.replace(hour=start.hour + 1), vb[0], vb[1]
    )
    expect_rule(
        conn,
        "NX011",
        "INSERT INTO official_assignment (match_id, person_id, duty) VALUES (%s, 1, 'REFEREE')",
        (vb_match,),
    )


def test_unqualified_official_rejected(conn):
    bb_match = val(
        conn, "SELECT MIN(match_id) FROM v_match_summary WHERE discipline_name = 'Basketball' AND status = 'SCHEDULED'"
    )
    # Sophie Laurent (person 3) is only a football referee
    expect_rule(
        conn,
        "NX013",
        "INSERT INTO official_assignment (match_id, person_id, duty) VALUES (%s, 3, 'REFEREE')",
        (bb_match,),
    )


# ---------------------------------------------------------------------------
# Venue rules (hybrid venues)
# ---------------------------------------------------------------------------


def test_physical_sport_cannot_use_a_server(conn):
    stage = make_stage(conn, "Basketball", teams_of(conn, "Basketball", 2))
    expect_rule(
        conn,
        "NX002",
        "INSERT INTO tournament_match (stage_id, round_number, bracket_position, venue_id, scheduled_start,"
        " scheduled_end) VALUES (%s, 1, 1, %s, '2027-03-03 18:00', '2027-03-03 20:00')",
        (stage, venue_id(conn, "EU-West RL Server 01")),
    )


def test_arena_surface_must_match_sport(conn):
    stage = make_stage(conn, "Football", teams_of(conn, "Football", 2))
    expect_rule(
        conn,
        "NX003",
        "INSERT INTO tournament_match (stage_id, round_number, bracket_position, venue_id, scheduled_start,"
        " scheduled_end) VALUES (%s, 1, 1, %s, '2027-03-03 18:00', '2027-03-03 20:00')",
        (stage, venue_id(conn, "Northgate Arena")),  # hardwood
    )


def test_arena_opening_hours_enforced(conn):
    stage = make_stage(conn, "Basketball", teams_of(conn, "Basketball", 2))
    expect_rule(
        conn,
        "NX004",
        "INSERT INTO tournament_match (stage_id, round_number, bracket_position, venue_id, scheduled_start,"
        " scheduled_end) VALUES (%s, 1, 1, %s, '2027-03-03 06:00', '2027-03-03 08:00')",
        (stage, venue_id(conn, "Northgate Arena")),
    )


def test_esport_may_use_a_lan_arena(conn):
    stage = make_stage(conn, "Valorant", teams_of(conn, "Valorant", 2))
    make_match(conn, stage, venue_id(conn, "Nexus LAN Dome"), "2027-03-06 14:00", "2027-03-06 17:00", None, None)


def test_match_outside_tournament_dates_rejected(conn):
    stage = make_stage(conn, "Valorant", teams_of(conn, "Valorant", 2))
    expect_rule(
        conn,
        "NX005",
        "INSERT INTO tournament_match (stage_id, round_number, bracket_position, venue_id, scheduled_start,"
        " scheduled_end) VALUES (%s, 1, 1, %s, '2027-05-01 10:00', '2027-05-01 12:00')",
        (stage, venue_id(conn, "NA-East Invitational Node")),
    )


# ---------------------------------------------------------------------------
# Certified results are immutable
# ---------------------------------------------------------------------------


def test_certified_match_row_is_immutable(conn):
    m = certified_match(conn)
    expect_rule(conn, "NX020", "UPDATE tournament_match SET winner_slot = 3 - winner_slot WHERE match_id = %s", (m,))
    expect_rule(conn, "NX020", "DELETE FROM tournament_match WHERE match_id = %s", (m,))


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE segment_score SET points = points + 1 WHERE match_id = %s",
        "DELETE FROM segment_score WHERE match_id = %s",
        "UPDATE match_segment SET label = 'changed' WHERE match_id = %s",
        "UPDATE player_match_stat SET value = value + 1 WHERE match_id = %s",
        "DELETE FROM player_match_stat WHERE match_id = %s",
        "DELETE FROM match_lineup WHERE match_id = %s",
        "DELETE FROM official_assignment WHERE match_id = %s",
        "UPDATE match_participant SET team_id = NULL WHERE match_id = %s",
    ],
)
def test_certified_children_are_immutable(conn, sql):
    expect_rule(conn, "NX020", sql, (certified_match(conn),))


def test_cannot_add_data_to_a_certified_match(conn):
    m = certified_match(conn)
    expect_rule(conn, "NX020", "INSERT INTO match_segment (match_id, segment_number, label) VALUES (%s, 19, 'x')", (m,))
    referee = val(conn, "SELECT person_id FROM official_assignment WHERE match_id = %s AND duty = 'REFEREE'", (m,))
    expect_rule(
        conn,
        "NX020",
        "INSERT INTO match_event (match_id, event_type, recorded_by) VALUES (%s, 'NOTE', %s)",
        (m, referee),
    )


def test_certified_score_unchanged_after_rejected_update(conn):
    m = certified_match(conn)
    before = q(conn, "SELECT slot, score FROM v_match_score WHERE match_id = %s ORDER BY slot", (m,))
    with pytest.raises(pymysql.err.OperationalError):
        q(conn, "UPDATE segment_score SET points = 0 WHERE match_id = %s", (m,))
    assert q(conn, "SELECT slot, score FROM v_match_score WHERE match_id = %s ORDER BY slot", (m,)) == before


def test_audit_log_is_append_only(conn):
    expect_rule(conn, "NX020", "DELETE FROM audit_log WHERE audit_id = (SELECT 1)")
    expect_rule(conn, "NX020", "UPDATE audit_log SET action = 'DELETE' WHERE audit_id = 1")


def test_changes_before_certification_are_audited(conn):
    m = completed_match(conn)
    q(conn, "SET @app_user_id = 5")
    before = val(conn, "SELECT COUNT(*) FROM audit_log WHERE match_id = %s", (m,))
    old = val(conn, "SELECT points FROM segment_score WHERE match_id = %s AND segment_number = 1 AND slot = 2", (m,))
    q(
        conn,
        "UPDATE segment_score SET points = points + 1 WHERE match_id = %s AND segment_number = 1 AND slot = 2",
        (m,),
    )
    row = one(conn, "SELECT * FROM audit_log WHERE match_id = %s ORDER BY audit_id DESC LIMIT 1", (m,))
    assert val(conn, "SELECT COUNT(*) FROM audit_log WHERE match_id = %s", (m,)) == before + 1
    assert row["table_name"] == "segment_score" and row["action"] == "UPDATE"
    assert row["changed_by"] == 5
    assert json.loads(row["old_data"]) == {"points": old}
    assert json.loads(row["new_data"]) == {"points": old + 1}


# ---------------------------------------------------------------------------
# Metrics: discipline and typing
# ---------------------------------------------------------------------------


def _lineup_player(conn, match_id: int) -> int:
    return val(conn, "SELECT MIN(person_id) FROM match_lineup WHERE match_id = %s", (match_id,))


def test_metric_of_another_discipline_rejected(conn):
    m = completed_match(conn, "Basketball")
    kills = val(
        conn,
        "SELECT metric_id FROM metric_definition WHERE code = 'KILLS' AND discipline_id = %s",
        (discipline_id(conn, "Valorant"),),
    )
    msg = expect_rule(
        conn, "NX030", "INSERT INTO player_match_stat VALUES (%s, %s, %s, 12)", (m, _lineup_player(conn, m), kills)
    )
    assert "KILLS" in msg


def test_integer_metric_rejects_fractions(conn):
    m = completed_match(conn, "Basketball")
    reb = val(
        conn,
        "SELECT metric_id FROM metric_definition WHERE code = 'REB' AND discipline_id = %s",
        (discipline_id(conn, "Basketball"),),
    )
    expect_rule(
        conn,
        "NX031",
        "UPDATE player_match_stat SET value = 4.5 WHERE match_id = %s AND person_id = %s AND metric_id = %s",
        (m, _lineup_player(conn, m), reb),
    )


def test_metric_range_enforced(conn):
    m = completed_match(conn, "Basketball")
    fouls = val(
        conn,
        "SELECT metric_id FROM metric_definition WHERE code = 'FOULS' AND discipline_id = %s",
        (discipline_id(conn, "Basketball"),),
    )
    expect_rule(
        conn,
        "NX031",
        "UPDATE player_match_stat SET value = 7 WHERE match_id = %s AND person_id = %s AND metric_id = %s",
        (m, _lineup_player(conn, m), fouls),
    )


def test_stat_requires_player_in_lineup(conn):
    m = completed_match(conn, "Basketball")
    pts = val(
        conn,
        "SELECT metric_id FROM metric_definition WHERE code = 'PTS' AND discipline_id = %s",
        (discipline_id(conn, "Basketball"),),
    )
    outsider = val(conn, "SELECT MIN(person_id) FROM esport_player")
    with pytest.raises(pymysql.err.IntegrityError) as info:
        q(conn, "INSERT INTO player_match_stat VALUES (%s, %s, %s, 3)", (m, outsider, pts))
    assert info.value.args[0] == 1452


def test_valid_decimal_metric_accepted(conn):
    m = completed_match(conn, "Basketball")
    minutes = val(
        conn,
        "SELECT metric_id FROM metric_definition WHERE code = 'MIN' AND discipline_id = %s",
        (discipline_id(conn, "Basketball"),),
    )
    q(
        conn,
        "UPDATE player_match_stat SET value = 31.5 WHERE match_id = %s AND person_id = %s AND metric_id = %s",
        (m, _lineup_player(conn, m), minutes),
    )


# ---------------------------------------------------------------------------
# Temporal rosters
# ---------------------------------------------------------------------------


def test_overlapping_contract_in_same_discipline_rejected(conn):
    player, team = one(
        conn, "SELECT player_id, team_id FROM contract WHERE end_date IS NULL ORDER BY contract_id LIMIT 1"
    ).values()
    other = val(
        conn,
        "SELECT t2.team_id FROM team t1 JOIN team t2 ON t2.discipline_id = t1.discipline_id"
        " AND t2.team_id <> t1.team_id WHERE t1.team_id = %s LIMIT 1",
        (team,),
    )
    expect_rule(
        conn,
        "NX041",
        "INSERT INTO contract (player_id, team_id, start_date) VALUES (%s, %s, '2026-06-01')",
        (player, other),
    )


def test_contract_kind_must_match_discipline(conn):
    gamer = val(conn, "SELECT MIN(person_id) FROM esport_player")
    expect_rule(
        conn,
        "NX040",
        "INSERT INTO contract (player_id, team_id, start_date) VALUES (%s, %s, '2026-06-01')",
        (gamer, teams_of(conn, "Basketball", 1)[0]),
    )


def test_contracts_are_never_deleted(conn):
    expect_rule(conn, "NX042", "DELETE FROM contract WHERE contract_id = 1")


def test_jersey_number_unique_per_team_and_period(conn):
    taken = one(
        conn,
        "SELECT c.team_id, ca.jersey_number, ca.position_id FROM contract c"
        " JOIN contract_athlete ca ON ca.contract_id = c.contract_id WHERE c.end_date IS NULL LIMIT 1",
    )
    q(conn, "INSERT INTO person (first_name, last_name) VALUES ('New', 'Signing')")
    pid = val(conn, "SELECT LAST_INSERT_ID()")
    q(conn, "INSERT INTO player VALUES (%s, 'ATHLETE')", (pid,))
    q(conn, "INSERT INTO athlete (person_id) VALUES (%s)", (pid,))
    c = ins(
        conn,
        "INSERT INTO contract (player_id, team_id, start_date) VALUES (%s, %s, '2026-10-01')",
        (pid, taken["team_id"]),
    )
    expect_rule(
        conn,
        "NX043",
        "INSERT INTO contract_athlete VALUES (%s, %s, %s)",
        (c, taken["jersey_number"], taken["position_id"]),
    )


def test_transfer_requires_consecutive_contracts(conn):
    a, b = q(conn, "SELECT contract_id FROM contract WHERE end_date IS NULL ORDER BY contract_id LIMIT 2")
    expect_rule(
        conn,
        "NX045",
        "INSERT INTO transfer (from_contract_id, to_contract_id, transfer_date) VALUES (%s, %s, '2026-01-01')",
        (a["contract_id"], b["contract_id"]),
    )


# ---------------------------------------------------------------------------
# Generalization / weak entity / misc.
# ---------------------------------------------------------------------------


def test_discipline_subtypes_are_disjoint(conn):
    basketball = discipline_id(conn, "Basketball")
    with pytest.raises(pymysql.err.IntegrityError) as info:  # FK (discipline_id, kind) fails
        q(
            conn,
            "INSERT INTO esport_game (discipline_id, publisher, game_version, platform) VALUES (%s, 'x', '1', 'PC')",
            (basketball,),
        )
    assert info.value.args[0] == 1452
    with pytest.raises(pymysql.err.OperationalError) as info:  # CHECK kind = 'ESPORT'
        q(
            conn,
            "INSERT INTO esport_game (discipline_id, kind, publisher, game_version, platform)"
            " VALUES (%s, 'PHYSICAL', 'x', '1', 'PC')",
            (basketball,),
        )
    assert info.value.args[0] in (3819, 4025)


def test_venue_subtypes_are_disjoint(conn):
    server = venue_id(conn, "EU-West RL Server 01")
    with pytest.raises(pymysql.err.IntegrityError):
        q(
            conn,
            "INSERT INTO physical_arena (venue_id, city, country, address, capacity, surface_type)"
            " VALUES (%s, 'x', 'FR', 'x', 10, 'Grass')",
            (server,),
        )


def test_weak_entity_needs_its_owner(conn):
    with pytest.raises(pymysql.err.IntegrityError):
        q(conn, "INSERT INTO match_segment (match_id, segment_number, label) VALUES (999999, 1, 'ghost')")


def test_segment_beyond_series_length_rejected(conn):
    m = completed_match(conn, "Valorant")  # best of 3
    expect_rule(conn, "NX017", "INSERT INTO match_segment (match_id, segment_number, label) VALUES (%s, 4, 'x')", (m,))


def test_team_discipline_must_match_tournament(conn):
    rl_tournament = val(conn, "SELECT tournament_id FROM tournament WHERE name = 'Winter Rocket Invitational'")
    expect_rule(
        conn,
        "NX050",
        "INSERT INTO tournament_entry (tournament_id, team_id) VALUES (%s, %s)",
        (rl_tournament, teams_of(conn, "Basketball", 1)[0]),
    )


def test_prize_shares_cannot_exceed_100(conn):
    t = val(conn, "SELECT tournament_id FROM tournament WHERE name = 'Rocket Clash Cup'")
    expect_rule(conn, "NX060", "INSERT INTO prize_distribution VALUES (%s, 9, 5)", (t,))


def test_referee_account_must_be_an_official(conn):
    gamer = val(conn, "SELECT MIN(person_id) FROM esport_player")
    expect_rule(
        conn,
        "NX070",
        "INSERT INTO app_user (username, email, password_hash, role, person_id)"
        " VALUES ('x', 'x@x.test', 'x', 'REFEREE', %s)",
        (gamer,),
    )
