import gzip
import hashlib
import logging
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
import requests
import responses

from literary_data_platform.ingestion import gutenberg
from literary_data_platform.ingestion.gutenberg import (
    SnapshotDateError,
    catalog_key,
    catalog_path,
    catalog_url,
    download_catalog,
    main,
    utc_today,
)
from literary_data_platform.raw_layer import file_names

MIRROR = "https://mirror.example.org"
URL = f"{MIRROR}/cache/epub/feeds/pg_catalog.csv.gz"
# Two real-looking rows, one with a line break inside a quoted title.
CSV = (
    "Text#,Type,Issued,Title,Language,Authors,Subjects,LoCC,Bookshelves\n"
    '2,Text,1972-12-01,"The United States Bill of Rights\nThe Ten Original Amendments",'
    "en,United States,Civil rights,JK; KF,Politics\n"
)
BODY = gzip.compress(CSV.encode())
SNAPSHOT = date(2026, 11, 27)
NEXT_WEEK = date(2026, 12, 4)


def today_is(day: date):
    """A clock for main() that always returns ``day``."""
    return lambda: day


@pytest.fixture
def mocked():
    with responses.RequestsMock() as rsps:
        yield rsps


def env(tmp_path) -> dict[str, str]:
    return {
        "DATA_DIR": str(tmp_path),
        "GUTENBERG_MIRROR_URL": MIRROR,
        "HTTP_USER_AGENT": "literary-data-platform/test",
    }


@pytest.mark.parametrize("mirror", [MIRROR, MIRROR + "/"])
def test_catalog_url_with_or_without_trailing_slash(mirror):
    assert catalog_url(mirror) == URL


def test_catalogue_is_partitioned_by_source_and_date(tmp_path):
    assert catalog_key(SNAPSHOT) == "raw/gutenberg/2026-11-27/pg_catalog.csv.gz"
    assert catalog_path(tmp_path, SNAPSHOT) == (
        tmp_path / "downloads" / "gutenberg" / "2026-11-27" / "pg_catalog.csv.gz"
    )


def test_catalogue_is_stored_as_it_arrives(mocked, tmp_path):
    mocked.get(URL, body=BODY)

    with requests.Session() as session:
        result = download_catalog(session, MIRROR, tmp_path, SNAPSHOT, today=SNAPSHOT)

    # Still compressed and byte for byte identical: the raw layer does not transform.
    assert result.path.read_bytes() == BODY
    assert gzip.decompress(result.path.read_bytes()).decode() == CSV


def test_same_date_is_skipped_and_new_date_downloads_again(mocked, tmp_path):
    mocked.get(URL, body=BODY)
    with requests.Session() as session:
        download_catalog(session, MIRROR, tmp_path, SNAPSHOT, today=SNAPSHOT)
        again = download_catalog(session, MIRROR, tmp_path, SNAPSHOT, today=SNAPSHOT)
        next_week = download_catalog(session, MIRROR, tmp_path, NEXT_WEEK, today=NEXT_WEEK)

    assert again.downloaded is False
    assert next_week.downloaded is True
    assert len(mocked.calls) == 2  # one request per snapshot date
    assert next_week.sha256 == again.sha256  # unchanged catalogue: identical copies (D12)


@pytest.mark.integration
def test_main_stores_the_catalogue_and_deletes_the_local_copy(
    s3, gutenberg_bucket, s3_environ, mocked, tmp_path
):
    mocked.get(URL, body=BODY, headers={"Last-Modified": "Sun, 08 Nov 2026 03:04:05 GMT"})

    exit_code = main(["--date", "2026-11-27"], env(tmp_path) | s3_environ, today_is(SNAPSHOT))

    assert exit_code == 0
    stored = s3.get_object(Bucket=gutenberg_bucket, Key=catalog_key(SNAPSHOT))
    assert stored["Body"].read() == BODY
    assert stored["Metadata"] == {
        "sha256": hashlib.sha256(BODY).hexdigest(),
        "source-url": URL,
        "source-last-modified": "2026-11-08T03:04:05Z",
    }
    assert not catalog_path(tmp_path, SNAPSHOT).exists()
    assert mocked.calls[0].request.headers["User-Agent"] == "literary-data-platform/test"


def test_main_fails_cleanly_when_a_setting_is_missing(mocked, tmp_path, caplog):
    settings = env(tmp_path)
    del settings["GUTENBERG_MIRROR_URL"]

    with caplog.at_level(logging.ERROR):
        exit_code = main(["--date", "2026-11-27"], settings, today_is(SNAPSHOT))

    assert exit_code == 1
    assert "GUTENBERG_MIRROR_URL" in caplog.text
    assert len(mocked.calls) == 0


def test_main_fails_cleanly_when_data_dir_is_relative(mocked, tmp_path, caplog):
    settings = env(tmp_path) | {"DATA_DIR": "data"}

    with caplog.at_level(logging.ERROR):
        exit_code = main([], settings, today_is(SNAPSHOT))

    assert exit_code == 1
    assert "absolute" in caplog.text
    assert len(mocked.calls) == 0


@pytest.mark.integration
def test_main_fails_cleanly_when_the_source_is_unavailable(
    s3, gutenberg_bucket, s3_environ, mocked, tmp_path, caplog
):
    # The main site's answer during maintenance: retrying would mean waiting 6 hours.
    mocked.get(URL, status=503, headers={"Retry-After": "21600"})

    with caplog.at_level(logging.ERROR):
        exit_code = main(["--date", "2026-11-27"], env(tmp_path) | s3_environ, today_is(SNAPSHOT))

    assert exit_code == 1
    assert "21600" in caplog.text
    assert file_names(s3, gutenberg_bucket, "gutenberg", SNAPSHOT) == set()


def test_main_rejects_an_invalid_date(tmp_path):
    with pytest.raises(SystemExit) as excinfo:
        main(["--date", "27/11/2026"], env(tmp_path))

    assert excinfo.value.code == 2  # argparse usage error


@pytest.mark.integration
def test_main_uses_today_and_a_second_run_asks_nothing(
    s3, gutenberg_bucket, s3_environ, mocked, tmp_path
):
    # What `make gutenberg-catalog` runs: no --date.
    mocked.get(URL, body=BODY)
    environ = env(tmp_path) | s3_environ

    assert main([], environ, today_is(SNAPSHOT)) == 0
    assert main([], environ, today_is(SNAPSHOT)) == 0

    assert file_names(s3, gutenberg_bucket, "gutenberg", SNAPSHOT) == {"pg_catalog.csv.gz"}
    assert len(mocked.calls) == 1


@pytest.mark.integration
def test_main_uploads_a_past_file_that_is_waiting_on_the_disk(
    s3, gutenberg_bucket, s3_environ, mocked, tmp_path
):
    # The upload of an earlier day failed: the file exists, only the mirror has moved on.
    waiting = catalog_path(tmp_path, SNAPSHOT)
    waiting.parent.mkdir(parents=True)
    waiting.write_bytes(BODY)

    exit_code = main(["--date", "2026-11-27"], env(tmp_path) | s3_environ, today_is(NEXT_WEEK))

    assert exit_code == 0
    stored = s3.get_object(Bucket=gutenberg_bucket, Key=catalog_key(SNAPSHOT))
    assert stored["Body"].read() == BODY
    assert len(mocked.calls) == 0


@pytest.mark.parametrize("snapshot", [date(2026, 11, 1), date(2026, 12, 25)])
def test_date_other_than_today_without_a_file_is_refused(mocked, tmp_path, snapshot):
    # The mirror only has today's catalogue: storing it under another date would
    # create a snapshot that never existed (a past backfill or a typo in the future).
    with requests.Session() as session, pytest.raises(SnapshotDateError, match="backfill"):
        download_catalog(session, MIRROR, tmp_path, snapshot, today=SNAPSHOT)

    assert len(mocked.calls) == 0
    assert not (tmp_path / "downloads").exists()


def test_past_date_with_a_stored_file_is_a_skip(mocked, tmp_path):
    # Re-running an old date (for example an Airflow retry) must be a harmless no-op.
    old = catalog_path(tmp_path, SNAPSHOT)
    old.parent.mkdir(parents=True)
    old.write_bytes(BODY)

    with requests.Session() as session:
        result = download_catalog(session, MIRROR, tmp_path, SNAPSHOT, today=NEXT_WEEK)

    assert result.downloaded is False
    assert len(mocked.calls) == 0


@pytest.mark.integration
def test_main_reports_a_refused_date_without_traceback(s3_environ, mocked, tmp_path, caplog):
    with caplog.at_level(logging.ERROR):
        exit_code = main(["--date", "2026-11-01"], env(tmp_path) | s3_environ, today_is(SNAPSHOT))

    assert exit_code == 1
    assert "2026-11-01" in caplog.text
    assert len(mocked.calls) == 0


def test_utc_today_is_not_the_local_date(monkeypatch):
    # 23:30 UTC on 27 November is already 00:30 on 28 November in Italy. The raw
    # folder must follow UTC, wherever the code runs.
    instant = datetime(2026, 11, 27, 23, 30, tzinfo=UTC)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            local = instant.astimezone(ZoneInfo("Europe/Rome"))
            return instant.astimezone(tz) if tz else local.replace(tzinfo=None)

    monkeypatch.setattr(gutenberg, "datetime", FrozenDatetime)

    assert utc_today() == date(2026, 11, 27)
