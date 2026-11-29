"""Load the SQL scripts (sql/01..05) into a database.

The scripts use the mysql-client `DELIMITER` directive for triggers and
procedures, which PyMySQL does not understand, so they are split into
statements here. The target database name can be changed (used by tests).
"""

from __future__ import annotations

import re
from pathlib import Path

import click
import pymysql
from flask import current_app

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
LOAD_ORDER = [
    "01_schema.sql",
    "02_constraints_triggers.sql",
    "03_views.sql",
    "04_procedures.sql",
    "05_seed.sql",
]
_DB_STMT = re.compile(r"^\s*(DROP DATABASE IF EXISTS|CREATE DATABASE|USE)\s+nexusarena\b", re.I)


def split_statements(text: str) -> list[str]:
    statements: list[str] = []
    delimiter = ";"
    buf: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.upper().startswith("DELIMITER "):
            delimiter = stripped.split()[1]
            continue
        if not buf and (not stripped or stripped.startswith("--")):
            continue
        buf.append(line)
        if stripped.endswith(delimiter):
            stmt = "\n".join(buf).rstrip()
            stmt = stmt[: len(stmt) - len(delimiter)].strip()
            if stmt:
                statements.append(stmt)
            buf = []
    tail = "\n".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def load_sql(conn, files: list[str], database: str) -> int:
    count = 0
    with conn.cursor() as cur:
        for name in files:
            for stmt in split_statements((SQL_DIR / name).read_text(encoding="utf-8")):
                stmt = _DB_STMT.sub(lambda m: f"{m.group(1)} `{database}`", stmt)
                cur.execute(stmt)
                while cur.nextset():
                    pass
                count += 1
    conn.commit()
    return count


def init_database(database: str, with_seed: bool = True) -> int:
    cfg = current_app.config
    conn = pymysql.connect(
        host=cfg["DB_HOST"],
        port=cfg["DB_PORT"],
        user=cfg["DB_USER"],
        password=cfg["DB_PASSWORD"],
        charset="utf8mb4",
        autocommit=False,
    )
    try:
        files = LOAD_ORDER if with_seed else LOAD_ORDER[:-1]
        return load_sql(conn, files, database)
    finally:
        conn.close()


@click.command("init-db")
@click.option("--database", default=None, help="Target database (default: DB_NAME).")
@click.option("--no-seed", is_flag=True, help="Load schema, triggers, views and procedures only.")
def init_db_command(database: str | None, no_seed: bool) -> None:
    """Drop and recreate the database from sql/01..05."""
    target = database or current_app.config["DB_NAME"]
    n = init_database(target, with_seed=not no_seed)
    click.echo(f"Loaded {n} statements into `{target}`.")
