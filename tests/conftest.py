"""Test fixtures.

The suite needs a running MariaDB/MySQL (e.g. `docker compose up -d db`) and
uses the DB_* settings from .env. It builds a throwaway database named
TEST_DB_NAME (default nexusarena_test) from sql/01..05 once per session.

* `conn`  - raw PyMySQL connection; everything is rolled back after the test,
            so constraint/procedure tests never leave data behind.
* `client` - Flask test client bound to the test database. Route tests that
            write data reload the database first (`fresh_db`).
"""

from __future__ import annotations

import os

import pymysql
import pytest
from pymysql.cursors import DictCursor

from app import create_app
from app.db_init import init_database

TEST_DB = os.environ.get("TEST_DB_NAME", "nexusarena_test")
DEMO_PASSWORD = "nexus2026!"


@pytest.fixture(scope="session")
def app():
    application = create_app({"TESTING": True, "DB_NAME": TEST_DB, "SECRET_KEY": "test", "WTF_CSRF_ENABLED": False})
    with application.app_context():
        init_database(TEST_DB)
    return application


@pytest.fixture
def fresh_db(app):
    """Reload schema + seed (used by tests that commit through the web app)."""
    with app.app_context():
        init_database(TEST_DB)


@pytest.fixture
def conn(app):
    cfg = app.config
    connection = pymysql.connect(
        host=cfg["DB_HOST"],
        port=cfg["DB_PORT"],
        user=cfg["DB_USER"],
        password=cfg["DB_PASSWORD"],
        database=TEST_DB,
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=False,
    )
    with connection.cursor() as cur:
        cur.execute("SET @app_user_id = 1")
    yield connection
    connection.rollback()
    connection.close()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, username: str, password: str = DEMO_PASSWORD):
    client.post("/auth/logout")
    return client.post("/auth/login", data={"username": username, "password": password})
