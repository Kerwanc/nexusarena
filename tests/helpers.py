"""SQL helpers for building small scenarios inside a test transaction."""

from __future__ import annotations

import pymysql
import pytest


def q(conn, sql: str, params=None) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = list(cur.fetchall()) if cur.description else []
        while cur.nextset():
            pass
        return rows


def one(conn, sql: str, params=None) -> dict | None:
    rows = q(conn, sql, params)
    return rows[0] if rows else None


def val(conn, sql: str, params=None):
    row = one(conn, sql, params)
    return None if row is None else next(iter(row.values()))


def ins(conn, sql: str, params=None) -> int:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.lastrowid


def expect_rule(conn, code: str, sql: str, params=None) -> str:
    """Assert that the statement is rejected by a trigger with message NXnnn."""
    with pytest.raises(pymysql.err.OperationalError) as info:
        q(conn, sql, params)
    errno, message = info.value.args[0], info.value.args[1]
    assert errno == 1644, f"expected SIGNAL (1644), got {errno}: {message}"
    assert message.startswith(code), f"expected {code}, got: {message}"
    return message


def discipline_id(conn, name: str) -> int:
    return val(conn, "SELECT discipline_id FROM discipline WHERE name = %s", (name,))


def venue_id(conn, name: str) -> int:
    return val(conn, "SELECT venue_id FROM venue WHERE name = %s", (name,))


def teams_of(conn, discipline: str, n: int) -> list[int]:
    rows = q(
        conn,
        "SELECT t.team_id FROM team t JOIN discipline d ON d.discipline_id = t.discipline_id"
        " WHERE d.name = %s ORDER BY t.team_id LIMIT %s",
        (discipline, n),
    )
    return [r["team_id"] for r in rows]


def make_stage(
    conn,
    discipline: str,
    team_ids: list[int],
    fmt: str = "ROUND_ROBIN",
    best_of: int = 1,
    start: str = "2027-03-01",
    end: str = "2027-03-31",
) -> int:
    """Tournament + stage with the given teams entered and seeded 1..n."""
    t_id = ins(
        conn,
        "INSERT INTO tournament (name, season, discipline_id, start_date, end_date, organizer_id)"
        " VALUES (CONCAT('Test cup ', UUID_SHORT()), '2027', %s, %s, %s, 1)",
        (discipline_id(conn, discipline), start, end),
    )
    s_id = ins(
        conn,
        "INSERT INTO stage (tournament_id, stage_order, name, format, best_of) VALUES (%s, 1, 'Main', %s, %s)",
        (t_id, fmt, best_of),
    )
    for seed, team in enumerate(team_ids, start=1):
        q(conn, "INSERT INTO tournament_entry (tournament_id, team_id) VALUES (%s, %s)", (t_id, team))
        q(conn, "INSERT INTO stage_seed (stage_id, team_id, seed) VALUES (%s, %s, %s)", (s_id, team, seed))
    return s_id


def make_match(conn, stage_id: int, venue: int, start: str, end: str, t1: int | None, t2: int | None, pos: int = 1):
    m_id = ins(
        conn,
        "INSERT INTO tournament_match (stage_id, round_number, bracket_position, venue_id, scheduled_start,"
        " scheduled_end) VALUES (%s, 1, %s, %s, %s, %s)",
        (stage_id, pos, venue, start, end),
    )
    q(
        conn,
        "INSERT INTO match_participant (match_id, slot, team_id) VALUES (%s, 1, %s), (%s, 2, %s)",
        (m_id, t1, m_id, t2),
    )
    return m_id


def certified_match(conn) -> int:
    return val(conn, "SELECT MIN(match_id) FROM tournament_match WHERE status = 'CERTIFIED'")


def completed_match(conn, discipline: str = "Valorant") -> int:
    return val(
        conn,
        "SELECT MIN(match_id) FROM v_match_summary WHERE status = 'COMPLETED' AND discipline_name = %s",
        (discipline,),
    )
