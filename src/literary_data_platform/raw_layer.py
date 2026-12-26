"""The raw layer: files as they arrived, by source and snapshot, closed by a manifest.

Every source has the same layout in the object storage (decisions D39 and D40)::

    s3://$S3_BUCKET/raw/<source>/<YYYY-MM-DD>/<file>
    s3://$S3_BUCKET/raw/<source>/<YYYY-MM-DD>/manifest.json

The manifest is written once, when the snapshot is complete, so its presence means that
the files can be read. Its content never depends on the moment of the run: writing it
again gives the same bytes and is a skip.
"""

from __future__ import annotations

import hashlib
import json
import logging
import tempfile
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

from botocore.client import BaseClient

from literary_data_platform.ingestion.download import DownloadResult
from literary_data_platform.object_storage import (
    ObjectStorageError,
    head_object,
    upload_if_absent,
)

logger = logging.getLogger(__name__)

MANIFEST_NAME = "manifest.json"


class IncompleteSnapshotError(ObjectStorageError):
    """The snapshot does not have all its files, or has no manifest yet."""


def snapshot_prefix(source: str, snapshot: date) -> str:
    """Start of the keys of a snapshot, such as ``raw/gutenberg/2026-12-08/``."""
    return f"raw/{source}/{snapshot.isoformat()}/"


def manifest_key(source: str, snapshot: date) -> str:
    """Key of the manifest of a snapshot."""
    return snapshot_prefix(source, snapshot) + MANIFEST_NAME


def utc_text(moment: datetime) -> str:
    """ISO 8601 in UTC, to the second, such as ``2026-12-03T11:08:07Z``."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _keys(client: BaseClient, bucket: str, prefix: str) -> Iterator[str]:
    """Every key that starts with ``prefix`` (the server sends at most 1,000 at a time)."""
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            yield item["Key"]


def file_names(client: BaseClient, bucket: str, source: str, snapshot: date) -> set[str]:
    """Names of the stored files of a snapshot, relative to its prefix."""
    prefix = snapshot_prefix(source, snapshot)
    return {key.removeprefix(prefix) for key in _keys(client, bucket, prefix)}


def latest_snapshot(client: BaseClient, bucket: str, source: str) -> date:
    """The most recent snapshot date of a source, complete or not.

    It is not checked for completeness here: ``read_files`` refuses a snapshot without a
    manifest. Falling back on an older complete one would use old data silently.

    Raises:
        ObjectStorageError: the source has no snapshot.
    """
    prefix = f"raw/{source}/"
    snapshots = set()
    for key in _keys(client, bucket, prefix):
        try:
            snapshots.add(date.fromisoformat(key.removeprefix(prefix).split("/")[0]))
        except ValueError:
            continue  # not a snapshot
    if not snapshots:
        raise ObjectStorageError(f"no snapshot in s3://{bucket}/{prefix}")
    return max(snapshots)


def store_download(client: BaseClient, bucket: str, key: str, result: DownloadResult) -> bool:
    """Move a downloaded file from the local disk into the raw layer.

    Returns:
        True if this call wrote the object, False if the same content was already there.
    """
    metadata = {"source-url": result.url}
    if result.last_modified is not None:
        metadata["source-last-modified"] = utc_text(result.last_modified)
    written = upload_if_absent(client, bucket, key, result.path, result.sha256, metadata=metadata)
    # Only now: until the upload is complete, the local copy saves a second download.
    result.path.unlink(missing_ok=True)
    return written


def describe_file(client: BaseClient, bucket: str, key: str, name: str) -> dict:
    """Manifest entry of a file stored by ``store_download``.

    ``source_last_modified`` is null when the source did not send it, or when the file was
    downloaded before the project kept it.
    """
    stored = head_object(client, bucket, key)
    if stored is None:
        raise IncompleteSnapshotError(f"s3://{bucket}/{key} does not exist")
    metadata = stored["Metadata"]
    return {
        "name": name,
        "size_bytes": stored["ContentLength"],
        "sha256": metadata["sha256"],
        "source_url": metadata["source-url"],
        "source_last_modified": metadata.get("source-last-modified"),
        "stored_at": utc_text(stored["LastModified"]),
    }


def write_manifest(
    client: BaseClient, bucket: str, source: str, snapshot: date, files: list[dict]
) -> bool:
    """Close a snapshot with its manifest; False if the same one is already there.

    Raises:
        ObjectConflictError: the snapshot already has a different manifest.
    """
    manifest = {"source": source, "snapshot": snapshot.isoformat(), "files": files}
    body = (json.dumps(manifest, indent=2) + "\n").encode()
    sha256 = hashlib.sha256(body).hexdigest()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / MANIFEST_NAME
        path.write_bytes(body)
        return upload_if_absent(client, bucket, manifest_key(source, snapshot), path, sha256)


def read_manifest(client: BaseClient, bucket: str, source: str, snapshot: date) -> dict:
    """The manifest of a snapshot, which proves that the snapshot is complete.

    Raises:
        IncompleteSnapshotError: the snapshot has no manifest.
    """
    key = manifest_key(source, snapshot)
    if head_object(client, bucket, key) is None:
        raise IncompleteSnapshotError(
            f"the {source} snapshot {snapshot} has no manifest in s3://{bucket}: when all its "
            f"files are stored, run make {source}-manifest"
        )
    return json.loads(client.get_object(Bucket=bucket, Key=key)["Body"].read())


def read_files(
    client: BaseClient, bucket: str, source: str, snapshot: date, prefix: str = ""
) -> dict[str, bytes]:
    """Content of the files of a complete snapshot whose name starts with ``prefix``.

    The files to read are the ones in the manifest, and each is compared with its SHA-256.
    Everything is kept in memory: for small files only, not for the Open Library dumps.

    Raises:
        IncompleteSnapshotError: the snapshot has no manifest.
        ObjectStorageError: a file is not the one described by the manifest.
    """
    files = {}
    for entry in read_manifest(client, bucket, source, snapshot)["files"]:
        name = entry["name"]
        if not name.startswith(prefix):
            continue
        file_key = snapshot_prefix(source, snapshot) + name
        content = client.get_object(Bucket=bucket, Key=file_key)["Body"].read()
        if hashlib.sha256(content).hexdigest() != entry["sha256"]:
            raise ObjectStorageError(
                f"s3://{bucket}/{file_key} does not match the SHA-256 of the manifest"
            )
        files[name] = content
    return files
