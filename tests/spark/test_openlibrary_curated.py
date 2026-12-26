import json
from datetime import UTC, date, datetime

import pytest

pytest.importorskip("pyspark", reason="PySpark is only in the Spark image: make test-spark")

from literary_data_platform.transform.openlibrary_curated import (
    TABLES,
    build_authors,
    build_editions,
    build_events,
    build_work_authors,
    build_work_stats,
    curated_prefix,
    main,
)
from literary_data_platform.transform.openlibrary_staging import table_prefix

SNAPSHOT = date(2026, 11, 30)


def rows(frame) -> set[tuple]:
    return {tuple(row) for row in frame.collect()}


def test_work_authors_use_the_canonical_author_once(spark):
    works = spark.createDataFrame(
        [
            ("OL1W", ["OL5A", "OL2A", "OL1A"]),  # OL2A is a duplicate of OL1A
            ("OL2W", ["OL9A"]),  # not in the dump of the authors
            ("OL3W", ["OL1A"]),  # not in the subset
            ("OL4W", []),
        ],
        "work_id STRING, author_ids ARRAY<STRING>",
    )
    subset = spark.createDataFrame([("OL1W",), ("OL2W",), ("OL4W",)], "work_id STRING")
    authors = spark.createDataFrame([("OL1A",), ("OL2A",), ("OL5A",)], "author_id STRING")
    duplicates = spark.createDataFrame([("OL2A", "OL1A")], "author_id STRING, canonical_id STRING")

    pairs = build_work_authors(works, subset, authors, duplicates, SNAPSHOT)

    assert rows(pairs) == {("OL1W", "OL5A", 1), ("OL1W", "OL1A", 2)}


def test_authors_are_the_ones_of_the_works_with_their_years(spark):
    authors = spark.createDataFrame(
        [("OL1A", "Jane Austen", "16 December 1775", "1817"), ("OL2A", "Nobody", None, None)],
        "author_id STRING, name STRING, birth_date STRING, death_date STRING",
    )
    pairs = spark.createDataFrame(
        [("OL1W", "OL1A"), ("OL2W", "OL1A")], "work_id STRING, author_id STRING"
    )

    assert rows(build_authors(authors, pairs, SNAPSHOT)) == {("OL1A", "Jane Austen", 1775, 1817)}


def test_editions_belong_to_one_work_and_name_their_canonical_record(spark):
    editions = spark.createDataFrame(
        [
            ("OL1M", ["OL1W"], "Emma", None, 1815, 300),
            ("OL2M", ["OL1W", "OL2W"], "EMMA", None, 1815, None),
            ("OL3M", ["OL9W"], "Other", None, 1900, None),
            ("OL4M", [], "No work", None, 1900, None),
        ],
        "edition_id STRING, work_ids ARRAY<STRING>, title STRING, subtitle STRING, "
        "publish_year INT, number_of_pages INT",
    )
    works = spark.createDataFrame([("OL1W",), ("OL2W",)], "work_id STRING")
    duplicates = spark.createDataFrame([("OL2M", "OL1M")], "edition_id STRING, canonical_id STRING")

    built = build_editions(editions, works, duplicates, SNAPSHOT)

    assert rows(built.select("edition_id", "work_id", "canonical_edition_id")) == {
        ("OL1M", "OL1W", "OL1M"),
        ("OL2M", "OL1W", "OL1M"),
    }


def test_events_keep_the_work_when_the_edition_is_unknown(spark):
    events = spark.createDataFrame(
        [("OL1W", "OL1M", 5), ("OL1W", "OL9M", 4), ("OL1W", None, 3), ("OL9W", "OL1M", 2)],
        "work_id STRING, edition_id STRING, rating INT",
    )
    works = spark.createDataFrame([("OL1W",)], "work_id STRING")
    editions = spark.createDataFrame([("OL1M",)], "edition_id STRING")

    assert rows(build_events(events, works, editions, SNAPSHOT)) == {
        ("OL1W", "OL1M", 5),
        ("OL1W", None, 4),
        ("OL1W", None, 3),
    }


def test_work_stats_do_not_multiply_editions_ratings_and_readers(spark):
    works = spark.createDataFrame([("OL1W",), ("OL2W",)], "work_id STRING")
    editions = spark.createDataFrame(
        [("OL1W", "OL1M"), ("OL1W", "OL1M"), ("OL1W", "OL3M")],
        "work_id STRING, canonical_edition_id STRING",
    )
    ratings = spark.createDataFrame([("OL1W", 5), ("OL1W", 4)], "work_id STRING, rating INT")
    reading_log = spark.createDataFrame(
        [("OL1W", "Want to Read"), ("OL1W", "Want to Read"), ("OL1W", "Already Read")],
        "work_id STRING, shelf STRING",
    )

    stats = build_work_stats(works, editions, ratings, reading_log, SNAPSHOT)

    assert rows(stats) == {
        ("OL1W", 2, 2, 4.5, 2, 0, 1, 0),
        ("OL2W", 0, 0, None, 0, 0, 0, 0),
    }


# On the object storage


@pytest.fixture
def store_staging(spark, test_bucket):
    """Function that writes a very small staging, all the tables that the job needs."""
    modified = datetime(2026, 1, 1, tzinfo=UTC)
    tables = {
        "works": (
            [("OL1W", "Emma", None, ["OL1A"], modified), ("OL2W", "Out", None, ["OL1A"], modified)],
            "work_id STRING, title STRING, subtitle STRING, author_ids ARRAY<STRING>, "
            "last_modified TIMESTAMP",
        ),
        "subset_works": (
            [("OL1W", 1815, True, True)],
            "work_id STRING, first_year INT, in_period BOOLEAN, has_readers BOOLEAN",
        ),
        "authors": (
            [("OL1A", "Jane Austen", "1775", "1817")],
            "author_id STRING, name STRING, birth_date STRING, death_date STRING",
        ),
        "author_duplicates": ([], "author_id STRING, canonical_id STRING"),
        "editions": (
            [("OL1M", ["OL1W"], "Emma", None, 1815, 300, ["eng", "fre"], ["9780141439587"])],
            "edition_id STRING, work_ids ARRAY<STRING>, title STRING, subtitle STRING, "
            "publish_year INT, number_of_pages INT, languages ARRAY<STRING>, "
            "isbn_13 ARRAY<STRING>",
        ),
        "edition_duplicates": ([], "edition_id STRING, canonical_id STRING"),
        "ratings": (
            [("OL1W", "OL1M", 5, date(2020, 1, 1)), ("OL2W", None, 1, date(2020, 1, 1))],
            "work_id STRING, edition_id STRING, rating INT, date DATE",
        ),
        "reading_log": (
            [("OL1W", None, "Already Read", date(2020, 1, 1))],
            "work_id STRING, edition_id STRING, shelf STRING, date DATE",
        ),
    }

    def store(snapshot: date) -> None:
        for name, (content, schema) in tables.items():
            frame = spark.createDataFrame(content, schema)
            frame.write.parquet(f"s3a://{test_bucket}/{table_prefix(name, snapshot)}")

    return store


@pytest.mark.integration
def test_command_builds_every_table(s3, test_bucket, spark, spark_environ, store_staging, caplog):
    snapshot = date(1960, 1, 1)
    environ = {**spark_environ, "S3_BUCKET": test_bucket}
    argv = ["--date", str(snapshot)]

    # Without the staging the command names what is missing.
    assert main(argv, environ=environ) == 1
    assert table_prefix("works", snapshot) in caplog.text

    store_staging(snapshot)
    assert main(argv, environ=environ) == 0

    def table(name: str) -> set[tuple]:
        return rows(spark.read.parquet(f"s3a://{test_bucket}/{curated_prefix(name, snapshot)}"))

    assert {name: len(table(name)) for name in TABLES} == {
        "works": 1,
        "work_authors": 1,
        "authors": 1,
        "editions": 1,
        "edition_languages": 2,
        "edition_isbns": 1,
        "ratings": 1,
        "reading_log": 1,
        "work_stats": 1,
    }
    assert table("works") == {("OL1W", "Emma", None, 1815, True, True)}
    assert table("work_stats") == {("OL1W", 1, 1, 5.0, 0, 0, 1, 0)}
    success = s3.get_object(Bucket=test_bucket, Key=curated_prefix("works", snapshot) + "_SUCCESS")
    assert json.loads(success["Body"].read())["committer"] == "magic"
