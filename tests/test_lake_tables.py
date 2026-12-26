import pytest

from literary_data_platform.transform.lake_tables import (
    RejectedTableError,
    check_discarded,
    checked_table,
    is_complete,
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
