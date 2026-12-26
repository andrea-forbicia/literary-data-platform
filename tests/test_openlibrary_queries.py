"""Tests of the analytical queries on the curated Open Library tables (step 2.10).

Each test writes a few rows, whose answer can be worked out by hand, in a temporary database
with the real tables and keys.
"""

from datetime import date

import psycopg
import pytest

from literary_data_platform.transform.load_openlibrary import (
    KEYS_FILE,
    TABLES_FILE,
    create_partitions,
    read_sql,
)

pytestmark = pytest.mark.integration

NORMAL = date(2025, 3, 1)
BULK = date(2026, 7, 15)  # in the months of the suspected bulk import (D53)


@pytest.fixture
def warehouse(test_db):
    """Connection to empty curated tables, with an edition to refer to."""
    with psycopg.connect(test_db) as connection, connection.cursor() as cursor:
        cursor.execute(read_sql(TABLES_FILE))
        create_partitions(cursor, 2026)
        cursor.execute(read_sql(KEYS_FILE))
        add_work(cursor, "OL1W", 1813)
        cursor.execute(
            "INSERT INTO curated.editions (edition_id, work_id, canonical_edition_id) "
            "VALUES ('OL1M', 'OL1W', 'OL1M')"
        )
        yield cursor


def add_work(cursor, work_id: str, first_year: int | None) -> None:
    cursor.execute(
        "INSERT INTO curated.works VALUES (%s, NULL, NULL, %s, true, true)", (work_id, first_year)
    )


def add_author(cursor, author_id: str, name: str, work_ids: list[str]) -> None:
    cursor.execute("INSERT INTO curated.authors VALUES (%s, %s, NULL, NULL)", (author_id, name))
    for work_id in work_ids:
        cursor.execute("INSERT INTO curated.work_authors VALUES (%s, %s, 1)", (work_id, author_id))


def add_readings(cursor, work_id, times, day=NORMAL, edition_id=None, shelf="Already Read"):
    for _ in range(times):
        cursor.execute(
            "INSERT INTO curated.reading_log VALUES (%s, %s, %s, %s)",
            (work_id, edition_id, shelf, day),
        )


def add_rating(cursor, work_id, rating, day=NORMAL, edition_id=None):
    cursor.execute(
        "INSERT INTO curated.ratings VALUES (%s, %s, %s, %s)", (work_id, edition_id, rating, day)
    )


def most_read(cursor) -> list[tuple]:
    cursor.execute(read_sql("queries/most_read_authors.sql"))
    return [(name, int(readings), works) for name, _, readings, works in cursor.fetchall()]


def by_decade(cursor) -> list[tuple]:
    cursor.execute(read_sql("queries/ratings_by_decade.sql"))
    return [(decade, works, n, float(average)) for decade, works, n, average in cursor.fetchall()]


def test_ratings_and_editions_do_not_multiply_the_readings(warehouse):
    add_author(warehouse, "OL1A", "Jane Austen", ["OL1W"])
    add_readings(warehouse, "OL1W", 3)
    add_readings(warehouse, "OL1W", 5, shelf="Want to Read")
    for _ in range(4):
        add_rating(warehouse, "OL1W", 5)

    assert most_read(warehouse) == [("Jane Austen", 3, 1)]


def test_a_work_with_two_authors_counts_for_both(warehouse):
    add_work(warehouse, "OL2W", 1990)
    add_author(warehouse, "OL1A", "Terry Pratchett", ["OL1W", "OL2W"])
    add_author(warehouse, "OL2A", "Neil Gaiman", ["OL2W"])
    add_readings(warehouse, "OL1W", 1)
    add_readings(warehouse, "OL2W", 2)

    assert most_read(warehouse) == [("Terry Pratchett", 3, 2), ("Neil Gaiman", 2, 1)]


def test_the_bulk_readings_are_left_out_and_the_others_stay(warehouse):
    add_author(warehouse, "OL1A", "Jane Austen", ["OL1W"])
    add_readings(warehouse, "OL1W", 10, day=BULK)
    add_readings(warehouse, "OL1W", 1, day=BULK, edition_id="OL1M")
    # The days just outside the period.
    add_readings(warehouse, "OL1W", 1, day=date(2026, 4, 30))
    add_readings(warehouse, "OL1W", 1, day=date(2026, 10, 1))

    assert most_read(warehouse) == [("Jane Austen", 3, 1)]


def test_the_average_of_a_decade_is_over_the_ratings(warehouse):
    add_work(warehouse, "OL2W", 1819)
    for rating in (5, 5, 5):
        add_rating(warehouse, "OL1W", rating)
    add_rating(warehouse, "OL2W", 1)

    # The average of the averages of the two works would be 3.
    assert by_decade(warehouse) == [(1810, 2, 4, 4.0)]


def test_works_before_1800_or_without_a_year_are_left_out(warehouse):
    for work_id, year in (("OL2W", 1799), ("OL3W", 1800), ("OL4W", None)):
        add_work(warehouse, work_id, year)
        add_rating(warehouse, work_id, 3)

    assert by_decade(warehouse) == [(1800, 1, 1, 3.0)]


def test_only_the_ratings_of_the_bulk_import_are_left_out(warehouse):
    add_rating(warehouse, "OL1W", 4, day=BULK)  # the only one left out
    add_rating(warehouse, "OL1W", 2, day=BULK)
    add_rating(warehouse, "OL1W", 4, day=BULK, edition_id="OL1M")
    add_rating(warehouse, "OL1W", 4, day=NORMAL)

    assert by_decade(warehouse) == [(1810, 1, 3, 3.33)]
