import errno
import fcntl
import gzip
import hashlib
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest
import requests
import responses
from responses.matchers import header_matcher
from responses.registries import OrderedRegistry

from literary_data_platform.ingestion import download
from literary_data_platform.ingestion.download import (
    ChecksumMismatchError,
    DownloadError,
    MinSpeed,
    NotFoundError,
    RetryPolicy,
    SourceUnavailableError,
    download_file,
    parse_retry_after,
)

URL = "https://mirror.example.org/files/book.txt"
BODY = b"It is a truth universally acknowledged...\n" * 100
POLICY = RetryPolicy(max_attempts=3, backoff_initial=2.0, backoff_max=60.0, max_retry_after=30.0)


@pytest.fixture
def mocked():
    """Intercept HTTP calls made by requests. Responses are served in registration
    order, and the test fails if a registered response is never requested."""
    with responses.RequestsMock(registry=OrderedRegistry) as rsps:
        yield rsps


@pytest.fixture
def waits() -> list[float]:
    """Records the waits between attempts instead of really sleeping."""
    return []


def fetch(dest: Path, waits: list[float]):
    with requests.Session() as session:
        return download_file(session, URL, dest, retry=POLICY, sleep=waits.append)


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_downloads_file_with_size_and_checksum(mocked, waits, tmp_path):
    mocked.get(URL, body=BODY)
    dest = tmp_path / "raw" / "book.txt"

    result = fetch(dest, waits)

    assert dest.read_bytes() == BODY
    assert result.downloaded is True
    assert result.size_bytes == len(BODY)
    assert result.sha256 == hashlib.sha256(BODY).hexdigest()
    assert not (tmp_path / "raw" / "book.txt.part").exists()
    assert waits == []


def test_second_run_skips_existing_file(mocked, waits, tmp_path):
    mocked.get(URL, body=BODY)
    dest = tmp_path / "book.txt"
    first = fetch(dest, waits)

    second = fetch(dest, waits)

    assert len(mocked.calls) == 1  # no second request
    assert second.downloaded is False
    assert second.sha256 == first.sha256


def test_leftover_part_file_is_overwritten(mocked, waits, tmp_path):
    (tmp_path / "book.txt.part").write_bytes(b"half a file from a crashed run")
    mocked.get(URL, body=BODY)

    fetch(tmp_path / "book.txt", waits)

    assert (tmp_path / "book.txt").read_bytes() == BODY
    assert not (tmp_path / "book.txt.part").exists()


def test_retries_server_errors_with_exponential_backoff(mocked, waits, tmp_path):
    mocked.get(URL, status=503)
    mocked.get(URL, status=502)
    mocked.get(URL, body=BODY)

    result = fetch(tmp_path / "book.txt", waits)

    assert result.downloaded is True
    assert waits == [2.0, 4.0]


def test_honours_retry_after_when_longer_than_backoff(mocked, waits, tmp_path):
    mocked.get(URL, status=429, headers={"Retry-After": "7"})
    mocked.get(URL, body=BODY)

    fetch(tmp_path / "book.txt", waits)

    assert waits == [7.0]


def test_gives_up_at_once_when_retry_after_is_above_limit(mocked, waits, tmp_path):
    mocked.get(URL, status=503, headers={"Retry-After": "3600"})

    with pytest.raises(SourceUnavailableError, match="3600"):
        fetch(tmp_path / "book.txt", waits)

    assert waits == []
    assert names(tmp_path) == ["book.txt.lock"]


def test_gives_up_after_max_attempts(mocked, waits, tmp_path):
    for _ in range(POLICY.max_attempts):
        mocked.get(URL, status=500)

    with pytest.raises(SourceUnavailableError, match="3 attempts"):
        fetch(tmp_path / "book.txt", waits)

    assert len(mocked.calls) == POLICY.max_attempts
    assert waits == [2.0, 4.0]
    assert names(tmp_path) == ["book.txt.lock"]


def test_does_not_retry_not_found(mocked, waits, tmp_path):
    mocked.get(URL, status=404)

    with pytest.raises(NotFoundError, match="404") as excinfo:
        fetch(tmp_path / "book.txt", waits)

    assert not isinstance(excinfo.value, SourceUnavailableError)
    assert len(mocked.calls) == 1
    assert names(tmp_path) == ["book.txt.lock"]


def test_other_permanent_errors_are_not_not_found(mocked, waits, tmp_path):
    # Only a 404 means "this file does not exist": a 403 must not look like one,
    # or a caller trying other file names would hide a real problem.
    mocked.get(URL, status=403)

    with pytest.raises(DownloadError, match="403") as excinfo:
        fetch(tmp_path / "book.txt", waits)

    assert not isinstance(excinfo.value, NotFoundError)
    assert len(mocked.calls) == 1


def test_retries_connection_error(mocked, waits, tmp_path):
    mocked.get(URL, body=requests.ConnectionError("connection reset"))
    mocked.get(URL, body=BODY)

    result = fetch(tmp_path / "book.txt", waits)

    assert result.downloaded is True
    assert waits == [2.0]


def test_retries_body_shorter_than_content_length(mocked, waits, tmp_path):
    # The connection "drops" after a few bytes: fewer bytes than announced arrive.
    mocked.get(URL, body=BODY[:10], headers={"Content-Length": str(len(BODY))})
    mocked.get(URL, body=BODY)

    result = fetch(tmp_path / "book.txt", waits)

    assert (tmp_path / "book.txt").read_bytes() == BODY
    assert result.size_bytes == len(BODY)
    assert waits == [2.0]


def test_backoff_doubles_and_is_capped():
    policy = RetryPolicy(backoff_initial=2.0, backoff_max=10.0)

    assert [policy.backoff(n) for n in range(1, 6)] == [2.0, 4.0, 8.0, 10.0, 10.0]


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, None),
        ("120", 120.0),
        (" 5 ", 5.0),
        ("Tue, 17 Nov 2026 10:01:00 GMT", 60.0),
        ("Tue, 17 Nov 2026 09:00:00 GMT", 0.0),  # date in the past: no wait
        ("soon", None),
        ("²", None),  # a digit for str.isdigit, but not a number for float()
    ],
)
def test_parse_retry_after(header, expected):
    now = datetime(2026, 11, 17, 10, 0, 0, tzinfo=UTC)

    assert parse_retry_after(header, now=now) == expected


def test_retries_timeout(mocked, waits, tmp_path):
    mocked.get(URL, body=requests.Timeout("read timed out"))
    mocked.get(URL, body=BODY)

    result = fetch(tmp_path / "book.txt", waits)

    assert result.downloaded is True
    assert waits == [2.0]


def test_unparseable_retry_after_falls_back_to_backoff(mocked, waits, tmp_path):
    mocked.get(URL, status=503, headers={"Retry-After": "later"})
    mocked.get(URL, body=BODY)

    fetch(tmp_path / "book.txt", waits)

    assert waits == [2.0]


def test_gzip_transfer_is_decompressed_and_not_size_checked(mocked, waits, tmp_path):
    # Content-Length is the compressed size: comparing it with the decompressed bytes
    # written to disk would wrongly report an incomplete body.
    compressed = gzip.compress(BODY)
    mocked.get(
        URL,
        body=compressed,
        headers={"Content-Encoding": "gzip", "Content-Length": str(len(compressed))},
    )

    result = fetch(tmp_path / "book.txt", waits)

    assert (tmp_path / "book.txt").read_bytes() == BODY
    assert result.size_bytes == len(BODY)
    assert waits == []


def test_interrupt_halfway_through_body_removes_part_file(mocked, waits, tmp_path, monkeypatch):
    # Simulate Ctrl+C after the first chunk has been written to the .part file.
    class InterruptingHash:
        def update(self, chunk: bytes) -> None:
            assert (tmp_path / "book.txt.part").stat().st_size > 0
            raise KeyboardInterrupt

    monkeypatch.setattr(download.hashlib, "sha256", InterruptingHash)
    mocked.get(URL, body=BODY)

    with pytest.raises(KeyboardInterrupt):
        fetch(tmp_path / "book.txt", waits)

    assert names(tmp_path) == ["book.txt.lock"]
    assert waits == []


def test_waits_for_concurrent_download_and_then_skips(mocked, waits, tmp_path):
    # Another process is downloading the same file: it holds the lock.
    dest = tmp_path / "book.txt"
    lock = (tmp_path / "book.txt.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX)
    results = []
    worker = threading.Thread(target=lambda: results.append(fetch(dest, waits)))

    worker.start()
    worker.join(timeout=0.5)
    assert worker.is_alive()  # blocked on the lock, not downloading

    # The other process finishes its download and releases the lock.
    dest.write_bytes(BODY)
    lock.close()
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert results[0].downloaded is False
    assert results[0].sha256 == hashlib.sha256(BODY).hexdigest()
    assert len(mocked.calls) == 0  # no second request to the source


def test_existing_file_is_skipped_without_creating_lock(mocked, waits, tmp_path):
    (tmp_path / "book.txt").write_bytes(BODY)

    fetch(tmp_path / "book.txt", waits)

    assert names(tmp_path) == ["book.txt"]


def test_file_deleted_by_another_run_while_skipping_is_a_clear_error(waits, tmp_path, monkeypatch):
    dest = tmp_path / "book.txt"
    dest.write_bytes(BODY)
    digests = download._file_digests

    def deleted_just_before(path, chunk_size):
        path.unlink()
        return digests(path, chunk_size)

    monkeypatch.setattr(download, "_file_digests", deleted_just_before)

    with pytest.raises(DownloadError, match="deleted by another run"):
        fetch(dest, waits)


def full_disk(*args):
    raise OSError(errno.ENOSPC, "No space left on device")


def test_full_disk_is_a_clear_error_and_is_not_retried(mocked, waits, tmp_path, monkeypatch):
    monkeypatch.setattr(download.os, "fsync", full_disk)
    mocked.get(URL, body=BODY)

    with pytest.raises(DownloadError, match="No space left"):
        fetch(tmp_path / "book.txt", waits)

    assert names(tmp_path) == ["book.txt.lock"]
    assert waits == []


# --- Checksum of the source and resumed downloads ---

SHA1 = hashlib.sha1(BODY).hexdigest()
ETAG = '"version-1"'
HALF = 1000


def fetch_resumable(dest: Path, waits: list[float], expected_sha1: str = SHA1):
    # A small chunk size, so that the bytes before a dropped connection reach the disk.
    with requests.Session() as session:
        return download_file(
            session,
            URL,
            dest,
            retry=POLICY,
            sleep=waits.append,
            chunk_size=100,
            expected_sha1=expected_sha1,
            resume=True,
        )


def leave_half_file(folder: Path) -> None:
    """The files left by a run killed after HALF bytes."""
    (folder / "book.txt.part").write_bytes(BODY[:HALF])
    (folder / "book.txt.part.etag").write_text(ETAG)


def add_dropped_response(mocked) -> None:
    """A response that announces the whole file and drops after HALF bytes."""
    mocked.get(URL, body=BODY[:HALF], headers={"Content-Length": str(len(BODY)), "ETag": ETAG})


def add_rest_of_file(mocked) -> None:
    """The missing bytes, served only if the request asks exactly for them."""
    mocked.get(
        URL,
        status=206,
        body=BODY[HALF:],
        headers={"Content-Range": f"bytes {HALF}-{len(BODY) - 1}/{len(BODY)}"},
        match=[header_matcher({"Range": f"bytes={HALF}-", "If-Range": ETAG})],
    )


def test_wrong_checksum_is_an_error_and_leaves_no_file(mocked, waits, tmp_path):
    mocked.get(URL, body=BODY, headers={"ETag": ETAG})

    with pytest.raises(ChecksumMismatchError, match="0000"):
        fetch_resumable(tmp_path / "book.txt", waits, expected_sha1="0" * 40)

    assert names(tmp_path) == ["book.txt.lock"]


def test_existing_file_with_wrong_checksum_is_an_error_and_is_kept(mocked, waits, tmp_path):
    dest = tmp_path / "book.txt"
    dest.write_bytes(b"another version")

    with pytest.raises(ChecksumMismatchError, match="already exists"):
        fetch_resumable(dest, waits)

    assert dest.read_bytes() == b"another version"


def test_resume_needs_a_checksum(tmp_path):
    with requests.Session() as session, pytest.raises(ValueError, match="expected_sha1"):
        download_file(session, URL, tmp_path / "book.txt", resume=True)


def test_dropped_connection_is_resumed_in_the_same_run(mocked, waits, tmp_path):
    add_dropped_response(mocked)
    add_rest_of_file(mocked)

    result = fetch_resumable(tmp_path / "book.txt", waits)

    assert (tmp_path / "book.txt").read_bytes() == BODY
    assert result.size_bytes == len(BODY)
    assert result.sha256 == hashlib.sha256(BODY).hexdigest()  # of the whole file
    assert waits == [2.0]
    assert names(tmp_path) == ["book.txt", "book.txt.lock"]


def test_file_left_by_a_killed_run_is_resumed(mocked, waits, tmp_path):
    leave_half_file(tmp_path)
    add_rest_of_file(mocked)

    fetch_resumable(tmp_path / "book.txt", waits)

    assert (tmp_path / "book.txt").read_bytes() == BODY
    assert names(tmp_path) == ["book.txt", "book.txt.lock"]


def test_half_file_is_kept_when_the_run_gives_up(mocked, waits, tmp_path):
    add_dropped_response(mocked)
    mocked.get(URL, status=503)
    mocked.get(URL, status=503)

    with pytest.raises(SourceUnavailableError):
        fetch_resumable(tmp_path / "book.txt", waits)

    assert (tmp_path / "book.txt.part").read_bytes() == BODY[:HALF]
    assert (tmp_path / "book.txt.part.etag").read_text() == ETAG


def test_full_disk_keeps_the_bytes_to_resume(mocked, waits, tmp_path, monkeypatch):
    monkeypatch.setattr(download.os, "fsync", full_disk)
    mocked.get(URL, body=BODY, headers={"ETag": ETAG})

    with pytest.raises(DownloadError, match="No space left"):
        fetch_resumable(tmp_path / "book.txt", waits)

    assert "book.txt.part" in names(tmp_path)


def test_starts_over_when_the_file_changed_at_the_source(mocked, waits, tmp_path):
    # If-Range does not match any more: the server ignores Range and answers 200.
    (tmp_path / "book.txt.part").write_bytes(b"old version " * 10)
    (tmp_path / "book.txt.part.etag").write_text('"version-0"')
    mocked.get(URL, body=BODY, headers={"ETag": ETAG})

    fetch_resumable(tmp_path / "book.txt", waits)

    assert (tmp_path / "book.txt").read_bytes() == BODY


def test_starts_over_when_the_etag_is_missing(mocked, waits, tmp_path):
    (tmp_path / "book.txt.part").write_bytes(BODY[:HALF])
    mocked.get(URL, body=BODY)

    fetch_resumable(tmp_path / "book.txt", waits)

    assert "Range" not in mocked.calls[0].request.headers
    assert (tmp_path / "book.txt").read_bytes() == BODY


def test_weak_etag_is_not_used_to_resume(mocked, waits, tmp_path):
    mocked.get(
        URL, body=BODY[:HALF], headers={"Content-Length": str(len(BODY)), "ETag": 'W/"weak"'}
    )
    mocked.get(URL, body=BODY)

    fetch_resumable(tmp_path / "book.txt", waits)

    assert "Range" not in mocked.calls[1].request.headers
    assert (tmp_path / "book.txt").read_bytes() == BODY


def test_complete_part_file_only_needs_the_rename(mocked, waits, tmp_path):
    # Killed after the last byte and before the rename: no byte is left to ask for.
    (tmp_path / "book.txt.part").write_bytes(BODY)
    (tmp_path / "book.txt.part.etag").write_text(ETAG)
    mocked.get(URL, status=416, headers={"Content-Range": f"bytes */{len(BODY)}"})

    fetch_resumable(tmp_path / "book.txt", waits)

    assert names(tmp_path) == ["book.txt", "book.txt.lock"]


def test_starts_over_when_the_server_sends_another_range(mocked, waits, tmp_path):
    leave_half_file(tmp_path)
    mocked.get(
        URL,
        status=206,
        body=BODY[HALF + 1 :],
        headers={"Content-Range": f"bytes {HALF + 1}-{len(BODY) - 1}/{len(BODY)}"},
    )
    mocked.get(URL, body=BODY)

    fetch_resumable(tmp_path / "book.txt", waits)

    assert (tmp_path / "book.txt").read_bytes() == BODY


class FakeClock:
    """A clock that moves by ``step`` seconds every time it is read."""

    def __init__(self, step: float) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


def fetch_with_min_speed(dest: Path, clock: FakeClock, sleep, bytes_per_second: float):
    # One chunk of 100 bytes per clock step of 1 s: the download runs at 100 bytes/s, and
    # a window of 10 s closes after 1,000 bytes (HALF).
    with requests.Session() as session:
        return download_file(
            session,
            URL,
            dest,
            retry=POLICY,
            sleep=sleep,
            chunk_size=100,
            expected_sha1=SHA1,
            resume=True,
            min_speed=MinSpeed(bytes_per_second, window=10.0),
            clock=clock,
        )


def test_slow_connection_is_replaced_and_resumed(mocked, tmp_path, caplog):
    mocked.get(URL, body=BODY, headers={"ETag": ETAG})
    add_rest_of_file(mocked)
    clock = FakeClock(step=1.0)

    def new_connection_is_fast(_wait: float) -> None:
        clock.step = 0.001

    fetch_with_min_speed(tmp_path / "book.txt", clock, new_connection_is_fast, 200)

    assert (tmp_path / "book.txt").read_bytes() == BODY
    assert "too slow" in caplog.text


def test_source_always_slow_is_an_error_and_keeps_the_bytes(mocked, waits, tmp_path):
    mocked.get(URL, body=BODY, headers={"ETag": ETAG})
    for start in (HALF, 2 * HALF):
        mocked.get(
            URL,
            status=206,
            body=BODY[start:],
            headers={"Content-Range": f"bytes {start}-{len(BODY) - 1}/{len(BODY)}"},
            match=[header_matcher({"Range": f"bytes={start}-"})],
        )

    with pytest.raises(SourceUnavailableError, match="too slow"):
        fetch_with_min_speed(tmp_path / "book.txt", FakeClock(step=1.0), waits.append, 200)

    # Every attempt has added its bytes: the next run continues from here.
    assert (tmp_path / "book.txt.part").read_bytes() == BODY[: 3 * HALF]


def test_download_at_the_minimum_speed_is_not_interrupted(mocked, waits, tmp_path):
    mocked.get(URL, body=BODY, headers={"ETag": ETAG})

    fetch_with_min_speed(tmp_path / "book.txt", FakeClock(step=1.0), waits.append, 100)

    assert (tmp_path / "book.txt").read_bytes() == BODY
    assert waits == []


def test_slowdown_after_a_fast_start_is_noticed(mocked, tmp_path, caplog):
    mocked.get(URL, body=BODY, headers={"ETag": ETAG})
    mocked.get(
        URL,
        status=206,
        body=BODY[3 * HALF :],
        headers={"Content-Range": f"bytes {3 * HALF}-{len(BODY) - 1}/{len(BODY)}"},
        match=[header_matcher({"Range": f"bytes={3 * HALF}-"})],
    )

    class SlowsDown(FakeClock):
        def __call__(self) -> float:
            if self.now >= 10.5:
                self.step = 1.0  # 100 bytes/s: the second window is too slow
            return super().__call__()

    # At first 200 bytes/s: the first window, 2,000 bytes, is fine. The average since the
    # start, 3,000 bytes in 20 s, would be exactly the minimum and would not be noticed.
    clock = SlowsDown(step=0.5)

    def new_connection_is_fast(_wait: float) -> None:
        clock.now, clock.step = 0.0, 0.5

    fetch_with_min_speed(tmp_path / "book.txt", clock, new_connection_is_fast, 150)

    assert (tmp_path / "book.txt").read_bytes() == BODY
    assert caplog.text.count("too slow") == 1


def test_min_speed_needs_resume(tmp_path):
    with requests.Session() as session, pytest.raises(ValueError, match="resume"):
        download_file(session, URL, tmp_path / "book.txt", min_speed=MinSpeed(200))


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("Sun, 08 Nov 2026 03:04:05 GMT", datetime(2026, 11, 8, 3, 4, 5, tzinfo=UTC)),
        ("last week", None),
        (None, None),
    ],
)
def test_last_modified_is_kept_when_the_source_sends_a_date(tmp_path, header, expected):
    headers = {} if header is None else {"Last-Modified": header}
    with responses.RequestsMock() as mocked, requests.Session() as session:
        mocked.get("https://example.org/dated.txt", body=b"text", headers=headers)
        result = download_file(session, "https://example.org/dated.txt", tmp_path / "dated.txt")

    assert result.last_modified == expected
