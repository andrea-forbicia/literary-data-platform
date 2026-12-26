import gzip
import json
from datetime import date, datetime

import pytest

pytest.importorskip("pyspark", reason="PySpark is only in the Spark image: make test-spark")

from py4j.protocol import Py4JError
from pyspark.errors import PySparkException

from literary_data_platform.ingestion.openlibrary import dump_file_name, raw_key
from literary_data_platform.raw_layer import write_manifest
from literary_data_platform.transform import openlibrary_records
from literary_data_platform.transform.openlibrary_records import (
    BYTES_PER_PARTITION,
    main,
    parse_records,
    partition_count,
    records_prefix,
)


def author(number: int, name: str = "Jane Austen") -> str:
    record = json.dumps({"name": name})
    return f"/type/author\t/authors/OL{number}A\t3\t2010-04-28T06:54:19.472104\t{record}"


def parse(spark, *lines: str):
    frame = spark.createDataFrame([(line,) for line in lines], "value STRING")
    return parse_records(frame, "/type/author").collect()


def test_record_is_split_into_typed_columns(spark):
    (row,) = parse(spark, author(1))

    assert row.valid
    assert (row.key, row.revision) == ("/authors/OL1A", 3)
    assert json.loads(row.json) == {"name": "Jane Austen"}


def test_dates_are_read_as_utc(spark):
    frame = spark.createDataFrame([(author(1),)], "value STRING")

    (row,) = parse_records(frame, "/type/author").selectExpr("string(last_modified) d").collect()

    assert row.d == "2010-04-28 06:54:19.472104"


def test_json_is_kept_as_it_is(spark):
    # Quotes, backslashes and an escaped tab: a CSV reader would change them.
    name = 'A "quoted" \\ name,\twith a tab and an è'

    (row,) = parse(spark, author(1, name))

    assert json.loads(row.json) == {"name": name}


@pytest.mark.parametrize(
    "line",
    [
        "",
        "/type/author\t/authors/OL1A",
        author(1) + "\textra",
        author(1).replace("/type/author", "/type/redirect"),
        author(1).replace("\t3\t", "\tthree\t"),
        author(1).replace("2010-04-28", "2010-14-28"),
    ],
)
def test_malformed_lines_are_not_valid_and_do_not_stop_the_job(spark, line):
    assert [row.valid for row in parse(spark, line, author(2))] == [False, True]


@pytest.mark.parametrize(
    ("size", "expected"),
    [(1, 1), (BYTES_PER_PARTITION, 1), (BYTES_PER_PARTITION + 1, 2)],
)
def test_partitions_follow_the_size_of_the_dump(size, expected):
    assert partition_count(size) == expected


# On the object storage


@pytest.fixture
def convert(s3, test_bucket, spark, spark_environ):
    """Function that stores a dump of authors and runs the command on it."""

    def store_and_convert(snapshot: date, body: bytes, *options: str) -> int:
        s3.put_object(Bucket=test_bucket, Key=raw_key("authors", snapshot), Body=body)
        # Declared larger than it is, to get three files.
        size = 2 * BYTES_PER_PARTITION + 1
        files = [{"name": dump_file_name("authors", snapshot), "size_bytes": size}]
        write_manifest(s3, test_bucket, "openlibrary", snapshot, files)
        environ = {**spark_environ, "S3_BUCKET": test_bucket}
        return main(["authors", "--date", str(snapshot), *options], environ=environ)

    return store_and_convert


def stored(s3, bucket: str, snapshot: date) -> dict[str, datetime]:
    """Names and dates of the objects of the table."""
    prefix = records_prefix("authors", snapshot)
    page = s3.list_objects_v2(Bucket=bucket, Prefix=prefix)
    return {o["Key"].removeprefix(prefix): o["LastModified"] for o in page.get("Contents", [])}


def dump(*lines: str) -> bytes:
    return gzip.compress("".join(line + "\n" for line in lines).encode())


@pytest.mark.integration
def test_dump_becomes_a_complete_table(s3, test_bucket, spark, convert, caplog):
    snapshot = date(1980, 1, 1)
    lines = [author(number) for number in range(100)]

    assert convert(snapshot, dump(*lines, "not a record")) == 0

    names = stored(s3, test_bucket, snapshot)
    assert len([name for name in names if name.endswith(".parquet")]) == 3
    table = spark.read.parquet(f"s3a://{test_bucket}/{records_prefix('authors', snapshot)}")
    assert dict(table.dtypes) == {
        "key": "string",
        "revision": "int",
        "last_modified": "timestamp",
        "json": "string",
    }
    assert {row.key for row in table.collect()} == {f"/authors/OL{n}A" for n in range(100)}
    assert "discarded 1 malformed rows of 101" in caplog.text


@pytest.mark.integration
@pytest.mark.parametrize(
    ("day", "lines", "message"),
    [
        (5, [author(1)] * 98 + ["not a record"] * 2, "discarded 2 rows of 100, more than 1%"),
        (6, [], "the source has no rows"),
    ],
    ids=["too many malformed rows", "empty dump"],
)
def test_a_dump_that_changed_is_not_a_complete_table(
    s3, test_bucket, convert, caplog, day, lines, message
):
    snapshot = date(1980, 1, day)

    # Twice: the second run must not skip the table of the first one.
    for _ in range(2):
        assert convert(snapshot, dump(*lines)) == 1
        assert message in caplog.text
        assert "_SUCCESS" not in stored(s3, test_bucket, snapshot)
        caplog.clear()


@pytest.mark.integration
def test_rows_lost_while_writing_leave_no_complete_table(
    s3, test_bucket, convert, caplog, monkeypatch
):
    snapshot = date(1980, 1, 7)
    write = openlibrary_records.write_records

    def lose_a_row(*args):
        rows, discarded = write(*args)
        return rows + 1, discarded

    monkeypatch.setattr(openlibrary_records, "write_records", lose_a_row)

    assert convert(snapshot, dump(author(1))) == 1
    assert "has 1 rows instead of 2" in caplog.text
    assert "_SUCCESS" not in stored(s3, test_bucket, snapshot)


@pytest.mark.integration
def test_files_are_committed_without_renames(s3, test_bucket, convert):
    snapshot = date(1980, 1, 2)
    assert convert(snapshot, dump(author(1))) == 0

    key = records_prefix("authors", snapshot) + "_SUCCESS"
    success = json.loads(s3.get_object(Bucket=test_bucket, Key=key)["Body"].read())

    # The default committer, the one that renames, leaves an empty _SUCCESS.
    assert success["committer"] == "magic"


@pytest.mark.integration
def test_complete_table_is_written_again_only_with_force(s3, test_bucket, spark, convert):
    snapshot = date(1980, 1, 3)
    assert convert(snapshot, dump(author(1))) == 0
    first = stored(s3, test_bucket, snapshot)

    assert convert(snapshot, dump(author(1), author(2))) == 0
    assert stored(s3, test_bucket, snapshot) == first

    assert convert(snapshot, dump(author(1), author(2)), "--force") == 0
    path = f"s3a://{test_bucket}/{records_prefix('authors', snapshot)}"
    assert spark.read.parquet(path).count() == 2


@pytest.mark.integration
def test_failed_job_leaves_no_table(s3, test_bucket, convert):
    snapshot = date(1980, 1, 4)
    body = dump(*[author(number) for number in range(1000)])

    with pytest.raises((PySparkException, Py4JError)):
        convert(snapshot, body[: len(body) // 2])

    assert not [name for name in stored(s3, test_bucket, snapshot) if name.endswith("parquet")]
    assert "_SUCCESS" not in stored(s3, test_bucket, snapshot)
