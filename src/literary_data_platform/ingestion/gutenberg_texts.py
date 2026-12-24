"""Download the plain texts of the RAG books from a Project Gutenberg mirror.

The books are listed in ``rag_books.csv`` next to this module (decisions D2 and D15).
Each text comes from the main collection of the mirror, the curated one (decision
D17), where book 1342 lives under ``1/3/4/1342/``. The file name is not the same for
every book, so the names are tried in order of preference, UTF-8 first::

    <id>-0.txt   <id>-8.txt   <id>.txt

The first one that exists is stored as it arrives, with its original name, in the
folder of the snapshot date, next to the catalogue (decision D12)::

    s3://$S3_BUCKET/raw/gutenberg/<YYYY-MM-DD>/texts/1342-0.txt

The texts are downloaded to ``$DATA_DIR/downloads/`` and uploaded together at the end
(decision D40): a run stopped halfway leaves them there, and the next one continues.

The raw layer does not decode the bytes: the encoding hinted by the suffix is handled
in staging. As for the catalogue, the mirror serves only the current texts, so a date
other than today (UTC) is accepted only for books already stored under it.

Requests are spaced by ``GUTENBERG_DELAY_SECONDS``; 2 seconds is the value of the
Project Gutenberg robot policy in its example (``wget -w 2``).

Run it with ``make gutenberg-texts`` or::

    python -m literary_data_platform.ingestion.gutenberg_texts [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import csv
import io
import logging
import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from importlib import resources
from pathlib import Path

import requests

from literary_data_platform.config import SettingError, load_env_file, require_env, require_path
from literary_data_platform.ingestion.download import (
    DownloadError,
    DownloadResult,
    NotFoundError,
    SourceUnavailableError,
    download_file,
)
from literary_data_platform.ingestion.gutenberg import (
    SOURCE,
    SnapshotDateError,
    download_dir,
    utc_today,
)
from literary_data_platform.object_storage import STORAGE_ERRORS, s3_client, s3_settings
from literary_data_platform.raw_layer import file_names, snapshot_prefix, store_download

logger = logging.getLogger(__name__)

BOOKS_FILE_NAME = "rag_books.csv"

# Where the texts are inside a snapshot of the raw layer.
TEXTS_PREFIX = "texts/"

# File name suffixes in order of preference (decision D17): "-0" UTF-8, "-8" 8-bit,
# "" ASCII. The "-8" files turned out to be Windows-1252, not Latin-1 (step 1.3):
# staging decodes them (transform/gutenberg_texts.py); here the bytes are not read.
TEXT_NAME_SUFFIXES = ("-0", "-8", "")


@dataclass(frozen=True)
class Book:
    """A book of the RAG subset."""

    ebook_id: int
    author: str
    title: str


class TextNotFoundError(DownloadError):
    """None of the expected file names exists on the mirror for a book."""


def parse_books(text: str) -> list[Book]:
    """Parse the CSV of the RAG books (columns ``ebook_id,author,title``).

    Raises:
        ValueError: an ID is not a positive integer, or appears twice.
    """
    books = [
        Book(int(row["ebook_id"]), row["author"].strip(), row["title"].strip())
        for row in csv.DictReader(io.StringIO(text))
    ]
    ids = [book.ebook_id for book in books]
    if any(ebook_id < 1 for ebook_id in ids):
        raise ValueError(f"ebook IDs must be positive: {ids}")
    duplicates = sorted({ebook_id for ebook_id in ids if ids.count(ebook_id) > 1})
    if duplicates:
        raise ValueError(f"duplicate ebook IDs in the book list: {duplicates}")
    return books


def read_books() -> list[Book]:
    """The RAG books listed in ``rag_books.csv``, shipped with the package."""
    books_file = resources.files(__package__).joinpath(BOOKS_FILE_NAME)
    return parse_books(books_file.read_text(encoding="utf-8"))


def mirror_folder(ebook_id: int) -> str:
    """Folder of a book in the main collection of a mirror.

    One folder level per digit of the ID except the last, then the ID itself:
    1342 -> ``1/3/4/1342``, 98 -> ``9/98``. One-digit IDs live under ``0``: 1 -> ``0/1``.
    """
    if ebook_id < 1:
        raise ValueError(f"ebook IDs start at 1, got {ebook_id}")
    digits = str(ebook_id)
    parents = "0" if len(digits) == 1 else "/".join(digits[:-1])
    return f"{parents}/{digits}"


def text_file_names(ebook_id: int) -> list[str]:
    """Candidate file names for a book, in order of preference."""
    return [f"{ebook_id}{suffix}.txt" for suffix in TEXT_NAME_SUFFIXES]


def text_url(mirror_url: str, ebook_id: int, file_name: str) -> str:
    """URL of a text file on a mirror, with or without a trailing slash."""
    return f"{mirror_url.rstrip('/')}/{mirror_folder(ebook_id)}/{file_name}"


def texts_dir(data_dir: Path, snapshot: date) -> Path:
    """Local folder of the texts of a snapshot, before they are uploaded."""
    return download_dir(data_dir, snapshot) / "texts"


def is_stored(book: Book, stored: set[str]) -> bool:
    """Whether the raw layer has the text of a book, under any of its possible names."""
    return any(TEXTS_PREFIX + name in stored for name in text_file_names(book.ebook_id))


def parse_delay(value: str) -> float:
    """Seconds between two requests, from the ``GUTENBERG_DELAY_SECONDS`` setting.

    Raises:
        ValueError: not a finite number of seconds, zero or more.
    """
    delay = float(value)
    if not 0 <= delay < math.inf:
        raise ValueError(f"GUTENBERG_DELAY_SECONDS must be zero or more, got {value}")
    return delay


class Pacer:
    """Waits ``delay`` seconds before every request except the first one."""

    def __init__(self, delay: float, sleep: Callable[[float], None] = time.sleep) -> None:
        self.delay = delay
        self.sleep = sleep
        self._first = True

    def wait(self) -> None:
        if not self._first:
            self.sleep(self.delay)
        self._first = False


def download_text(
    session: requests.Session,
    mirror_url: str,
    folder: Path,
    ebook_id: int,
    *,
    allow_download: bool,
    pacer: Pacer,
) -> DownloadResult:
    """Store the text of one book in ``folder``, unless it is already there.

    Args:
        session: HTTP session.
        mirror_url: base URL of a Project Gutenberg mirror.
        folder: local folder of the texts for the snapshot.
        ebook_id: Project Gutenberg ebook ID.
        allow_download: False for a snapshot date other than today: then a book can
            only be found already stored.
        pacer: spaces the requests to the mirror; its ``sleep`` is also used for the
            retry waits of the downloader.

    Raises:
        SnapshotDateError: the book is not stored and ``allow_download`` is False.
        TextNotFoundError: the mirror has none of the expected file names.
        DownloadError: any other failure of the download.
    """
    names = text_file_names(ebook_id)

    # Already stored under any of the names: skip without asking the mirror, even for
    # a name that is not the first choice (otherwise a re-run would ask for "-0" again).
    for name in names:
        if (folder / name).exists():
            return download_file(session, text_url(mirror_url, ebook_id, name), folder / name)

    if not allow_download:
        raise SnapshotDateError(
            f"book {ebook_id} is not stored for this snapshot, and the mirror only "
            "serves the current texts: the date must be today (UTC)"
        )

    for name in names:
        pacer.wait()
        try:
            return download_file(
                session,
                text_url(mirror_url, ebook_id, name),
                folder / name,
                sleep=pacer.sleep,  # the same clock for retries, replaced in tests
            )
        except NotFoundError:
            logger.info("Book %d: %s not on the mirror, trying the next name", ebook_id, name)

    raise TextNotFoundError(
        f"book {ebook_id}: none of {', '.join(names)} exists under "
        f"{text_url(mirror_url, ebook_id, '')}"
    )


@dataclass(frozen=True)
class TextsReport:
    """Outcome of a run: the stored texts and the books that failed, with the reason."""

    stored: list[tuple[Book, DownloadResult]]
    failed: list[tuple[Book, Exception]]


def download_texts(
    session: requests.Session,
    mirror_url: str,
    data_dir: Path,
    snapshot: date,
    today: date,
    books: Sequence[Book],
    pacer: Pacer,
) -> TextsReport:
    """Download the texts of ``books`` for ``snapshot`` to the local disk.

    A book that fails does not stop the others: it is reported in ``failed``, and a
    re-run downloads only what is missing. A source that is unavailable stops the run,
    because every following request would fail in the same way.

    Raises:
        SourceUnavailableError: the mirror kept failing, or asked to wait too long.
    """
    folder = texts_dir(data_dir, snapshot)
    stored: list[tuple[Book, DownloadResult]] = []
    failed: list[tuple[Book, Exception]] = []
    for book in books:
        try:
            result = download_text(
                session,
                mirror_url,
                folder,
                book.ebook_id,
                allow_download=snapshot == today,
                pacer=pacer,
            )
        except SourceUnavailableError:
            raise
        except (DownloadError, SnapshotDateError) as exc:
            logger.error("Book %d (%s): %s", book.ebook_id, book.title, exc)
            failed.append((book, exc))
        else:
            stored.append((book, result))
    return TextsReport(stored, failed)


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    clock: Callable[[], date] = utc_today,
    books: Sequence[Book] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Command line entry point. Returns 0 if every text is stored, 1 otherwise.

    ``environ``, ``clock``, ``books`` and ``sleep`` replace the process environment,
    the current date, the book list and the pause between requests in tests.
    """
    parser = argparse.ArgumentParser(description="Download the texts of the RAG books.")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        help="snapshot date, YYYY-MM-DD (default: today, UTC); another date is only "
        "accepted for texts already stored",
    )
    args = parser.parse_args(argv)
    today = clock()
    snapshot = args.date or today

    try:
        data_dir = require_path("DATA_DIR", environ)
        mirror_url = require_env("GUTENBERG_MIRROR_URL", environ)
        user_agent = require_env("HTTP_USER_AGENT", environ)
        delay = parse_delay(require_env("GUTENBERG_DELAY_SECONDS", environ))
        storage = s3_settings(environ)
    except (SettingError, ValueError) as exc:
        logger.error("%s", exc)
        return 1

    books = read_books() if books is None else books
    client = s3_client(storage)
    prefix = snapshot_prefix(SOURCE, snapshot)
    with requests.Session() as session:
        session.headers["User-Agent"] = user_agent
        try:
            stored = file_names(client, storage.bucket, SOURCE, snapshot)
            missing = [book for book in books if not is_stored(book, stored)]
            report = download_texts(
                session,
                mirror_url,
                data_dir,
                snapshot,
                today,
                missing,
                Pacer(delay, sleep),
            )
            for _, result in report.stored:
                key = f"{prefix}{TEXTS_PREFIX}{result.path.name}"
                store_download(client, storage.bucket, key, result)
        except SourceUnavailableError as exc:
            logger.error("Mirror unavailable, run stopped: %s", exc)
            return 1
        except STORAGE_ERRORS as exc:
            logger.error("Texts not stored: %s", exc)
            return 1

    logger.info(
        "Texts in s3://%s/%s%s: %d stored (%d now, %d already there), %d failed",
        storage.bucket,
        prefix,
        TEXTS_PREFIX,
        len(books) - len(report.failed),
        len(report.stored),
        len(books) - len(missing),
        len(report.failed),
    )
    return 1 if report.failed else 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
