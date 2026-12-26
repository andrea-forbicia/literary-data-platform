"""Download a file over HTTP to local disk, safely and politely.

The body is streamed in chunks to a temporary ``<name>.part`` file, and the file is
renamed to its final name only when it is complete. A file with its final name is
therefore always a whole file, which makes the download idempotent: if the final file
exists, it is not downloaded again.

Transient failures (timeouts, dropped connections, HTTP 429 and 5xx, an incomplete
body) are retried with exponential backoff. The whole download is retried, not only
the request, so a connection that drops halfway through the body is covered too. A
wait asked by the server with ``Retry-After`` is honoured up to a limit; above it the
download stops with ``SourceUnavailableError`` instead of blocking for a long time.

Two runs can download the same file at the same time, for example when an Airflow
retry starts while the first try is still running. They would share the ``.part``
file and mix their bytes, so each download holds an exclusive lock on a
``<name>.lock`` file next to it. The second run waits for the first one, then finds
the final file and skips it, without a second request to the source.

Large files can be resumed (``resume=True``): after a failure the ``.part`` file is
kept, and the next attempt, in this run or in a later one, asks the server only for the
missing bytes (``Range``). The ``ETag`` of the first response is saved next to it and
sent back as ``If-Range``: if the file has changed at the source, the server sends it
all again instead of a piece of the new version. Resuming needs ``expected_sha1``, the
checksum published by the source, which is compared before the final rename.

A connection can also be alive but almost still. The timeout does not notice it, because it
measures the silence between two reads and a few bytes are enough to restart it. With
``min_speed`` the average speed is checked at regular intervals: below the minimum, the
connection is closed and the download is resumed on a new one.
"""

from __future__ import annotations

import email.utils
import fcntl
import hashlib
import logging
import os
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import requests

logger = logging.getLogger(__name__)

# HTTP statuses that mean "try again later": too many requests and server-side errors.
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

# Network errors worth retrying. ChunkedEncodingError is what requests raises when the
# connection drops while the body is being read.
RETRYABLE_EXCEPTIONS = (
    requests.ConnectionError,
    requests.Timeout,
    requests.exceptions.ChunkedEncodingError,
)

DEFAULT_CHUNK_SIZE = 1024 * 1024  # 1 MiB


class DownloadError(Exception):
    """The file could not be downloaded."""


class SourceUnavailableError(DownloadError):
    """The source is temporarily unavailable: the download can be tried again later."""


class NotFoundError(DownloadError):
    """The source answered HTTP 404: the file does not exist there. Not retried."""


class ChecksumMismatchError(DownloadError):
    """The file is whole but its SHA-1 is not the one published by the source."""


class _TransientError(Exception):
    """A failure that is worth retrying, with the wait asked by the server, if any."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


@dataclass(frozen=True)
class RetryPolicy:
    """How many times to try a download and how long to wait between attempts."""

    max_attempts: int = 5
    backoff_initial: float = 2.0
    backoff_max: float = 60.0
    max_retry_after: float = 300.0

    def backoff(self, attempt: int) -> float:
        """Seconds to wait after failed attempt number ``attempt`` (starting at 1).

        The wait doubles at every attempt (2, 4, 8, ... seconds) up to ``backoff_max``.
        """
        return min(self.backoff_max, self.backoff_initial * 2 ** (attempt - 1))


@dataclass(frozen=True)
class MinSpeed:
    """The slowest average speed accepted, measured over consecutive windows of time."""

    bytes_per_second: float
    window: float = 60.0  # seconds; long enough to forgive a short slowdown


@dataclass(frozen=True)
class DownloadResult:
    """What was downloaded, for the snapshot manifest."""

    url: str
    path: Path
    size_bytes: int
    sha256: str
    downloaded: bool  # False when the file already existed and was skipped
    last_modified: datetime | None = None  # sent by the source; unknown after a skip


class _Digests:
    """Size, SHA-256 and SHA-1 of the bytes seen so far.

    SHA-256 is ours, for the manifest. SHA-1 is only there to compare with the checksum
    published by the source: it detects corruption, it is not a protection from attacks.
    """

    def __init__(self) -> None:
        self.size = 0
        self._sha256 = hashlib.sha256()
        self._sha1 = hashlib.sha1(usedforsecurity=False)

    def update(self, chunk: bytes) -> None:
        self._sha256.update(chunk)
        self._sha1.update(chunk)
        self.size += len(chunk)

    @property
    def sha256(self) -> str:
        return self._sha256.hexdigest()

    @property
    def sha1(self) -> str:
        return self._sha1.hexdigest()


class _SpeedCheck:
    """Raises ``_TransientError`` when a window of time was slower than ``minimum``.

    Each window starts from zero. An average since the start of the download would hide
    a connection that slows down after an hour at full speed.
    """

    def __init__(self, minimum: MinSpeed, clock: Callable[[], float]) -> None:
        self._minimum = minimum
        self._clock = clock
        self._window_start = clock()
        self._received = 0

    def update(self, size: int) -> None:
        """Count ``size`` bytes just received and judge the window if it is over."""
        self._received += size
        now = self._clock()
        elapsed = now - self._window_start
        if elapsed < self._minimum.window:
            return
        speed = self._received / elapsed
        if speed < self._minimum.bytes_per_second:
            raise _TransientError(
                f"too slow: {speed / 1000:.1f} KB/s in the last {elapsed:.0f} s, "
                f"the minimum is {self._minimum.bytes_per_second / 1000:.1f} KB/s"
            )
        self._window_start = now
        self._received = 0


def download_file(
    session: requests.Session,
    url: str,
    dest: Path,
    *,
    timeout: float = 30.0,
    retry: RetryPolicy | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    sleep: Callable[[float], None] = time.sleep,
    expected_sha1: str | None = None,
    resume: bool = False,
    min_speed: MinSpeed | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> DownloadResult:
    """Download ``url`` to ``dest``, unless ``dest`` already exists.

    If another process is downloading the same ``dest``, wait for it to finish.

    Args:
        session: HTTP session, so that connections and headers are shared across calls.
        url: address of the file.
        dest: final path of the file. Parent folders are created if needed.
        timeout: seconds to wait for the server to connect or send data.
        retry: retry policy; the defaults of ``RetryPolicy`` if not given.
        chunk_size: bytes read and written at a time.
        sleep: function used to wait between attempts. Tests replace it so that they
            do not actually wait.
        expected_sha1: SHA-1 published by the source, compared with the file before it
            gets its final name (and with a file that already exists).
        resume: keep the ``.part`` file after a failure and continue from it.
        min_speed: reconnect when the download is slower than this. It counts as a
            failed attempt. The speed is checked when a chunk is complete, so
            ``chunk_size`` must be small compared with the bytes of a window.
        clock: function that gives the time in seconds. Tests replace it.

    Raises:
        ValueError: ``resume`` without ``expected_sha1``. After a crash the end of a
            ``.part`` file may be damaged, and only the checksum can tell. Also
            ``min_speed`` without ``resume``: every reconnection would start over.
        ChecksumMismatchError: the file is not the one published by the source.
        SourceUnavailableError: the source kept failing with transient errors, or asked
            to wait longer than ``retry.max_retry_after``.
        NotFoundError: the source answered HTTP 404; it is not retried.
        DownloadError: any other permanent failure, such as HTTP 403 or a full disk; not
            retried.
    """
    if resume and expected_sha1 is None:
        raise ValueError("resume=True needs expected_sha1")
    if min_speed is not None and not resume:
        raise ValueError("min_speed needs resume=True")
    retry = retry or RetryPolicy()

    # Fast path without the lock: a file with its final name is always complete.
    if dest.exists():
        return _skip(url, dest, chunk_size, expected_sha1)

    dest.parent.mkdir(parents=True, exist_ok=True)
    with _exclusive_lock(dest.with_name(dest.name + ".lock")):
        # Check again: another run may have finished the file while we waited.
        if dest.exists():
            return _skip(url, dest, chunk_size, expected_sha1)
        return _download_with_retry(
            session,
            url,
            dest,
            timeout,
            retry,
            chunk_size,
            sleep,
            expected_sha1,
            resume,
            min_speed,
            clock,
        )


def _download_with_retry(
    session: requests.Session,
    url: str,
    dest: Path,
    timeout: float,
    retry: RetryPolicy,
    chunk_size: int,
    sleep: Callable[[float], None],
    expected_sha1: str | None,
    resume: bool,
    min_speed: MinSpeed | None,
    clock: Callable[[], float],
) -> DownloadResult:
    """The retry loop of ``download_file``; the caller holds the lock on ``dest``."""
    part = dest.with_name(dest.name + ".part")
    etag_file = part.with_name(part.name + ".etag")

    for attempt in range(1, retry.max_attempts + 1):
        try:
            digests, last_modified = _stream_to_file(
                session, url, part, etag_file, timeout, chunk_size, resume, min_speed, clock
            )
        except _TransientError as exc:
            if not resume:
                part.unlink(missing_ok=True)
            if exc.retry_after is not None and exc.retry_after > retry.max_retry_after:
                raise SourceUnavailableError(
                    f"{url}: the server asked to retry after {exc.retry_after:.0f} s, "
                    f"more than the limit of {retry.max_retry_after:.0f} s"
                ) from exc
            if attempt == retry.max_attempts:
                raise SourceUnavailableError(
                    f"{url}: still failing after {attempt} attempts: {exc}"
                ) from exc
            wait = max(retry.backoff(attempt), exc.retry_after or 0.0)
            logger.warning(
                "Attempt %d/%d for %s failed (%s); retrying in %.1f s",
                attempt,
                retry.max_attempts,
                url,
                exc,
                wait,
            )
            sleep(wait)
        except OSError as exc:
            # A full disk, for example. With resume the bytes already written are kept.
            if not resume:
                part.unlink(missing_ok=True)
            raise DownloadError(f"{url}: {exc}") from exc
        except BaseException:
            # Permanent errors, and also Ctrl+C: never leave a half-written file behind,
            # unless it is there to be resumed.
            if not resume:
                part.unlink(missing_ok=True)
            raise
        else:
            if expected_sha1 is not None and digests.sha1 != expected_sha1:
                # Wrong bytes cannot be repaired by resuming: the next run starts over.
                part.unlink()
                etag_file.unlink(missing_ok=True)
                raise ChecksumMismatchError(
                    f"{url}: SHA-1 {digests.sha1}, the source published {expected_sha1}"
                )
            part.replace(dest)
            etag_file.unlink(missing_ok=True)
            logger.info("Downloaded %s to %s (%d bytes)", url, dest, digests.size)
            return DownloadResult(
                url,
                dest,
                digests.size,
                digests.sha256,
                downloaded=True,
                last_modified=last_modified,
            )

    raise AssertionError("unreachable: the last attempt either returns or raises")


def _skip(url: str, dest: Path, chunk_size: int, expected_sha1: str | None) -> DownloadResult:
    """Result for a file that already exists, which is not downloaded again.

    A file that does not match ``expected_sha1`` is an error and is left where it is:
    either it was damaged on disk or the source has published another version, and
    overwriting it is not a decision for the downloader.
    """
    try:
        digests = _file_digests(dest, chunk_size)
    except FileNotFoundError as exc:
        # Another run has stored the file in the raw layer and deleted the local copy.
        raise DownloadError(f"{dest} was deleted by another run: run again") from exc
    if expected_sha1 is not None and digests.sha1 != expected_sha1:
        raise ChecksumMismatchError(
            f"{dest} already exists with SHA-1 {digests.sha1}, the source published {expected_sha1}"
        )
    logger.info("Skipping %s: %s already exists", url, dest)
    return DownloadResult(url, dest, digests.size, digests.sha256, downloaded=False)


@contextmanager
def _exclusive_lock(path: Path) -> Iterator[None]:
    """Hold an exclusive ``flock`` on ``path``, waiting if another process holds it.

    The kernel releases the lock when the file is closed, also when the process is
    killed, so a crash never leaves a stale lock. The lock file is left in place on
    purpose: deleting it while another process waits on it would let a third process
    lock a new file with the same name, and two downloads would run at once again.
    """
    with path.open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            logger.info("Waiting for another download holding %s", path)
            fcntl.flock(file, fcntl.LOCK_EX)
        yield


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    """Seconds to wait according to a ``Retry-After`` header, or None if unusable.

    The header is either a number of seconds (``"120"``) or an HTTP date
    (``"Wed, 18 Nov 2026 10:00:00 GMT"``). A date in the past means "no wait".
    """
    if value is None:
        return None
    value = value.strip()
    # isdecimal, not isdigit: isdigit accepts characters such as "²" that float()
    # cannot parse.
    if value.isdecimal():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    now = now or datetime.now(UTC)
    return max(0.0, (when - now).total_seconds())


def _stream_to_file(
    session: requests.Session,
    url: str,
    part: Path,
    etag_file: Path,
    timeout: float,
    chunk_size: int,
    resume: bool,
    min_speed: MinSpeed | None,
    clock: Callable[[], float],
) -> tuple[_Digests, datetime | None]:
    """Write the body of ``url`` to ``part``.

    Return the digests of the whole file and its ``Last-Modified`` date, if sent.

    With ``resume``, continue from the bytes already in ``part`` when possible.
    """
    headers = {}
    done = _Digests()  # the bytes already in the .part file
    if resume:
        # Offsets count the bytes of the file, so the transfer must not be compressed.
        headers["Accept-Encoding"] = "identity"
        # Without the ETag we could not tell whether the file has changed: start over.
        if part.exists() and etag_file.exists():
            # Read before the request, so that the connection does not wait idle.
            done = _file_digests(part, chunk_size)
        if done.size > 0:
            headers["Range"] = f"bytes={done.size}-"
            headers["If-Range"] = etag_file.read_text(encoding="utf-8")

    try:
        with session.get(url, stream=True, timeout=timeout, headers=headers) as response:
            status = response.status_code
            last_modified = _parse_last_modified(response.headers.get("Last-Modified"))
            if status in RETRYABLE_STATUS_CODES:
                raise _TransientError(
                    f"HTTP {status}",
                    parse_retry_after(response.headers.get("Retry-After")),
                )
            if status == 404:
                raise NotFoundError(f"{url}: HTTP 404, the file does not exist")

            if done.size > 0 and status in (206, 416):
                start, total = _parse_content_range(response.headers.get("Content-Range"))
                if status == 416 and total == done.size:
                    # No bytes left to send: the last run died just before the rename.
                    return done, last_modified
                if status == 416 or start != done.size:
                    etag_file.unlink()  # the next attempt starts over
                    raise _TransientError(f"HTTP {status}: cannot resume from byte {done.size}")
                logger.info("Resuming %s from byte %d", url, done.size)
                digests, expected, mode = done, total, "ab"
            elif status == 200:
                digests, expected, mode = _Digests(), _expected_size(response), "wb"
                etag_file.unlink(missing_ok=True)
            else:
                raise DownloadError(f"{url}: HTTP {status}, not retrying")

            with part.open(mode) as file:
                if resume and status == 200:
                    # Saved after the old .part has been emptied: this ETag never sits
                    # next to the bytes of another version.
                    _save_etag(response, etag_file)
                speed = _SpeedCheck(min_speed, clock) if min_speed else None
                for chunk in response.iter_content(chunk_size=chunk_size):
                    file.write(chunk)
                    digests.update(chunk)
                    if speed:
                        speed.update(len(chunk))
                # Make the bytes durable before the rename in the caller: otherwise,
                # after a power cut, the rename could survive and the data not.
                file.flush()
                os.fsync(file.fileno())
    except RETRYABLE_EXCEPTIONS as exc:
        raise _TransientError(f"{type(exc).__name__}: {exc}") from exc

    if expected is not None and digests.size != expected:
        raise _TransientError(f"incomplete body: received {digests.size} of {expected} bytes")
    return digests, last_modified


def _parse_last_modified(value: str | None) -> datetime | None:
    """Date in a ``Last-Modified`` header, None if it is missing or not a date."""
    try:
        moment = email.utils.parsedate_to_datetime(value or "")
    except ValueError:
        return None
    # The header is always in GMT; "-0000" is the only form parsed without a time zone.
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _save_etag(response: requests.Response, etag_file: Path) -> None:
    """Save the ``ETag`` needed to resume, if the response can be resumed.

    A weak ETag (``W/...``) promises the same content, not the same bytes, and HTTP does
    not allow it in ``If-Range``. A compressed transfer would make the offsets wrong.
    """
    etag = response.headers.get("ETag")
    encoding = response.headers.get("Content-Encoding", "identity")
    if etag and not etag.startswith("W/") and encoding == "identity":
        etag_file.write_text(etag, encoding="utf-8")


def _parse_content_range(value: str | None) -> tuple[int | None, int | None]:
    """First byte and total size in a ``Content-Range`` header, None if not given.

    ``bytes 100-199/200`` gives (100, 200); ``bytes */200``, sent with HTTP 416, gives
    (None, 200).
    """
    match = re.fullmatch(r"bytes (?:(\d+)-\d+|\*)/(\d+|\*)", value or "")
    if match is None:
        return None, None
    start, total = match.groups()
    return (
        int(start) if start is not None else None,
        int(total) if total != "*" else None,
    )


def _expected_size(response: requests.Response) -> int | None:
    """Body size announced by the server, if it can be compared with what we write.

    When the server compresses the transfer (``Content-Encoding: gzip``), requests
    decompresses the chunks, so ``Content-Length`` (the compressed size) no longer
    matches the bytes written and cannot be used.
    """
    if response.headers.get("Content-Encoding", "identity") != "identity":
        return None
    length = response.headers.get("Content-Length")
    return int(length) if length is not None and length.isdecimal() else None


def _file_digests(path: Path, chunk_size: int) -> _Digests:
    """Size and checksums of a file on disk, read in chunks."""
    digests = _Digests()
    with path.open("rb") as file:
        while chunk := file.read(chunk_size):
            digests.update(chunk)
    return digests
