"""Close a Project Gutenberg snapshot in the raw layer with a manifest.

The snapshot is complete when it holds the catalogue and the text of every book in
``rag_books.csv``; only then ``raw/gutenberg/<YYYY-MM-DD>/manifest.json`` is written, once
(decisions D39 and D40). Unlike Open Library, the source publishes no checksums, so there
is nothing to compare the files with. Run it with ``make gutenberg-manifest`` or::

    python -m literary_data_platform.ingestion.gutenberg_manifest [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Mapping, Sequence
from datetime import date

from botocore.client import BaseClient

from literary_data_platform.config import SettingError, load_env_file
from literary_data_platform.ingestion.gutenberg import CATALOG_FILE_NAME, SOURCE
from literary_data_platform.ingestion.gutenberg_texts import (
    TEXTS_PREFIX,
    Book,
    read_books,
    text_file_names,
)
from literary_data_platform.object_storage import STORAGE_ERRORS, s3_client, s3_settings
from literary_data_platform.raw_layer import (
    IncompleteSnapshotError,
    describe_file,
    file_names,
    latest_snapshot,
    snapshot_prefix,
    write_manifest,
)

logger = logging.getLogger(__name__)


def snapshot_files(stored: set[str], books: Sequence[Book]) -> list[str]:
    """Names of the files that make a complete snapshot, among the ``stored`` ones.

    Raises:
        IncompleteSnapshotError: the catalogue or the text of a book is missing.
    """
    names = []
    missing = []
    if CATALOG_FILE_NAME in stored:
        names.append(CATALOG_FILE_NAME)
    else:
        missing.append("the catalogue")
    for book in books:
        candidates = [TEXTS_PREFIX + name for name in text_file_names(book.ebook_id)]
        found = [name for name in candidates if name in stored]
        if found:
            names.append(found[0])
        else:
            missing.append(f"book {book.ebook_id}")
    if missing:
        raise IncompleteSnapshotError(f"missing: {', '.join(missing)}")
    return names


def close_snapshot(
    client: BaseClient, bucket: str, snapshot: date, books: Sequence[Book]
) -> list[dict]:
    """Write the manifest of ``snapshot``; return its entries."""
    names = snapshot_files(file_names(client, bucket, SOURCE, snapshot), books)
    prefix = snapshot_prefix(SOURCE, snapshot)
    files = [describe_file(client, bucket, prefix + name, name) for name in names]
    write_manifest(client, bucket, SOURCE, snapshot, files)
    return files


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    books: Sequence[Book] | None = None,
) -> int:
    """Command line entry point. Returns the process exit code: 0 on success, 1 on error."""
    parser = argparse.ArgumentParser(description="Write the manifest of a complete snapshot.")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        help="snapshot date, YYYY-MM-DD (default: the latest one in the raw layer)",
    )
    args = parser.parse_args(argv)

    try:
        storage = s3_settings(environ)
        client = s3_client(storage)
        snapshot = args.date or latest_snapshot(client, storage.bucket, SOURCE)
        files = close_snapshot(
            client, storage.bucket, snapshot, read_books() if books is None else books
        )
    except (SettingError, *STORAGE_ERRORS) as exc:
        logger.error("Manifest not written: %s", exc)
        return 1

    logger.info("Snapshot %s is complete: %d files", snapshot, len(files))
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
