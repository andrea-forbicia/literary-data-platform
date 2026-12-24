"""Shared fixtures.

``server_conninfo`` and ``test_db`` serve the integration tests (marker
``integration``): each test gets a new empty database on the PostgreSQL of
``make up``, dropped afterwards, so real data is never touched. Without a reachable
server they are skipped, unless ``REQUIRE_POSTGRES=1`` is set (the CI sets it, D33):
then a missing server is an error, so a broken CI database cannot pass by skipping.

``s3`` and ``test_bucket`` do the same for the object storage, with ``REQUIRE_S3=1``: the
tests share a temporary bucket, never the one of the data lake.
"""

import os
import uuid

import psycopg
import pytest
import requests
from psycopg import sql
from psycopg.conninfo import make_conninfo

from literary_data_platform.config import load_env_file, postgres_conninfo
from literary_data_platform.object_storage import s3_client, s3_settings


@pytest.fixture(scope="session")
def server_conninfo():
    load_env_file()
    try:
        conninfo = postgres_conninfo()
        with psycopg.connect(conninfo, connect_timeout=2):
            pass
    except Exception as exc:  # no settings or no server: skip, unless required
        if os.environ.get("REQUIRE_POSTGRES") == "1":
            pytest.fail(f"PostgreSQL required (REQUIRE_POSTGRES=1) but not available: {exc}")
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


@pytest.fixture(scope="session")
def s3():
    """S3 client for the SeaweedFS of ``make up``."""
    load_env_file()
    try:
        settings = s3_settings()
        # A quick look first: the client would repeat a refused connection for seconds.
        requests.get(f"{settings.endpoint_url}/healthz", timeout=2).raise_for_status()
    except Exception as exc:  # no settings or no server: skip, unless required
        if os.environ.get("REQUIRE_S3") == "1":
            pytest.fail(f"Object storage required (REQUIRE_S3=1) but not available: {exc}")
        pytest.skip(f"Object storage not available: {exc}")
    return s3_client(settings)


@pytest.fixture(scope="session")
def test_bucket(s3):
    """Name of a new empty bucket, deleted with its objects at the end of the session."""
    name = f"test-{uuid.uuid4().hex[:12]}"
    s3.create_bucket(Bucket=name)
    yield name
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=name):
        for item in page.get("Contents", []):
            s3.delete_object(Bucket=name, Key=item["Key"])
    s3.delete_bucket(Bucket=name)
