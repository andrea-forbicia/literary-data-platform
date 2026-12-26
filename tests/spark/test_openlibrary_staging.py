import gzip
import json
from datetime import UTC, date, datetime

import pytest

pytest.importorskip("pyspark", reason="PySpark is only in the Spark image: make test-spark")

from literary_data_platform.ingestion.openlibrary import dump_file_name, raw_key
from literary_data_platform.raw_layer import write_manifest
from literary_data_platform.transform import openlibrary_records
from literary_data_platform.transform.lake_tables import is_complete
from literary_data_platform.transform.openlibrary_staging import (
    build_authors,
    build_editions,
    build_events,
    build_works,
    find_author_duplicates,
    find_edition_duplicates,
    isbn_13,
    isbn_characters,
    language_code,
    main,
    parse_json,
    publication_year,
    select_works,
    table_prefix,
)

MODIFIED = datetime(2026, 1, 1, tzinfo=UTC)


def records(spark, *texts: str, key: str = "/works/OL1W"):
    rows = [(key, 3, MODIFIED, text) for text in texts]
    return spark.createDataFrame(
        rows, "key STRING, revision INT, last_modified TIMESTAMP, json STRING"
    )


def build(spark, dump: str, builder, key: str, content: dict):
    """The staging row of one record."""
    frame = records(spark, json.dumps({"key": key, **content}), key=key)
    (row,) = builder(parse_json(frame, dump)).collect()
    return row


def test_author(spark):
    row = build(
        spark,
        "authors",
        build_authors,
        "/authors/OL1A",
        {"name": " Jane Austen ", "alternate_names": ["J. Austen", " "], "birth_date": ""},
    )

    assert (row.author_id, row.name, row.revision) == ("OL1A", "Jane Austen", 3)
    assert row.alternate_names == ["J. Austen"]
    assert (row.birth_date, row.death_date) == (None, None)


def test_work_authors_in_every_form(spark):
    role = {"type": {"key": "/type/author_role"}}
    authors = [
        {**role, "author": {"key": "/authors/OL2A"}},
        {**role, "author": "/authors/OL1A"},  # the old form
        role,  # nobody
        {**role, "author": {"key": "/authors/OL2A"}, "role": "Editor"},  # repeated
    ]

    row = build(spark, "works", build_works, "/works/OL1W", {"title": "Emma", "authors": authors})

    assert (row.work_id, row.title) == ("OL1W", "Emma")
    assert row.author_ids == ["OL2A", "OL1A"]  # in the order of the source


def test_edition(spark):
    content = {
        "title": "Emma",
        "works": [{"key": "/works/OL1W"}],
        "languages": [{"key": "/languages/eng"}, {"key": "/languages/und"}],
        "publish_date": "November 21, 1998",
        "isbn_10": ["0141439580", "0-14-143951-3", "123"],
        "isbn_13": ["9780141439587"],
        "number_of_pages": 474,
    }

    row = build(spark, "editions", build_editions, "/books/OL1M", content)

    assert (row.edition_id, row.work_ids) == ("OL1M", ["OL1W"])
    assert row.languages == ["eng"]
    assert row.publish_date == "November 21, 1998"
    # The first ISBN-10 is the same number as the ISBN-13.
    assert (row.isbn_13, row.invalid_isbns) == (["9780141439587", "9780141439518"], 1)
    assert row.number_of_pages == 474


def test_edition_without_lists(spark):
    row = build(spark, "editions", build_editions, "/books/OL1M", {"title": "Emma"})

    assert (row.work_ids, row.author_ids, row.languages) == ([], [], [])
    assert (row.isbn_13, row.invalid_isbns) == ([], 0)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("9780141439518", "9780141439518"),
        ("978-0-14-143951-8", "9780141439518"),
        ("\u200e9780141439518", "9780141439518"),  # an invisible character
        ("0141439513", "9780141439518"),  # from ISBN-10
        ("080442957X", "9780804429573"),
        ("080442957x", "9780804429573"),
        ("9780141439519", None),  # wrong check digit
        ("0141439514", None),
        ("388377247", None),  # nine digits
        ("978979944795X", None),
        ("9771234567003", None),  # a periodical, with a right check digit
        ("0000000000", None),
        ("1111111111", None),
        ("B00GVG133U", None),  # an Amazon code
        ("", None),
        (None, None),
    ],
)
def test_isbn_13(spark, value, expected):
    frame = spark.createDataFrame([(value,)], "value STRING")

    (row,) = frame.select(isbn_13(isbn_characters(frame.value)).alias("isbn")).collect()

    assert row.isbn == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("ita", "ita"), ("cmn", "chi"), ("esp", "epo"), ("und", None), (None, None)],
)
def test_language_code(spark, value, expected):
    frame = spark.createDataFrame([(value,)], "value STRING")

    (row,) = frame.select(language_code(frame.value).alias("code")).collect()

    assert row.code == expected


@pytest.mark.parametrize(
    ("text", "year"),
    [
        # Values found in the dump of 2026-11-30.
        ("1997", 1997),
        ("December 31, 1989", 1989),
        ("1972-11-30", 1972),
        ("1926/00/00", 1926),
        ("11 Abril 2023", 2023),
        ("[1984]", 1984),
        ("1565?", 1565),
        ("Min guo 60 [1971", 1971),
        ("2005-01-01T00:00:00Z", 2005),
        ("2007;2007", 2007),
        ("2027", 2027),  # announced
        ("between 1995 and 1999", None),
        ("2006 (2008)", None),
        ("200u", None),
        ("19--?", None),
        ("20130106", None),
        ("[n.d.]", None),
        ("2050", None),
        ("1000", None),
        ("9901", None),
        (None, None),
    ],
)
def test_publication_year(spark, text, year):
    frame = spark.createDataFrame([(text,)], "text STRING")

    (row,) = frame.select(publication_year(frame.text, 2027).alias("year")).collect()

    assert row.year == year


def test_nul_characters_are_removed(spark):
    row = build(spark, "works", build_works, "/works/OL1W", {"title": "Em\x00ma"})

    assert row.title == "Emma"


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Emma\t", "Emma"),
        ("\r\n Emma \n", "Emma"),
        ("\u3000紅樓夢\u00a0", "紅樓夢"),
        ("Pride\tand\nPrejudice", "Pride\tand\nPrejudice"),  # only at the ends
        ("\t\u3000 ", None),
    ],
)
def test_spaces_of_every_kind_are_removed_at_the_ends(spark, title, expected):
    row = build(spark, "works", build_works, "/works/OL1W", {"title": title})

    assert row.title == expected


def test_a_wrong_type_loses_one_field_and_is_marked(spark):
    text = json.dumps({"key": "/works/OL1W", "title": "Emma", "subjects": "England"})

    (row,) = parse_json(records(spark, text), "works").collect()

    assert (row.r.title, row.r.subjects) == ("Emma", None)
    assert row.r["_corrupt"] == text


def test_text_that_is_not_json_has_no_key(spark):
    (row,) = parse_json(records(spark, '{"key": "/works/OL1W", "ti'), "works").collect()

    assert row.r.key is None


def test_events(spark):
    lines = ["/works/OL1W\t\\N\t5\t2018-06-20", "/works/OL1W\t/books/OL2M\tfive\t2018-06-31"]
    frame = spark.createDataFrame([(line,) for line in lines], "value STRING")

    good, bad = build_events(frame, "rating", "int").collect()

    assert tuple(good) == ("OL1W", None, 5, date(2018, 6, 20))
    assert tuple(bad) == ("OL1W", "OL2M", None, None)


EDITIONS = "edition_id STRING, title STRING, isbn_13 ARRAY<STRING>"
FIRST, SECOND = "9780141439518", "9780141439587"


def test_edition_duplicates_need_the_same_isbn_and_title(spark):
    editions = spark.createDataFrame(
        [
            ("OL10M", "EMMA!", [FIRST]),
            ("OL9M", "Emma", [FIRST]),  # the oldest: 9 comes before 10
            ("OL11M", "Emma", [SECOND, FIRST]),  # compared by its smallest ISBN
            ("OL12M", "Persuasion", [FIRST]),  # another title
            ("OL13M", "Emma", [SECOND]),  # another ISBN
            ("OL14M", "Emma", []),
            ("OL15M", "Emma", []),
            ("OL16M", None, [FIRST]),
            ("OL17M", "...", [FIRST]),
            ("OL18M", "!", [FIRST]),
        ],
        EDITIONS,
    )

    rows = find_edition_duplicates(editions, date(2026, 11, 30)).collect()

    assert {tuple(row) for row in rows} == {("OL10M", "OL9M"), ("OL11M", "OL9M")}


def test_author_duplicates_need_the_same_name_and_birth_year(spark):
    authors = spark.createDataFrame(
        [
            ("OL1A", "Denis Bajram", "1970"),
            ("OL2A", "denis bajram", "9 May 1970"),
            ("OL3A", "Denis Bajram", "1971"),
            ("OL4A", "Denis Bajram", None),
            ("OL5A", "David Wright", "19.."),  # not a year
            ("OL6A", "David Wright", "19.."),
            ("OL7A", "André Gide", "1869"),
            ("OL8A", "Andre Gide", "1869"),  # an accent is a difference
        ],
        "author_id STRING, name STRING, birth_date STRING",
    )

    rows = find_author_duplicates(authors, date(2026, 11, 30)).collect()

    assert [tuple(row) for row in rows] == [("OL2A", "OL1A")]


def test_subset_has_the_works_of_the_period_and_the_ones_with_readers(spark):
    works = spark.createDataFrame(
        [
            ("OL1W", None),  # English, 1815
            ("OL2W", None),  # French, 1862
            ("OL3W", None),  # English, 1995
            ("OL4W", None),  # English, 1995, with a rating
            ("OL5W", 1789),  # an older year on the work, in the reading log
            ("OL6W", 1900),  # no editions
            ("OL7W", 1850),  # English, no year on the edition
            ("OL8W", None),  # English, reprinted after the period
        ],
        "work_id STRING, first_publish_year INT",
    )
    editions = spark.createDataFrame(
        [
            (["OL1W"], ["eng"], 1815),
            (["OL2W"], ["fre"], 1862),
            (["OL3W"], ["eng"], 1995),
            (["OL4W"], ["eng"], 1995),
            (["OL5W"], ["eng"], 1818),
            (["OL7W"], ["eng"], None),
            (["OL8W"], ["eng"], 2001),
            (["OL8W"], ["eng", "fre"], 1930),
            ([], ["eng"], 1900),
        ],
        "work_ids ARRAY<STRING>, languages ARRAY<STRING>, publish_year INT",
    )
    # OL99W is not a work any more.
    ratings = spark.createDataFrame([("OL4W",), ("OL4W",), ("OL99W",)], "work_id STRING")
    reading_log = spark.createDataFrame([("OL5W",), ("OL4W",)], "work_id STRING")

    subset = select_works(works, editions, ratings, reading_log, date(2026, 11, 30))

    assert sorted(tuple(row) for row in subset.collect()) == [
        ("OL1W", 1815, True, False),
        ("OL4W", 1995, False, True),
        ("OL5W", 1789, False, True),
        ("OL7W", 1850, True, False),
        ("OL8W", 1930, True, False),
    ]


# On the object storage


@pytest.fixture
def stage(s3, test_bucket, spark, spark_environ):
    """Function that stores a small snapshot and runs both commands on it."""
    environ = {**spark_environ, "S3_BUCKET": test_bucket}

    def store_and_stage(
        snapshot: date, *tables: str, convert: bool = True, good_rows: int = 300
    ) -> int:
        """Two bad works and one bad rating, among ``good_rows`` good ones of each."""
        start = "\t3\t2026-01-01T00:00:00\t"
        works = [
            "/type/work\t/works/OL1W"
            + start
            + '{"key": "/works/OL1W", "title": "Emma", "first_publish_date": "1815"}',
            "/type/work\t/works/OL2W" + start + '{"key": "/works/OL2W", "title": "Cut',
            "/type/work\t/works/OL3W"
            + start
            + '{"key": "/works/OL3W", "subjects": 1, "first_publish_date": "n.d."}',
        ]
        works.append(
            "/type/work\t/works/ia:emma" + start + '{"key": "/works/ia:emma", "title": "Emma"}'
        )
        ratings = ["/works/OL1W\t\\N\t5\t2018-06-20", "/works/OL1W\t\\N\t?\t2018-06-20"]
        for number in range(100, 100 + good_rows):
            key = f"/works/OL{number}W"
            works.append(f'/type/work\t{key}{start}{{"key": "{key}", "title": "Good"}}')
            ratings.append(f"{key}\t\\N\t4\t2018-06-20")
        files = []
        for dump, lines in {"works": works, "ratings": ratings}.items():
            body = gzip.compress("".join(f"{line}\n" for line in lines).encode())
            s3.put_object(Bucket=test_bucket, Key=raw_key(dump, snapshot), Body=body)
            files.append({"name": dump_file_name(dump, snapshot), "size_bytes": len(body)})
        write_manifest(s3, test_bucket, "openlibrary", snapshot, files)
        argv = ["--date", str(snapshot)]
        if convert:
            assert openlibrary_records.main(["works", *argv], environ=environ) == 0
        return main([*tables, *argv], environ=environ)

    return store_and_stage


@pytest.mark.integration
def test_command_writes_the_tables_and_reports_bad_records(spark, test_bucket, stage, caplog):
    snapshot = date(1970, 1, 1)
    caplog.set_level("INFO")

    assert stage(snapshot, "works", "ratings") == 0

    works = spark.read.parquet(f"s3a://{test_bucket}/{table_prefix('works', snapshot)}")
    assert {(row.work_id, row.title) for row in works.where("title != 'Good'").collect()} == {
        ("OL1W", "Emma"),
    }
    assert {(row.work_id, row.title) for row in works.where("title IS NULL").collect()} == {
        ("OL3W", None),
    }
    ratings = spark.read.parquet(f"s3a://{test_bucket}/{table_prefix('ratings', snapshot)}")
    assert [row.rating for row in ratings.where("work_id = 'OL1W'").collect()] == [5]
    assert {row.first_publish_year for row in works.collect()} == {1815, None}
    assert "works: 302 rows" in caplog.text
    assert "works: a year in 1 of 2 dates" in caplog.text
    assert "works: discarded 1 records, not JSON" in caplog.text
    assert "works: discarded 1 records without an identifier" in caplog.text
    assert "works: 1 records with a field of an unexpected type" in caplog.text
    assert "ratings: discarded 1 malformed rows" in caplog.text


@pytest.mark.integration
@pytest.mark.parametrize(
    ("day", "table", "message"),
    [
        (4, "works", "works: discarded 2 rows of 54, more than 1%"),
        (5, "ratings", "ratings: discarded 1 rows of 52, more than 1%"),
    ],
)
def test_too_many_discarded_rows_leave_no_complete_table(
    s3, test_bucket, stage, caplog, day, table, message
):
    snapshot = date(1970, 1, day)

    assert stage(snapshot, table, good_rows=50) == 1

    assert message in caplog.text
    assert not is_complete(s3, test_bucket, table_prefix(table, snapshot))


@pytest.mark.integration
def test_missing_records_stop_the_command(stage, caplog):
    assert stage(date(1970, 1, 2), "ratings", "works", convert=False) == 1

    assert 'run make openlibrary-records DUMPS="works"' in caplog.text


@pytest.mark.integration
def test_duplicates_are_built_from_the_staging_table(s3, test_bucket, spark, spark_environ, caplog):
    snapshot = date(1970, 1, 3)
    write_manifest(s3, test_bucket, "openlibrary", snapshot, [])
    argv = ["edition_duplicates", "--date", str(snapshot)]
    environ = {**spark_environ, "S3_BUCKET": test_bucket}

    assert main(argv, environ=environ) == 1
    assert (
        f"tables to build first in s3://{test_bucket}: {table_prefix('editions', snapshot)}"
        in caplog.text
    )

    rows = [("OL1M", "Emma", [FIRST]), ("OL2M", "Emma", [FIRST])]
    editions = spark.createDataFrame(rows, EDITIONS)
    editions.write.parquet(f"s3a://{test_bucket}/{table_prefix('editions', snapshot)}")

    assert main(argv, environ=environ) == 0
    path = f"s3a://{test_bucket}/{table_prefix('edition_duplicates', snapshot)}"
    assert [tuple(row) for row in spark.read.parquet(path).collect()] == [("OL2M", "OL1M")]
