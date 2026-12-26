import pytest

from literary_data_platform.transform.lake_tables import (
    MissingTableError,
    RejectedTableError,
    check_discarded,
    checked_table,
    is_complete,
    parse_arguments,
    start_build,
)


@pytest.fixture
def table(s3, test_bucket):
    """Prefix of a table with ``_SUCCESS``."""
    s3.put_object(Bucket=test_bucket, Key="lake-tables/works/_SUCCESS", Body=b"")
    return "lake-tables/works/"


def test_one_discarded_row_in_a_hundred_is_accepted():
    check_discarded("works", 1, 100)


@pytest.mark.parametrize(("discarded", "rows"), [(2, 100), (100, 100), (0, 0)])
def test_too_many_discarded_rows_or_none_at_all_are_an_error(discarded, rows):
    with pytest.raises(RejectedTableError):
        check_discarded("works", discarded, rows)


@pytest.mark.integration
def test_a_table_that_passes_its_checks_stays_complete(s3, test_bucket, table):
    with checked_table(s3, test_bucket, table):
        pass

    assert is_complete(s3, test_bucket, table)


@pytest.mark.integration
@pytest.mark.parametrize("error", [RejectedTableError, KeyboardInterrupt])
def test_a_table_that_fails_its_checks_is_not_complete(s3, test_bucket, table, error):
    with pytest.raises(error), checked_table(s3, test_bucket, table):
        raise error

    assert not is_complete(s3, test_bucket, table)


def test_tables_are_built_in_the_order_they_need_each_other():
    args = parse_arguments(["editions", "works", "editions"], "", ("works", "authors", "editions"))

    assert args.names == ["works", "editions"]


@pytest.fixture
def store(s3, test_bucket):
    """Function that marks tables as complete, by the last part of their prefix."""

    def mark(*names: str) -> None:
        for name in names:
            s3.put_object(Bucket=test_bucket, Key=f"start-build/{name}/_SUCCESS", Body=b"")

    yield mark
    for item in s3.list_objects_v2(Bucket=test_bucket, Prefix="start-build/").get("Contents", []):
        s3.delete_object(Bucket=test_bucket, Key=item["Key"])


TABLES = {"works": "start-build/works/", "stats": "start-build/stats/"}
INPUTS = {"works": ["start-build/staging/"], "stats": ["start-build/works/"]}


def complete(s3, bucket: str) -> set[str]:
    return {name for name, prefix in TABLES.items() if is_complete(s3, bucket, prefix)}


@pytest.mark.integration
def test_complete_tables_are_skipped_without_force(s3, test_bucket, store):
    store("works")

    assert start_build(s3, test_bucket, TABLES, INPUTS, force=False) == ["stats"]
    assert complete(s3, test_bucket) == {"works"}


@pytest.mark.integration
def test_a_forced_run_that_stops_halfway_is_finished_by_the_next_one(s3, test_bucket, store):
    store("staging", "works", "stats")
    assert start_build(s3, test_bucket, TABLES, INPUTS, force=True) == ["works", "stats"]
    # Before the first table is written, none of the old ones is complete any more.
    assert complete(s3, test_bucket) == set()

    store("works")  # written, and then the run stops

    assert start_build(s3, test_bucket, TABLES, INPUTS, force=False) == ["stats"]


@pytest.mark.integration
def test_a_missing_input_stops_a_forced_run_before_any_change(s3, test_bucket, store):
    store("works", "stats")

    with pytest.raises(MissingTableError, match="start-build/staging/"):
        start_build(s3, test_bucket, TABLES, INPUTS, force=True)
    assert complete(s3, test_bucket) == {"works", "stats"}
