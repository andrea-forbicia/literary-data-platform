import gzip
import hashlib
import itertools
import json
import os
from datetime import date, timedelta

import pytest
import requests
import responses

from literary_data_platform.ingestion.download import DownloadError, SourceUnavailableError
from literary_data_platform.ingestion.openlibrary import (
    DUMPS,
    dump_file_name,
    latest_snapshot,
    main,
    parse_min_speed,
    raw_key,
    source_files,
)
from literary_data_platform.ingestion.openlibrary_manifest import main as manifest_main
from literary_data_platform.raw_layer import manifest_key

OPENLIBRARY = "https://openlibrary.example.org"
ARCHIVE = "https://archive.example.org"
LATEST = f"{OPENLIBRARY}/data/ol_dump_authors_latest.txt.gz"
SNAPSHOT = date(2026, 11, 30)
AUTHORS = gzip.compress(b'/type/author\t/authors/OL1A\t1\t2026-01-01T00:00:00\t{"name": "A"}\n')
WORKS = gzip.compress(b'/type/work\t/works/OL1W\t1\t2026-01-01T00:00:00\t{"title": "W"}\n')

_days = itertools.count()


@pytest.fixture
def mocked():
    # Only requests is intercepted: boto3 has its own HTTP client and reaches SeaweedFS.
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        yield rsps


@pytest.fixture
def snapshot() -> date:
    """A different date for every test, because the tests share one bucket."""
    return date(2001, 1, 1) + timedelta(days=next(_days))


@pytest.fixture
def environ(s3, test_bucket, tmp_path) -> dict[str, str]:
    names = ("S3_ENDPOINT_URL", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY")
    return {
        **{name: os.environ[name] for name in names},
        "S3_BUCKET": test_bucket,
        "DATA_DIR": str(tmp_path),
        "OPENLIBRARY_URL": OPENLIBRARY,
        "ARCHIVE_URL": ARCHIVE,
        "HTTP_USER_AGENT": "literary-data-platform/test",
        "OPENLIBRARY_MIN_SPEED_KB": "200",
    }


def file_url(dump: str, snapshot: date) -> str:
    return f"{ARCHIVE}/download/ol_dump_{snapshot}/{dump_file_name(dump, snapshot)}"


def publish(mocked, snapshot: date, dumps: dict[str, bytes]) -> None:
    """Make the fake archive.org serve ``dumps`` as the files of ``snapshot``."""
    files = [
        {
            "name": dump_file_name(dump, snapshot),
            "size": str(len(body)),
            "sha1": hashlib.sha1(body).hexdigest(),
            "mtime": "1796296087",
        }
        for dump, body in dumps.items()
    ]
    files.append({"name": f"ol_dump_{snapshot}_files.xml", "md5": "0"})  # no size, no SHA-1
    mocked.upsert(responses.GET, f"{ARCHIVE}/metadata/ol_dump_{snapshot}", json={"files": files})
    for dump, body in dumps.items():
        mocked.upsert(responses.GET, file_url(dump, snapshot), body=body)


def requested(mocked) -> list[str]:
    return [call.request.url for call in mocked.calls]


def test_raw_key_has_source_and_snapshot():
    assert raw_key("reading-log", SNAPSHOT) == (
        "raw/openlibrary/2026-11-30/ol_dump_reading-log_2026-11-30.txt.gz"
    )


def test_latest_snapshot_is_the_date_in_the_redirect(mocked):
    mocked.get(LATEST, status=302, headers={"Location": file_url("authors", SNAPSHOT)})

    with requests.Session() as session:
        assert latest_snapshot(session, OPENLIBRARY + "/") == SNAPSHOT

    assert len(mocked.calls) == 1  # the redirect is read, not followed


def test_latest_without_a_dated_redirect_is_an_error(mocked):
    mocked.get(LATEST, status=302, headers={"Location": f"{OPENLIBRARY}/maintenance"})

    with requests.Session() as session, pytest.raises(DownloadError, match="maintenance"):
        latest_snapshot(session, OPENLIBRARY)


def test_source_down_is_an_error(mocked):
    mocked.get(LATEST, status=503)

    with requests.Session() as session, pytest.raises(SourceUnavailableError, match="503"):
        latest_snapshot(session, OPENLIBRARY)


def test_unknown_snapshot_has_no_files(mocked):
    mocked.get(f"{ARCHIVE}/metadata/ol_dump_{SNAPSHOT}", json={})

    with requests.Session() as session:
        assert source_files(session, ARCHIVE, SNAPSHOT) == {}


def test_an_answer_that_is_not_json_is_a_clear_error(mocked):
    mocked.get(f"{ARCHIVE}/metadata/ol_dump_{SNAPSHOT}", body="<html>Maintenance</html>")

    with requests.Session() as session, pytest.raises(DownloadError, match="not JSON"):
        source_files(session, ARCHIVE, SNAPSHOT)


def test_unknown_dump_name_is_refused(capsys):
    with pytest.raises(SystemExit):
        main(["autors"], environ={})

    assert "autors" in capsys.readouterr().err


def test_min_speed_is_in_kilobytes():
    assert parse_min_speed("200").bytes_per_second == 200_000


@pytest.mark.parametrize("value", ["-1", "nan", "inf", "fast"])
def test_invalid_min_speed_is_an_error(value):
    with pytest.raises(ValueError):
        parse_min_speed(value)


def test_missing_setting_is_an_error(tmp_path):
    assert main([], environ={"DATA_DIR": str(tmp_path)}) == 1


@pytest.mark.integration
def test_loads_the_latest_dumps_and_deletes_the_local_copies(
    s3, test_bucket, environ, mocked, snapshot, tmp_path
):
    mocked.get(LATEST, status=302, headers={"Location": file_url("authors", snapshot)})
    publish(mocked, snapshot, {"authors": AUTHORS, "works": WORKS})

    assert main([], environ=environ) == 0

    for dump, body in (("authors", AUTHORS), ("works", WORKS)):
        stored = s3.get_object(Bucket=test_bucket, Key=raw_key(dump, snapshot))
        assert stored["Body"].read() == body
        assert stored["Metadata"] == {
            "sha256": hashlib.sha256(body).hexdigest(),
            "source-sha1": hashlib.sha1(body).hexdigest(),
            "source-url": file_url(dump, snapshot),
        }
    assert list((tmp_path / "downloads").rglob("*.gz")) == []


@pytest.mark.integration
def test_second_run_downloads_nothing(environ, mocked, snapshot):
    publish(mocked, snapshot, {"authors": AUTHORS})
    argv = ["authors", "--date", str(snapshot)]

    assert main(argv, environ=environ) == 0
    assert main(argv, environ=environ) == 0

    assert requested(mocked).count(file_url("authors", snapshot)) == 1


@pytest.mark.integration
def test_file_published_again_is_an_error_and_raw_is_unchanged(
    s3, test_bucket, environ, mocked, snapshot, caplog
):
    argv = ["authors", "--date", str(snapshot)]
    publish(mocked, snapshot, {"authors": AUTHORS})
    assert main(argv, environ=environ) == 0

    publish(mocked, snapshot, {"authors": WORKS})
    assert main(argv, environ=environ) == 1

    assert "the source now publishes" in caplog.text
    stored = s3.get_object(Bucket=test_bucket, Key=raw_key("authors", snapshot))
    assert stored["Body"].read() == AUTHORS


@pytest.mark.integration
def test_missing_dump_stops_before_any_download(environ, mocked, snapshot, caplog):
    publish(mocked, snapshot, {"authors": AUTHORS})

    assert main(["authors", "works", "--date", str(snapshot)], environ=environ) == 1

    assert dump_file_name("works", snapshot) in caplog.text
    assert file_url("authors", snapshot) not in requested(mocked)


@pytest.mark.integration
def test_corrupted_download_never_reaches_raw(s3, test_bucket, environ, mocked, snapshot):
    publish(mocked, snapshot, {"authors": AUTHORS})
    mocked.replace(responses.GET, file_url("authors", snapshot), body=b"not the dump")

    assert main(["authors", "--date", str(snapshot)], environ=environ) == 1

    prefix = f"raw/openlibrary/{snapshot}/"
    assert "Contents" not in s3.list_objects_v2(Bucket=test_bucket, Prefix=prefix)


# Manifest (step 2.4)

ALL_DUMPS = {dump: gzip.compress(dump.encode()) for dump in DUMPS}


def load_and_close(environ, snapshot: date, dumps=DUMPS) -> int:
    """Load the dumps, then write the manifest; returns the exit code of the manifest."""
    assert main([*dumps, "--date", str(snapshot)], environ=environ) == 0
    return manifest_main(["--date", str(snapshot)], environ=environ)


def manifest_exists(s3, bucket: str, snapshot: date) -> bool:
    return "Contents" in s3.list_objects_v2(
        Bucket=bucket, Prefix=manifest_key("openlibrary", snapshot)
    )


@pytest.mark.integration
def test_manifest_describes_every_dump(s3, test_bucket, environ, mocked, snapshot):
    publish(mocked, snapshot, ALL_DUMPS)

    assert load_and_close(environ, snapshot) == 0

    stored = s3.get_object(Bucket=test_bucket, Key=manifest_key("openlibrary", snapshot))
    manifest = json.loads(stored["Body"].read())
    assert manifest["source"] == "openlibrary"
    assert manifest["snapshot"] == str(snapshot)
    assert [file["name"] for file in manifest["files"]] == [
        dump_file_name(dump, snapshot) for dump in DUMPS
    ]
    ratings = manifest["files"][DUMPS.index("ratings")]
    assert ratings.pop("stored_at").endswith("Z")
    assert ratings == {
        "name": dump_file_name("ratings", snapshot),
        "size_bytes": len(ALL_DUMPS["ratings"]),
        "sha256": hashlib.sha256(ALL_DUMPS["ratings"]).hexdigest(),
        "source_sha1": hashlib.sha1(ALL_DUMPS["ratings"]).hexdigest(),
        "source_url": file_url("ratings", snapshot),
        "source_last_modified": "2026-12-03T11:08:07Z",
    }


@pytest.mark.integration
def test_incomplete_snapshot_gets_no_manifest(s3, test_bucket, environ, mocked, snapshot, caplog):
    publish(mocked, snapshot, ALL_DUMPS)

    assert load_and_close(environ, snapshot, ("authors", "works", "ratings")) == 1

    assert "missing: editions, reading-log" in caplog.text
    assert not manifest_exists(s3, test_bucket, snapshot)


@pytest.mark.integration
def test_second_manifest_run_changes_nothing(s3, test_bucket, environ, mocked, snapshot):
    publish(mocked, snapshot, ALL_DUMPS)
    assert load_and_close(environ, snapshot) == 0
    first = s3.head_object(Bucket=test_bucket, Key=manifest_key("openlibrary", snapshot))

    assert manifest_main(["--date", str(snapshot)], environ=environ) == 0

    second = s3.head_object(Bucket=test_bucket, Key=manifest_key("openlibrary", snapshot))
    assert (second["ETag"], second["LastModified"]) == (first["ETag"], first["LastModified"])


@pytest.mark.integration
def test_no_manifest_if_the_source_changed_a_dump(
    s3, test_bucket, environ, mocked, snapshot, caplog
):
    publish(mocked, snapshot, ALL_DUMPS)
    assert main([*DUMPS, "--date", str(snapshot)], environ=environ) == 0
    publish(mocked, snapshot, {**ALL_DUMPS, "works": WORKS})

    assert manifest_main(["--date", str(snapshot)], environ=environ) == 1

    assert "the source publishes" in caplog.text
    assert not manifest_exists(s3, test_bucket, snapshot)
