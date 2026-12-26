"""Tests of the load of the curated Open Library tables.

The integration tests need PostgreSQL and the object storage of ``make up``: each one writes
a tiny star schema in the test bucket and loads it into a temporary database.
"""

import io
import re
from datetime import date

import psycopg
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from psycopg.conninfo import conninfo_to_dict

from literary_data_platform.transform.lake_tables import MissingTableError, table_files
from literary_data_platform.transform.load_openlibrary import (
    KEYS_FILE,
    TABLES_FILE,
    csv_bytes,
    main,
    read_sql,
)
from literary_data_platform.transform.openlibrary_curated import TABLES, curated_prefix

SNAPSHOT = date(2019, 6, 30)
TITLE = 'A "quoted", title\nwith a \\ and a newline'


def star_schema() -> dict[str, pa.Table]:
    """Two works, one of them with a reader and an edition, in the types Spark writes."""
    int32 = pa.int32()
    return {
        "works": pa.table(
            {
                "work_id": ["OL1W", "OL2W"],
                "title": [TITLE, None],
                "subtitle": ["", None],
                "first_year": pa.array([1813, None], int32),
                "in_period": [True, False],
                "has_readers": [True, True],
            }
        ),
        "work_authors": pa.table(
            {"work_id": ["OL1W"], "author_id": ["OL1A"], "position": pa.array([1], int32)}
        ),
        "authors": pa.table(
            {
                "author_id": ["OL1A"],
                "name": ["Jane Austen"],
                "birth_year": pa.array([1775], int32),
                "death_year": pa.array([1817], int32),
            }
        ),
        "editions": pa.table(
            {
                "edition_id": ["OL1M"],
                "work_id": ["OL1W"],
                "title": ["Pride and Prejudice"],
                "subtitle": pa.array([None], pa.string()),
                "publish_year": pa.array([1813], int32),
                "number_of_pages": pa.array([None], int32),
                "canonical_edition_id": ["OL1M"],
            }
        ),
        "edition_languages": pa.table({"edition_id": ["OL1M"], "language": ["eng"]}),
        "edition_isbns": pa.table({"edition_id": ["OL1M"], "isbn_13": ["9780306406157"]}),
        "ratings": pa.table(
            {
                "work_id": ["OL1W", "OL1W"],
                "edition_id": ["OL1M", None],
                "rating": pa.array([5, 4], int32),
                "date": [date(2018, 5, 5), date(2019, 1, 2)],
            }
        ),
        "reading_log": pa.table(
            {
                "work_id": ["OL1W", "OL2W", "OL2W"],
                "edition_id": ["OL1M", None, None],
                "shelf": ["Already Read", "Want to Read", "Want to Read"],
                # Both sides of a bound between two partitions, and the last day.
                "date": [date(2018, 12, 31), date(2019, 1, 1), SNAPSHOT],
            }
        ),
        "work_stats": pa.table(
            {
                "work_id": ["OL1W", "OL2W"],
                "editions": [1, 0],
                "ratings": [2, 0],
                "average_rating": [4.5, None],
                "want_to_read": [0, 2],
                "currently_reading": [0, 0],
                "already_read": [1, 0],
                "stopped_reading": [0, 0],
            }
        ),
    }


# --- unit tests -----------------------------------------------------------------------


def test_the_ddl_creates_exactly_the_tables_that_are_loaded():
    ddl = read_sql(TABLES_FILE)
    assert sorted(re.findall(r"CREATE TABLE curated\.(\w+)", ddl)) == sorted(TABLES)
    dropped = re.search(r"DROP TABLE IF EXISTS(.*?);", ddl, flags=re.DOTALL).group(1)
    assert sorted(re.findall(r"curated\.(\w+)", dropped)) == sorted(TABLES)


def test_every_table_except_the_facts_has_a_primary_key():
    keys = re.findall(r"ALTER TABLE curated\.(\w+) ADD PRIMARY KEY", read_sql(KEYS_FILE))
    assert set(TABLES) - set(keys) == {"ratings", "reading_log"}


def test_csv_tells_an_empty_string_from_a_missing_value():
    batch = pa.record_batch({"text": ["", None], "number": pa.array([None, 7])})
    assert csv_bytes(batch) == b'"",\n,7\n'


# --- integration tests ----------------------------------------------------------------


@pytest.fixture
def store(s3, test_bucket):
    """Function that writes curated tables as Spark does; they are deleted after the test."""

    def write(tables: dict[str, pa.Table], complete: bool = True) -> None:
        for name, table in tables.items():
            prefix = curated_prefix(name, SNAPSHOT)
            # Two files, as Spark writes one for each partition.
            for number, part in enumerate((table.slice(0, 1), table.slice(1))):
                body = io.BytesIO()
                pq.write_table(part, body)
                key = f"{prefix}part-{number:05}.zstd.parquet"
                s3.put_object(Bucket=test_bucket, Key=key, Body=body.getvalue())
            if complete:
                s3.put_object(Bucket=test_bucket, Key=prefix + "_SUCCESS", Body=b"")

    yield write
    pages = s3.get_paginator("list_objects_v2").paginate(
        Bucket=test_bucket, Prefix="curated/openlibrary/"
    )
    for page in pages:
        for item in page.get("Contents", []):
            s3.delete_object(Bucket=test_bucket, Key=item["Key"])


@pytest.fixture
def environ(test_db, s3_environ) -> dict[str, str]:
    """Settings that point to the temporary database and to the test bucket."""
    params = conninfo_to_dict(test_db)
    return {
        **s3_environ,
        "POSTGRES_HOST": str(params["host"]),
        "POSTGRES_PORT": str(params["port"]),
        "POSTGRES_USER": str(params["user"]),
        "POSTGRES_PASSWORD": str(params["password"]),
        "POSTGRES_DB": str(params["dbname"]),
        "POSTGRES_MAINTENANCE_MEMORY": "64MB",
    }


def load(environ) -> int:
    return main(["--date", SNAPSHOT.isoformat()], environ)


def count_rows(conninfo: str) -> dict[str, int]:
    with psycopg.connect(conninfo) as connection:
        return {
            table: connection.execute(f"SELECT count(*) FROM curated.{table}").fetchone()[0]
            for table in TABLES
        }


@pytest.mark.integration
def test_loads_every_row_and_twice_gives_the_same(test_db, environ, store):
    tables = star_schema()
    store(tables)
    expected = {name: table.num_rows for name, table in tables.items()}

    assert load(environ) == 0
    assert count_rows(test_db) == expected
    assert load(environ) == 0
    assert count_rows(test_db) == expected


@pytest.mark.integration
def test_values_survive_the_load(test_db, environ, store):
    store(star_schema())
    assert load(environ) == 0

    with psycopg.connect(test_db) as connection:
        works = connection.execute("SELECT * FROM curated.works ORDER BY work_id").fetchall()
        average = connection.execute(
            "SELECT average_rating FROM curated.work_stats ORDER BY work_id"
        ).fetchall()

    assert works == [
        ("OL1W", TITLE, "", 1813, True, True),
        ("OL2W", None, None, None, False, True),
    ]
    assert average == [(4.5,), (None,)]


@pytest.mark.integration
def test_every_event_is_in_the_partition_of_its_year(test_db, environ, store):
    store(star_schema())
    assert load(environ) == 0

    with psycopg.connect(test_db) as connection:
        rows = connection.execute(
            "SELECT tableoid::regclass::text, date FROM curated.reading_log ORDER BY date"
        ).fetchall()

    assert rows == [
        ("curated.reading_log_2018", date(2018, 12, 31)),
        ("curated.reading_log_2019", date(2019, 1, 1)),
        ("curated.reading_log_2019", SNAPSHOT),
    ]


@pytest.mark.integration
def test_a_filter_on_the_date_reads_only_its_partition(test_db, environ, store):
    store(star_schema())
    assert load(environ) == 0

    with psycopg.connect(test_db) as connection:
        plan = connection.execute(
            "EXPLAIN SELECT count(*) FROM curated.reading_log "
            "WHERE date >= '2018-01-01' AND date < '2019-01-01'"
        ).fetchall()

    text = "\n".join(line for (line,) in plan)
    assert set(re.findall(r"reading_log_\d{4}", text)) == {"reading_log_2018"}


def replaced(table: pa.Table, column: str, values: list) -> pa.Table:
    """``table`` with other values in ``column``."""
    index = table.schema.get_field_index(column)
    return table.set_column(index, column, pa.array(values, table.schema.field(column).type))


@pytest.mark.integration
@pytest.mark.parametrize(
    ("table", "column", "values", "message"),
    [
        ("editions", "work_id", ["OL9W"], "foreign key"),
        ("works", "work_id", ["OL1W", "OL1W"], "works_pkey"),
        ("ratings", "rating", [5, 6], "ratings_rating_check"),
        (
            "reading_log",
            "date",
            [date(2018, 1, 1), date(2019, 1, 1), date(2020, 1, 1)],
            "no partition",
        ),
    ],
    ids=["orphan", "duplicate", "impossible rating", "after the snapshot"],
)
def test_a_wrong_row_leaves_the_previous_tables(
    test_db, environ, store, caplog, table, column, values, message
):
    tables = star_schema()
    store(tables)
    assert load(environ) == 0
    before = count_rows(test_db)

    # One more author too, loaded before the error: it must not stay.
    other = replaced(tables["authors"], "author_id", ["OL2A"])
    store(
        {
            "authors": pa.concat_tables([tables["authors"], other]),
            table: replaced(tables[table], column, values),
        }
    )

    assert load(environ) == 1
    assert message in caplog.text
    assert count_rows(test_db) == before


@pytest.mark.integration
def test_a_column_that_is_not_in_the_ddl_is_an_error(environ, store, caplog):
    tables = star_schema()
    tables["authors"] = tables["authors"].append_column("country", pa.array(["UK"]))
    store(tables)

    assert load(environ) == 1
    assert "country" in caplog.text


@pytest.mark.integration
def test_an_incomplete_table_stops_the_load(s3, test_bucket, environ, store, caplog):
    store(star_schema(), complete=False)

    with pytest.raises(MissingTableError):
        table_files(s3, test_bucket, curated_prefix("works", SNAPSHOT))
    assert load(environ) == 1
    assert "curated/openlibrary/2019-06-30/works/" in caplog.text
