"""Thin raw-SQL layer over PyMySQL.

Every query in the application goes through these helpers and uses %s
placeholders, so values are always sent as parameters (no string building).
One connection per request is stored on flask.g; the current user id is
published to the database as @app_user_id so audit triggers can record it.
"""

from __future__ import annotations

import re
from typing import Any

import pymysql
from flask import current_app, g, session
from pymysql.cursors import DictCursor

# MariaDB/MySQL error codes we translate into user-facing messages.
ER_SIGNAL = 1644  # SIGNAL SQLSTATE '45000' raised by our triggers / procedures
ER_DUP_ENTRY = 1062
ER_FK_CHILD = 1452
ER_FK_PARENT = 1451
ER_CHECK = (3819, 4025)  # MySQL 8, MariaDB
ER_BAD_NULL = 1048


class RuleViolation(Exception):
    """A database rule (trigger, constraint) rejected the operation."""

    def __init__(self, message: str, code: str | None = None, errno: int | None = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.errno = errno


def connect(database: str | None = None, **overrides) -> pymysql.connections.Connection:
    cfg = current_app.config
    params = {
        "host": cfg["DB_HOST"],
        "port": cfg["DB_PORT"],
        "user": cfg["DB_USER"],
        "password": cfg["DB_PASSWORD"],
        "database": database if database is not None else cfg["DB_NAME"],
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "autocommit": False,
    }
    params.update(overrides)
    return pymysql.connect(**params)


def get_db() -> pymysql.connections.Connection:
    if "db" not in g:
        g.db = connect()
        with g.db.cursor() as cur:
            cur.execute("SET @app_user_id = %s", (session.get("user_id"),))
    return g.db


def close_db(_exc=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        try:
            db.rollback()  # anything not explicitly committed is discarded
        finally:
            db.close()


def translate_error(exc: pymysql.MySQLError) -> RuleViolation:
    errno = exc.args[0] if exc.args else None
    raw = str(exc.args[1]) if len(exc.args) > 1 else str(exc)
    if errno == ER_SIGNAL:
        match = re.match(r"(NX\d{3})\s+(.*)", raw)
        if match:
            return RuleViolation(match.group(2), match.group(1), errno)
        return RuleViolation(raw, None, errno)
    if errno == ER_DUP_ENTRY:
        return RuleViolation("This record already exists (duplicate value).", "UNIQUE", errno)
    if errno in (ER_FK_CHILD, ER_FK_PARENT):
        return RuleViolation("This change would break a reference to another record.", "FK", errno)
    if errno in ER_CHECK:
        name = re.search(r"`([^`]+)`", raw)
        label = f" ({name.group(1)})" if name else ""
        return RuleViolation(f"A value is outside its allowed domain{label}.", "CHECK", errno)
    if errno == ER_BAD_NULL:
        return RuleViolation("A required value is missing.", "NOT NULL", errno)
    return RuleViolation(raw, None, errno)


def _run(sql: str, params: Any = None):
    cur = get_db().cursor()
    try:
        cur.execute(sql, params)
    except (pymysql.err.OperationalError, pymysql.err.IntegrityError, pymysql.err.DataError) as exc:
        cur.close()
        raise translate_error(exc) from exc
    return cur


def query(sql: str, params: Any = None) -> list[dict]:
    with _run(sql, params) as cur:
        return list(cur.fetchall())


def query_one(sql: str, params: Any = None) -> dict | None:
    with _run(sql, params) as cur:
        return cur.fetchone()


def scalar(sql: str, params: Any = None):
    row = query_one(sql, params)
    return None if row is None else next(iter(row.values()))


def execute(sql: str, params: Any = None) -> int:
    """Run a write statement; returns lastrowid (or rowcount when no id)."""
    with _run(sql, params) as cur:
        return cur.lastrowid or cur.rowcount


def call(procedure: str, params: tuple = ()) -> list[dict]:
    """CALL a stored procedure; returns the first result set (if any)."""
    if not re.fullmatch(r"[a-z_]+", procedure):
        raise ValueError("invalid procedure name")
    placeholders = ", ".join(["%s"] * len(params))
    with _run(f"CALL {procedure}({placeholders})", params) as cur:
        rows = list(cur.fetchall()) if cur.description else []
        while cur.nextset():
            pass
        return rows


def commit() -> None:
    get_db().commit()


def rollback() -> None:
    get_db().rollback()
