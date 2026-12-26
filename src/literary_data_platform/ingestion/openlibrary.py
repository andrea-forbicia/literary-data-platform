"""Bring the monthly Open Library dumps into the raw layer of the object storage.

Every dump goes through the local disk first (decision D37) and is stored as it arrives,
still gzip-compressed, under the date of the snapshot::

    s3://$S3_BUCKET/raw/openlibrary/<YYYY-MM-DD>/ol_dump_<name>_<YYYY-MM-DD>.txt.gz

For each dump:

1. ask archive.org for the SHA-1 of the file;
2. if the object storage already holds the file with that SHA-1, stop here;
3. download it to ``$DATA_DIR/downloads/openlibrary/<date>/``, resuming a previous
   attempt, and compare the SHA-1;
4. store it in ``raw/``, only if the key is free (decision D38);
5. delete the local copy.

The snapshot date is the one of the dump, not the date of the download: unlike Project
Gutenberg (D12), the source dates its files and keeps the old ones, so a past snapshot can
be loaded with ``--date``. Run it with ``make openlibrary-dumps`` or::

    python -m literary_data_platform.ingestion.openlibrary [--date YYYY-MM-DD] [DUMP ...]
"""

from __future__ import annotations

import argparse
import logging
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import requests
from botocore.client import BaseClient
from botocore.exceptions import BotoCoreError, ClientError

from literary_data_platform.config import SettingError, load_env_file, require_env, require_path
from literary_data_platform.ingestion.download import (
    DownloadError,
    MinSpeed,
    NotFoundError,
    SourceUnavailableError,
    download_file,
)
from literary_data_platform.object_storage import (
    ObjectConflictError,
    ObjectStorageError,
    object_metadata,
    s3_client,
    s3_settings,
    upload_if_absent,
)

logger = logging.getLogger(__name__)

# The dumps the project uses. Authors and works are the default: together they are just
# under the 5 GB that need an explicit confirmation (CLAUDE.md).
DUMPS = ("authors", "works", "editions", "ratings", "reading-log")
DEFAULT_DUMPS = ("authors", "works")

# Seconds to wait for an answer to the small requests that precede a download.
TIMEOUT = 30.0

# Bytes read at a time. The speed is checked after each chunk, so a smaller chunk than the
# default notices sooner a connection that has almost stopped.
CHUNK_SIZE = 64 * 1024


@dataclass(frozen=True)
class SourceFile:
    """A dump as archive.org describes it."""

    name: str
    url: str
    size_bytes: int
    sha1: str
    last_modified: datetime


def item_name(snapshot: date) -> str:
    """Name of the archive.org item that holds the dumps of a snapshot."""
    return f"ol_dump_{snapshot.isoformat()}"


def dump_file_name(dump: str, snapshot: date) -> str:
    """File name of a dump, the same at the source and in the raw layer."""
    return f"ol_dump_{dump}_{snapshot.isoformat()}.txt.gz"


def raw_key(dump: str, snapshot: date) -> str:
    """Key of a dump in the raw layer."""
    return f"raw/openlibrary/{snapshot.isoformat()}/{dump_file_name(dump, snapshot)}"


def latest_snapshot(session: requests.Session, openlibrary_url: str) -> date:
    """Date of the latest snapshot, read from the redirect of the ``latest`` address.

    ``latest`` points to another file every month. It is resolved once per run, so all
    the dumps of a run belong to the same snapshot.
    """
    url = f"{openlibrary_url.rstrip('/')}/data/ol_dump_authors_latest.txt.gz"
    response = _get(session, url, allow_redirects=False)
    location = response.headers.get("Location", "")
    match = re.search(r"/ol_dump_(\d{4}-\d{2}-\d{2})/", location)
    if match is None:
        raise DownloadError(f"{url}: no dated dump in the redirect ({location or 'none'})")
    return date.fromisoformat(match.group(1))


def source_files(session: requests.Session, archive_url: str, snapshot: date) -> dict:
    """The files of a snapshot by name, with the checksums archive.org publishes.

    Raises:
        DownloadError: the answer is not JSON, for example a maintenance page.
    """
    base = archive_url.rstrip("/")
    item = item_name(snapshot)
    url = f"{base}/metadata/{item}"
    try:
        listing = _get(session, url).json()
    except requests.JSONDecodeError as exc:
        raise DownloadError(f"{url}: the answer is not JSON, try again later") from exc
    return {
        file["name"]: SourceFile(
            name=file["name"],
            url=f"{base}/download/{item}/{file['name']}",
            size_bytes=int(file["size"]),
            sha1=file["sha1"],
            # The same moment as the Last-Modified header of the file, in Unix seconds.
            last_modified=datetime.fromtimestamp(int(file["mtime"]), UTC),
        )
        for file in listing.get("files", [])  # an unknown item is answered with {}
        # The files that describe the item itself have no size or SHA-1.
        if "size" in file and "sha1" in file
    }


def parse_min_speed(value: str) -> MinSpeed:
    """Minimum download speed, from ``OPENLIBRARY_MIN_SPEED_KB`` (1 KB = 1000 bytes).

    Raises:
        ValueError: not a finite number, zero or more. Zero accepts any speed.
    """
    kilobytes = float(value)
    if not 0 <= kilobytes < math.inf:
        raise ValueError(f"OPENLIBRARY_MIN_SPEED_KB must be zero or more, got {value}")
    return MinSpeed(bytes_per_second=kilobytes * 1000)


def load_dump(
    session: requests.Session,
    client: BaseClient,
    bucket: str,
    key: str,
    source: SourceFile,
    work_dir: Path,
    min_speed: MinSpeed,
) -> bool:
    """Bring one dump into the raw layer; False if it was already there.

    Raises:
        ObjectConflictError: the raw layer holds another version of this file. The source
            has published it again: which one to keep is a decision for a person.
    """
    stored = object_metadata(client, bucket, key)
    if stored is not None:
        if stored.get("source-sha1") != source.sha1:
            raise ObjectConflictError(
                f"s3://{bucket}/{key} was stored from a file with SHA-1 "
                f"{stored.get('source-sha1')}, the source now publishes {source.sha1}"
            )
        logger.info("Skipping %s: already in s3://%s/%s", source.name, bucket, key)
        return False

    logger.info("Downloading %s (%d bytes)", source.url, source.size_bytes)
    local = work_dir / source.name
    result = download_file(
        session,
        source.url,
        local,
        expected_sha1=source.sha1,
        resume=True,
        chunk_size=CHUNK_SIZE,
        min_speed=min_speed,
    )
    written = upload_if_absent(
        client,
        bucket,
        key,
        local,
        result.sha256,
        metadata={"source-sha1": source.sha1, "source-url": source.url},
    )
    # Only now: until the upload is complete, the local copy saves a second download.
    local.unlink(missing_ok=True)
    return written


def _get(session: requests.Session, url: str, *, allow_redirects: bool = True) -> requests.Response:
    """A small request made before any work. Not retried: running again costs nothing."""
    try:
        response = session.get(url, timeout=TIMEOUT, allow_redirects=allow_redirects)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise SourceUnavailableError(f"{url}: {exc}") from exc
    return response


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns the process exit code: 0 on success, 1 on error."""
    parser = argparse.ArgumentParser(description="Load the Open Library dumps into raw/.")
    parser.add_argument(
        "dumps",
        nargs="*",
        metavar="DUMP",
        help=f"dumps to load, among {', '.join(DUMPS)} (default: {' '.join(DEFAULT_DUMPS)})",
    )
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        help="snapshot date, YYYY-MM-DD (default: the latest one)",
    )
    args = parser.parse_args(argv)
    dumps = args.dumps or DEFAULT_DUMPS
    if unknown := [dump for dump in dumps if dump not in DUMPS]:
        parser.error(f"unknown dump: {', '.join(unknown)} (choose from {', '.join(DUMPS)})")

    try:
        data_dir = require_path("DATA_DIR", environ)
        openlibrary_url = require_env("OPENLIBRARY_URL", environ)
        archive_url = require_env("ARCHIVE_URL", environ)
        user_agent = require_env("HTTP_USER_AGENT", environ)
        min_speed = parse_min_speed(require_env("OPENLIBRARY_MIN_SPEED_KB", environ))
        storage = s3_settings(environ)
    except (SettingError, ValueError) as exc:
        logger.error("%s", exc)
        return 1

    client = s3_client(storage)
    with requests.Session() as session:
        session.headers["User-Agent"] = user_agent
        try:
            snapshot = args.date or latest_snapshot(session, openlibrary_url)
            available = source_files(session, archive_url, snapshot)
            # Every file is looked up before the first download: a missing one must not
            # be discovered after an hour.
            sources = {}
            for dump in dumps:
                name = dump_file_name(dump, snapshot)
                if name not in available:
                    raise NotFoundError(f"{name} is not in the item {item_name(snapshot)}")
                sources[dump] = available[name]

            work_dir = data_dir / "downloads" / "openlibrary" / snapshot.isoformat()
            for dump, source in sources.items():
                key = raw_key(dump, snapshot)
                load_dump(session, client, storage.bucket, key, source, work_dir, min_speed)
        except (DownloadError, ObjectStorageError, BotoCoreError, ClientError) as exc:
            logger.error("Dumps not loaded: %s", exc)
            return 1

    logger.info("Snapshot %s in the raw layer: %s", snapshot, ", ".join(sources))
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
