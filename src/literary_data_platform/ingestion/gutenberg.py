"""Download the Project Gutenberg catalogue from a mirror into the raw layer.

Only the CSV catalogue is downloaded (decision D11). It is stored as it arrives,
still gzip-compressed, under the date of the download (decision D12)::

    $DATA_DIR/raw/gutenberg/<YYYY-MM-DD>/pg_catalog.csv.gz

Running again on the same date skips the file; running on another date stores a new
copy. The mirror only serves the current catalogue, so the snapshot date must be
today (UTC): an older or future date is refused, unless its file is already there,
in which case it is skipped. Otherwise today's file would be stored under a date it
never had. Run it with ``make gutenberg-catalog`` or::

    python -m literary_data_platform.ingestion.gutenberg [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import requests

from literary_data_platform.config import MissingSettingError, load_env_file, require_env
from literary_data_platform.ingestion.download import DownloadError, DownloadResult, download_file

logger = logging.getLogger(__name__)

# Where the catalogue lives on every Project Gutenberg mirror, and its file name.
CATALOG_PATH_ON_MIRROR = "cache/epub/feeds/pg_catalog.csv.gz"
CATALOG_FILE_NAME = "pg_catalog.csv.gz"


def catalog_url(mirror_url: str) -> str:
    """URL of the catalogue on a mirror, with or without a trailing slash."""
    return f"{mirror_url.rstrip('/')}/{CATALOG_PATH_ON_MIRROR}"


def catalog_path(data_dir: Path, snapshot: date) -> Path:
    """Path of the catalogue in the raw layer for a snapshot date."""
    return data_dir / "raw" / "gutenberg" / snapshot.isoformat() / CATALOG_FILE_NAME


class SnapshotDateError(ValueError):
    """The snapshot date is not today and no catalogue was stored for it."""


def utc_today() -> date:
    """Today's date in UTC, the date used in raw paths (decision D12)."""
    return datetime.now(UTC).date()


def download_catalog(
    session: requests.Session, mirror_url: str, data_dir: Path, snapshot: date, today: date
) -> DownloadResult:
    """Download the catalogue for ``snapshot``, unless it is already there.

    Args:
        session: HTTP session.
        mirror_url: base URL of a Project Gutenberg mirror.
        data_dir: root of the local data lake.
        snapshot: date of the snapshot folder.
        today: today's date in UTC. A parameter, not read here, so tests can fix it.

    Raises:
        SnapshotDateError: ``snapshot`` is not ``today`` and its file does not exist.
            The mirror serves only the current catalogue, so there is nothing to
            download for another date.
    """
    dest = catalog_path(data_dir, snapshot)
    if snapshot != today and not dest.exists():
        raise SnapshotDateError(
            f"cannot download a snapshot for {snapshot.isoformat()}: the mirror only "
            f"serves the current catalogue, so the date must be today ({today.isoformat()} "
            "UTC). Project Gutenberg keeps no history: past snapshots cannot be backfilled."
        )
    # A file that exists is skipped by download_file without any request.
    return download_file(session, catalog_url(mirror_url), dest)


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    clock: Callable[[], date] = utc_today,
) -> int:
    """Command line entry point. Returns the process exit code: 0 on success, 1 on error.

    ``environ`` and ``clock`` replace the process environment and the current date in
    tests.
    """
    parser = argparse.ArgumentParser(description="Download the Project Gutenberg catalogue.")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        help="snapshot date, YYYY-MM-DD (default: today, UTC); another date is only "
        "accepted if its catalogue is already stored",
    )
    args = parser.parse_args(argv)
    today = clock()
    snapshot = args.date or today

    try:
        data_dir = Path(require_env("DATA_DIR", environ))
        mirror_url = require_env("GUTENBERG_MIRROR_URL", environ)
        user_agent = require_env("HTTP_USER_AGENT", environ)
    except MissingSettingError as exc:
        logger.error("%s", exc)
        return 1

    with requests.Session() as session:
        session.headers["User-Agent"] = user_agent
        try:
            result = download_catalog(session, mirror_url, data_dir, snapshot, today)
        except (DownloadError, SnapshotDateError) as exc:
            logger.error("Catalogue not downloaded: %s", exc)
            return 1

    logger.info(
        "Catalogue %s: %s (%d bytes, sha256 %s)",
        "downloaded" if result.downloaded else "already present",
        result.path,
        result.size_bytes,
        result.sha256,
    )
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
