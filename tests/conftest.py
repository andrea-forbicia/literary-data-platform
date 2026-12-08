"""Shared fixtures.

``server_conninfo`` and ``test_db`` serve the integration tests (marker
``integration``): each test gets a new empty database on the PostgreSQL of
``make up``, dropped afterwards, so real data is never touched. Without a reachable
server (for example in CI) the tests that use them are skipped.
"""

import uuid

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from literary_data_platform.config import load_env_file, postgres_conninfo


@pytest.fixture(scope="session")
def server_conninfo():
    load_env_file()
    try:
        conninfo = postgres_conninfo()
        with psycopg.connect(conninfo, connect_timeout=2):
            pass
    except Exception as exc:  # no settings or no server: skip, do not fail
        pytest.skip(f"PostgreSQL not available: {exc}")
    return conninfo


@pytest.fixture
def test_db(server_conninfo):
    """Conninfo of a new empty database, dropped after the test."""
    name = f"test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(server_conninfo, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    yield make_conninfo(server_conninfo, dbname=name)
    with psycopg.connect(server_conninfo, autocommit=True) as admin:
        admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
