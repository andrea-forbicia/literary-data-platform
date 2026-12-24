"""Close an Open Library snapshot in the raw layer with a manifest.

The manifest is written once, when every dump of the snapshot is stored (decision D39)::

    s3://$S3_BUCKET/raw/openlibrary/<YYYY-MM-DD>/manifest.json

It lists the files with their size, checksums and origin, and its presence means that the
snapshot is complete: the next steps can look for this one object. A missing dump, or one
that the source has published again since, stops the command and nothing is written.

The content depends only on the stored files and on the source, never on the moment of the
run, so running it again gives the same bytes and is a skip. Run it with
``make openlibrary-manifest`` or::

    python -m literary_data_platform.ingestion.openlibrary_manifest [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import tempfile
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import requests
from botocore.client import BaseClient
from botocore.exceptions import BotoCoreError, ClientError

from literary_data_platform.config import SettingError, load_env_file, require_env
from literary_data_platform.ingestion.download import DownloadError
from literary_data_platform.ingestion.openlibrary import (
    DUMPS,
    SourceFile,
    dump_file_name,
    latest_snapshot,
    raw_key,
    source_files,
)
from literary_data_platform.object_storage import (
    ObjectConflictError,
    ObjectStorageError,
    head_object,
    s3_client,
    s3_settings,
    upload_if_absent,
)

logger = logging.getLogger(__name__)


class IncompleteSnapshotError(Exception):
    """Some dumps of the snapshot are not in the raw layer yet."""


def manifest_key(snapshot: date) -> str:
    """Key of the manifest of a snapshot."""
    return f"raw/openlibrary/{snapshot.isoformat()}/manifest.json"


def build_manifest(
    client: BaseClient, bucket: str, snapshot: date, available: Mapping[str, SourceFile]
) -> dict:
    """Describe the stored files of a snapshot, after comparing them with the source.

    Args:
        client: S3 client.
        bucket: name of the bucket.
        snapshot: date of the snapshot.
        available: the files of the snapshot at the source (``source_files``).

    Raises:
        IncompleteSnapshotError: a dump is not stored, or the source does not list it.
        ObjectConflictError: a stored dump is not the one the source publishes now.
    """
    files = []
    missing = []
    for dump in DUMPS:
        name = dump_file_name(dump, snapshot)
        key = raw_key(dump, snapshot)
        stored = head_object(client, bucket, key)
        source = available.get(name)
        if stored is None or source is None:
            missing.append(dump)
            continue
        metadata = stored["Metadata"]
        found = (stored["ContentLength"], metadata.get("source-sha1"))
        if found != (source.size_bytes, source.sha1):
            raise ObjectConflictError(
                f"s3://{bucket}/{key} has size and SHA-1 {found}, "
                f"the source publishes {(source.size_bytes, source.sha1)}"
            )
        files.append(
            {
                "name": name,
                "size_bytes": source.size_bytes,
                "sha256": metadata["sha256"],
                "source_sha1": source.sha1,
                "source_url": source.url,
                "source_last_modified": _utc(source.last_modified),
                "stored_at": _utc(stored["LastModified"]),
            }
        )
    if missing:
        raise IncompleteSnapshotError(
            f"snapshot {snapshot} is not complete, missing: {', '.join(missing)}"
        )
    return {"source": "openlibrary", "snapshot": snapshot.isoformat(), "files": files}


def write_manifest(client: BaseClient, bucket: str, snapshot: date, manifest: dict) -> bool:
    """Store the manifest; False if the same one is already there.

    Raises:
        ObjectConflictError: the snapshot already has a different manifest.
    """
    body = (json.dumps(manifest, indent=2) + "\n").encode()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "manifest.json"
        path.write_bytes(body)
        sha256 = hashlib.sha256(body).hexdigest()
        return upload_if_absent(client, bucket, manifest_key(snapshot), path, sha256)


def _utc(moment: datetime) -> str:
    """ISO 8601 in UTC, to the second, such as ``2026-12-03T11:08:07Z``."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns the process exit code: 0 on success, 1 on error."""
    parser = argparse.ArgumentParser(description="Write the manifest of a complete snapshot.")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        help="snapshot date, YYYY-MM-DD (default: the latest one)",
    )
    args = parser.parse_args(argv)

    try:
        openlibrary_url = require_env("OPENLIBRARY_URL", environ)
        archive_url = require_env("ARCHIVE_URL", environ)
        user_agent = require_env("HTTP_USER_AGENT", environ)
        storage = s3_settings(environ)
    except SettingError as exc:
        logger.error("%s", exc)
        return 1

    client = s3_client(storage)
    with requests.Session() as session:
        session.headers["User-Agent"] = user_agent
        try:
            snapshot = args.date or latest_snapshot(session, openlibrary_url)
            available = source_files(session, archive_url, snapshot)
            manifest = build_manifest(client, storage.bucket, snapshot, available)
            write_manifest(client, storage.bucket, snapshot, manifest)
        except (
            DownloadError,
            IncompleteSnapshotError,
            ObjectStorageError,
            BotoCoreError,
            ClientError,
        ) as exc:
            logger.error("Manifest not written: %s", exc)
            return 1

    logger.info("Snapshot %s is complete: %d files", snapshot, len(manifest["files"]))
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
