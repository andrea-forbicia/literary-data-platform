import gzip
import json
import os
from datetime import date, timedelta

import pytest

from literary_data_platform.ingestion.openlibrary import DUMPS, raw_key
from literary_data_platform.quality.openlibrary_schema import SCHEMAS, find_problems, main
from literary_data_platform.raw_layer import write_manifest

WORK = {"title": "Emma", "authors": [{"author": {"key": "/authors/OL1A"}}]}
EDITION = {
    "title": "Emma",
    "works": [{"key": "/works/OL1W"}],
    "authors": [{"key": "/authors/OL1A"}],
    "publish_date": "November 21, 1998",
    "languages": [{"key": "/languages/eng"}],
    "isbn_10": ["0141439580"],
    "isbn_13": ["9780141439587"],
}


def record(kind: str, key: str, content: dict) -> bytes:
    return f"/type/{kind}\t{key}\t3\t2026-01-01T00:00:00.1\t{json.dumps(content)}\n".encode()


ROWS = {
    "authors": record("author", "/authors/OL1A", {"name": "Jane Austen"}),
    "works": record("work", "/works/OL1W", WORK),
    "editions": record("edition", "/books/OL1M", EDITION),
    "ratings": b"/works/OL1W\t\\N\t5\t2018-06-20\n",
    "reading-log": b"/works/OL1W\t/books/OL1M\tWant to Read\t2026-01-08\n",
}


def test_every_dump_has_a_schema():
    assert set(SCHEMAS) == set(DUMPS)


@pytest.mark.parametrize("dump", DUMPS)
def test_expected_rows_have_no_problems(dump):
    assert find_problems([ROWS[dump]] * 100, SCHEMAS[dump]) == []


def test_added_column_is_a_problem():
    row = ROWS["works"].replace(b"\t3\t", b"\t3\tnew\t")

    (problem, *_) = find_problems([row] * 100, SCHEMAS["works"])

    assert problem.startswith("5 columns: 100 of 100 rows do not match")
    assert "6 columns" in problem


def test_swapped_columns_are_a_problem():
    # Still four columns: only the patterns can tell.
    row = b"/works/OL1W\t\\N\t2018-06-20\t5\n"

    problems = find_problems([row] * 100, SCHEMAS["ratings"])

    assert [problem.split(":")[0] for problem in problems] == ["column rating", "column date"]


def test_renamed_field_is_a_problem():
    content = {"name_of_work" if k == "title" else k: v for k, v in WORK.items()}

    problems = find_problems([record("work", "/works/OL1W", content)] * 100, SCHEMAS["works"])

    assert problems == ["JSON field 'title' (str): found in 0 of 100 rows"]


def test_field_with_another_type_is_a_problem():
    row = record("edition", "/books/OL1M", {**EDITION, "isbn_13": "9780141439587"})

    problems = find_problems([row] * 100, SCHEMAS["editions"])

    assert problems == ["JSON field 'isbn_13' (list): found in 0 of 100 rows"]


def test_new_field_and_missing_optional_field_are_not_problems():
    with_new = record("edition", "/books/OL1M", {**EDITION, "mood": "happy"})
    without_isbn = record("edition", "/books/OL2M", {**EDITION, "isbn_10": None})

    assert find_problems([with_new, without_isbn] * 50, SCHEMAS["editions"]) == []


@pytest.mark.parametrize(
    "bad_row",
    [
        b"/type/work\t/works/OL1W\n",
        b"/type/work\t/works/OL1W\t3\t2026-01-01T00:00:00\t{not json}\n",
        ROWS["works"].replace(b"/works/OL1W", b"/works/\xff"),
    ],
)
def test_few_bad_rows_are_tolerated_and_many_are_not(bad_row):
    good = ROWS["works"]

    assert find_problems([good] * 99 + [bad_row], SCHEMAS["works"]) == []
    assert len(find_problems([good] * 98 + [bad_row] * 2, SCHEMAS["works"])) == 1


def test_file_without_rows_is_a_problem():
    assert find_problems([], SCHEMAS["works"]) == ["the file has no rows"]


# On the object storage. The dates are far from the ones of test_openlibrary.py.


@pytest.fixture
def check(s3, test_bucket):
    """Function that stores the dumps of a snapshot and runs the command on it."""
    names = ("S3_ENDPOINT_URL", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY")
    environ = {**{name: os.environ[name] for name in names}, "S3_BUCKET": test_bucket}

    def store_and_check(snapshot: date, changes: dict[str, bytes], manifest: bool = True) -> int:
        bodies = {dump: gzip.compress(row * 100) for dump, row in ROWS.items()} | changes
        for dump, body in bodies.items():
            s3.put_object(Bucket=test_bucket, Key=raw_key(dump, snapshot), Body=body)
        if manifest:
            write_manifest(s3, test_bucket, "openlibrary", snapshot, [])
        return main(["--date", str(snapshot)], environ=environ)

    return store_and_check


FIRST = date(1990, 1, 1)


@pytest.mark.integration
def test_command_accepts_the_expected_structure(check):
    assert check(FIRST, {}) == 0


@pytest.mark.integration
def test_command_names_every_changed_dump(check, caplog):
    changes = {"works": gzip.compress(b"a\tb\n" * 100), "ratings": b"not gzip"}

    assert check(FIRST + timedelta(days=1), changes) == 1

    assert "has changed structure: works, ratings" in caplog.text


@pytest.mark.integration
def test_command_refuses_a_snapshot_without_manifest(check, caplog):
    assert check(FIRST + timedelta(days=2), {}, manifest=False) == 1

    assert "run make openlibrary-manifest" in caplog.text
