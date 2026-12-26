"""Tests that start Spark. They run in the Spark container (``make test-spark``), and are
skipped by ``make test``, because the ``.venv`` of the project has no PySpark."""

import os

import pytest

from literary_data_platform.transform.spark_session import spark_session


@pytest.fixture(scope="session")
def spark_environ() -> dict[str, str]:
    """The settings of the container, with a smaller Spark."""
    return {**os.environ, "SPARK_MASTER": "local[2]", "SPARK_DRIVER_MEMORY": "1g"}


@pytest.fixture(scope="session")
def spark(spark_environ):
    """One session for all the tests: starting Spark takes seconds."""
    session = spark_session("tests", spark_environ)
    yield session
    session.stop()
