"""Bracket generation, certification/advancement and finalization procedures."""

from __future__ import annotations

from itertools import combinations

import pytest

from .helpers import expect_rule, make_stage, one, q, teams_of, val, venue_id

START = "2027-03-01 12:00:00"


def generate(conn, stage: int, minutes: int = 60, gap: int = 0, venue: str = "NA-East Invitational Node"):
    q(conn, "CALL sp_generate_bracket(%s, %s, %s, %s, %s)", (stage, START, minutes, venue_id(conn, venue), gap))


def matches(conn, stage: int) -> list[dict]:
    return q(conn, "SELECT * FROM tournament_match WHERE stage_id = %s ORDER BY scheduled_start", (stage,))


def sides(conn, match_id: int) -> tuple:
    rows = q(conn, "SELECT team_id FROM match_participant WHERE match_id = %s ORDER BY slot", (match_id,))
    return tuple(r["team_id"] for r in rows)


def play_and_certify(conn, match_id: int, winner_slot: int, segments: int = 3) -> None:
    """Assign a qualified referee, record a decisive score and certify."""
    ctx = one(conn, "SELECT discipline_id FROM v_match_context WHERE match_id = %s", (match_id,))
    ref = val(
        conn,
        "SELECT q.person_id FROM official_qualification q WHERE q.discipline_id = %s AND q.duty = 'REFEREE'"
        " AND NOT EXISTS (SELECT 1 FROM official_assignment a JOIN tournament_match m ON m.match_id = a.match_id"
        "  JOIN tournament_match me ON me.match_id = %s"
        "  WHERE a.person_id = q.person_id AND m.scheduled_start < me.scheduled_end"
        "    AND m.scheduled_end > me.scheduled_start) ORDER BY q.person_id LIMIT 1",
        (ctx["discipline_id"], match_id),
    )
    q(conn, "INSERT INTO official_assignment (match_id, person_id, duty) VALUES (%s, %s, 'REFEREE')", (match_id, ref))
    wins_needed = segments // 2 + 1
    for n in range(1, wins_needed + 1):
        q(
            conn,
            "INSERT INTO match_segment (match_id, segment_number, label) VALUES (%s, %s, %s)",
            (match_id, n, f"Game {n}"),
        )
        q(
            conn,
            "INSERT INTO segment_score VALUES (%s, %s, 1, %s), (%s, %s, 2, %s)",
            (match_id, n, 3 if winner_slot == 1 else 1, match_id, n, 1 if winner_slot == 1 else 3),
        )
    q(conn, "CALL sp_certify_match(%s, %s, NULL)", (match_id, ref))


# ---------------------------------------------------------------------------
# Round robin
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n", [4, 5, 6])
def test_round_robin_every_pair_meets_once(conn, n):
    teams = teams_of(conn, "Rocket League", n)
    stage = make_stage(conn, "Rocket League", teams)
    generate(conn, stage)
    ms = matches(conn, stage)
    assert len(ms) == n * (n - 1) // 2
    pairs = {frozenset(sides(conn, m["match_id"])) for m in ms}
    assert pairs == {frozenset(p) for p in combinations(teams, 2)}
    rounds = {m["round_number"] for m in ms}
    assert len(rounds) == (n if n % 2 else n - 1)


def test_generated_matches_never_overlap_at_the_venue(conn):
    stage = make_stage(conn, "Rocket League", teams_of(conn, "Rocket League", 6))
    generate(conn, stage, minutes=90)
    ms = matches(conn, stage)
    for a, b in zip(ms, ms[1:], strict=False):
        assert a["scheduled_end"] <= b["scheduled_start"]


def test_arena_schedule_respects_opening_hours(conn):
    stage = make_stage(conn, "Basketball", teams_of(conn, "Basketball", 6), start="2027-03-01", end="2027-03-31")
    generate(conn, stage, minutes=150, venue="Northgate Arena")
    for m in matches(conn, stage):
        assert m["scheduled_start"].date() == m["scheduled_end"].date()
        assert m["scheduled_start"].hour >= 9


def test_round_gap_spreads_rounds_over_days(conn):
    stage = make_stage(conn, "Rocket League", teams_of(conn, "Rocket League", 4))
    generate(conn, stage, gap=7)
    days = {m["round_number"]: m["scheduled_start"].date() for m in matches(conn, stage)}
    assert (days[2] - days[1]).days == 7 and (days[3] - days[2]).days == 7


# ---------------------------------------------------------------------------
# Single elimination
# ---------------------------------------------------------------------------


def test_single_elimination_8_teams_standard_seeding(conn):
    teams = teams_of(conn, "Rocket League", 8)
    stage = make_stage(conn, "Rocket League", teams, fmt="SINGLE_ELIM", best_of=3)
    generate(conn, stage)
    ms = matches(conn, stage)
    assert len(ms) == 7
    first_round = [m for m in ms if m["round_number"] == 1]
    seed = {t: i for i, t in enumerate(teams, start=1)}
    pairings = sorted(tuple(sorted(seed[t] for t in sides(conn, m["match_id"]))) for m in first_round)
    assert pairings == [(1, 8), (2, 7), (3, 6), (4, 5)]
    final = [m for m in ms if m["winner_to_match_id"] is None]
    assert len(final) == 1 and final[0]["round_number"] == 3


def test_single_elimination_with_byes(conn):
    teams = teams_of(conn, "Valorant", 6)
    stage = make_stage(conn, "Valorant", teams, fmt="SINGLE_ELIM", best_of=3)
    generate(conn, stage)
    ms = matches(conn, stage)
    assert len(ms) == 5  # n - 1 matches
    round2 = [m for m in ms if m["round_number"] == 2]
    placed = {t for m in round2 for t in sides(conn, m["match_id"]) if t}
    assert placed == {teams[0], teams[1]}  # seeds 1 and 2 skip round 1


# ---------------------------------------------------------------------------
# Double elimination
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n", [4, 8])
def test_double_elimination_structure(conn, n):
    teams = teams_of(conn, "Valorant", n)
    stage = make_stage(conn, "Valorant", teams, fmt="DOUBLE_ELIM", best_of=3)
    generate(conn, stage)
    ms = matches(conn, stage)
    assert len(ms) == 2 * n - 2
    by = {b: [m for m in ms if m["bracket"] == b] for b in ("UPPER", "LOWER", "GRAND_FINAL")}
    assert len(by["UPPER"]) == n - 1 and len(by["LOWER"]) == n - 2 and len(by["GRAND_FINAL"]) == 1
    # every upper-bracket loser drops into the lower bracket
    assert all(m["loser_to_match_id"] for m in by["UPPER"])
    assert not any(m["loser_to_match_id"] for m in by["LOWER"])
    gf = by["GRAND_FINAL"][0]["match_id"]
    feeders = sorted((m["bracket"], m["winner_to_slot"]) for m in ms if m["winner_to_match_id"] == gf)
    assert feeders == [("LOWER", 2), ("UPPER", 1)]


def test_double_elimination_requires_power_of_two(conn):
    stage = make_stage(conn, "Valorant", teams_of(conn, "Valorant", 6), fmt="DOUBLE_ELIM")
    with pytest.raises(Exception) as info:
        generate(conn, stage)
    assert "NX080" in str(info.value)


def test_bracket_cannot_be_generated_twice(conn):
    stage = make_stage(conn, "Rocket League", teams_of(conn, "Rocket League", 4), fmt="SINGLE_ELIM")
    generate(conn, stage)
    expect_rule(
        conn,
        "NX080",
        "CALL sp_generate_bracket(%s, %s, 60, %s, 0)",
        (stage, START, venue_id(conn, "NA-East Invitational Node")),
    )


# ---------------------------------------------------------------------------
# Certification and advancement
# ---------------------------------------------------------------------------


def test_certification_advances_winner_and_loser(conn):
    teams = teams_of(conn, "Valorant", 4)
    stage = make_stage(conn, "Valorant", teams, fmt="DOUBLE_ELIM", best_of=3)
    generate(conn, stage)
    first = matches(conn, stage)[0]
    t1, t2 = sides(conn, first["match_id"])
    play_and_certify(conn, first["match_id"], winner_slot=2)
    m = one(conn, "SELECT * FROM tournament_match WHERE match_id = %s", (first["match_id"],))
    assert m["status"] == "CERTIFIED" and m["winner_slot"] == 2 and m["outcome"] == "REGULAR"
    assert (
        val(
            conn,
            "SELECT team_id FROM match_participant WHERE match_id = %s AND slot = %s",
            (m["winner_to_match_id"], m["winner_to_slot"]),
        )
        == t2
    )
    assert (
        val(
            conn,
            "SELECT team_id FROM match_participant WHERE match_id = %s AND slot = %s",
            (m["loser_to_match_id"], m["loser_to_slot"]),
        )
        == t1
    )


def test_only_assigned_referee_can_certify(conn):
    stage = make_stage(conn, "Valorant", teams_of(conn, "Valorant", 2), fmt="SINGLE_ELIM", best_of=3)
    generate(conn, stage)
    m = matches(conn, stage)[0]["match_id"]
    q(conn, "INSERT INTO match_segment VALUES (%s, 1, 'Bind', NULL, NULL)", (m,))
    q(conn, "INSERT INTO segment_score VALUES (%s, 1, 1, 13), (%s, 1, 2, 7)", (m, m))
    expect_rule(conn, "NX021", "CALL sp_certify_match(%s, 7, NULL)", (m,))  # Priya not assigned here


def test_level_score_cannot_be_certified_in_elimination(conn):
    stage = make_stage(conn, "Valorant", teams_of(conn, "Valorant", 2), fmt="SINGLE_ELIM", best_of=3)
    generate(conn, stage)
    m = matches(conn, stage)[0]["match_id"]
    q(conn, "INSERT INTO official_assignment (match_id, person_id, duty) VALUES (%s, 7, 'REFEREE')", (m,))
    q(conn, "INSERT INTO match_segment VALUES (%s, 1, 'Bind', NULL, NULL), (%s, 2, 'Haven', NULL, NULL)", (m, m))
    q(
        conn,
        "INSERT INTO segment_score VALUES (%s, 1, 1, 13), (%s, 1, 2, 7), (%s, 2, 1, 5), (%s, 2, 2, 13)",
        (m, m, m, m),
    )
    expect_rule(conn, "NX021", "CALL sp_certify_match(%s, 7, NULL)", (m,))
    q(conn, "CALL sp_certify_match(%s, 7, 1)", (m,))  # forfeit is always decisive
    assert one(conn, "SELECT outcome, winner_slot FROM tournament_match WHERE match_id = %s", (m,)) == {
        "outcome": "FORFEIT",
        "winner_slot": 1,
    }


def test_full_single_elimination_and_finalize(conn):
    teams = teams_of(conn, "Rocket League", 4)
    stage = make_stage(conn, "Rocket League", teams, fmt="SINGLE_ELIM", best_of=3)
    tournament = val(conn, "SELECT tournament_id FROM stage WHERE stage_id = %s", (stage,))
    generate(conn, stage)
    for m in matches(conn, stage):  # chronological: semis then final; slot 1 always wins
        play_and_certify(conn, m["match_id"], winner_slot=1)
    q(conn, "INSERT INTO prize_distribution VALUES (%s, 1, 70), (%s, 2, 30)", (tournament, tournament))
    q(conn, "UPDATE tournament SET prize_pool_total = 1000 WHERE tournament_id = %s", (tournament,))
    q(conn, "CALL sp_finalize_tournament(%s)", (tournament,))
    standing = q(
        conn,
        "SELECT placement, team_id, amount FROM v_prize_awards WHERE tournament_id = %s ORDER BY placement",
        (tournament,),
    )
    assert [s["placement"] for s in standing] == [1, 2, 3, 4]
    assert standing[0]["team_id"] == teams[0]  # seed 1 always won as slot 1
    assert float(standing[0]["amount"]) == 700 and float(standing[1]["amount"]) == 300
    assert val(conn, "SELECT status FROM tournament WHERE tournament_id = %s", (tournament,)) == "FINISHED"


def test_round_robin_standings_and_draws(conn):
    teams = teams_of(conn, "Football", 3)
    stage = make_stage(conn, "Football", teams, fmt="ROUND_ROBIN")
    generate(conn, stage, minutes=120, venue="Riverside Stadium")
    for m in matches(conn, stage):
        q(
            conn,
            "INSERT INTO official_assignment (match_id, person_id, duty) VALUES (%s, 3, 'REFEREE')",
            (m["match_id"],),
        )
        q(conn, "INSERT INTO match_segment VALUES (%s, 1, '1st half', NULL, NULL)", (m["match_id"],))
        q(conn, "INSERT INTO segment_score VALUES (%s, 1, 1, 1), (%s, 1, 2, 1)", (m["match_id"], m["match_id"]))
        q(conn, "CALL sp_certify_match(%s, 3, NULL)", (m["match_id"],))
    rows = q(conn, "CALL sp_stage_standings(%s)", (stage,))
    assert all(r["draws"] == 2 and r["points"] == 2 for r in rows)


def test_seed_from_standings_builds_next_stage(conn):
    # use the seeded football cup: group stage 4 -> knockout 5 already seeded; reseed into a new stage
    t = val(conn, "SELECT tournament_id FROM stage WHERE stage_id = 4")
    q(conn, "INSERT INTO stage (tournament_id, stage_order, name, format) VALUES (%s, 3, 'Extra', 'SINGLE_ELIM')", (t,))
    sid = val(conn, "SELECT LAST_INSERT_ID()")
    q(conn, "CALL sp_seed_from_standings(4, %s, 2)", (sid,))
    top2 = [r["team_id"] for r in q(conn, "CALL sp_stage_standings(4)")][:2]
    assert [
        r["team_id"] for r in q(conn, "SELECT team_id FROM stage_seed WHERE stage_id = %s ORDER BY seed", (sid,))
    ] == top2
