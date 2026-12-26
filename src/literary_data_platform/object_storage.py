"""Write files to the object storage of the data lake, through its S3 API.

An object is written only if its key does not exist yet, so ``raw/`` is never
overwritten and running a load twice is harmless. The check is made by the server
(``If-None-Match: *``) in the same operation that makes the object visible: looking
first and writing afterwards would leave a gap in which another run can write.

Files are sent as a multipart upload: one part in memory at a time, and the object
appears only when the last call completes it, never half-written. The convenient
``upload_file`` of boto3 does not accept ``If-None-Match``, so the three steps (create,
upload the parts, complete) are explicit here.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import boto3
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from literary_data_platform.config import require_env

logger = logging.getLogger(__name__)

# Size of a part, and so the memory used by an upload. S3 allows at most 10,000 parts,
# each of at least 5 MiB except the last: 64 MiB is enough for files up to 625 GiB.
DEFAULT_PART_SIZE = 64 * 1024 * 1024

# The region is part of the request signature, so the client needs one. SeaweedFS has
# no regions: this is the default one of S3.
REGION = "us-east-1"


class ObjectStorageError(Exception):
    """A file could not be stored, or is not there to be read."""


class ObjectConflictError(ObjectStorageError):
    """The key already holds an object with a different content."""


# Everything a call to this module can raise: ours, and the two families of boto3 (no
# answer from the server, and an error answered by the server).
STORAGE_ERRORS = (ObjectStorageError, BotoCoreError, ClientError)


@dataclass(frozen=True)
class S3Settings:
    """Where the object storage is and how to log in."""

    endpoint_url: str
    access_key_id: str
    secret_access_key: str = field(repr=False)  # never in logs or tracebacks
    bucket: str


def s3_settings(environ: Mapping[str, str] | None = None) -> S3Settings:
    """Settings from the ``S3_*`` variables; every one of them is required."""
    return S3Settings(
        endpoint_url=require_env("S3_ENDPOINT_URL", environ),
        access_key_id=require_env("S3_ACCESS_KEY_ID", environ),
        secret_access_key=require_env("S3_SECRET_ACCESS_KEY", environ),
        bucket=require_env("S3_BUCKET", environ),
    )


def s3_client(settings: S3Settings) -> BaseClient:
    """S3 client for the object storage in ``settings``."""
    return boto3.client(
        "s3",
        endpoint_url=settings.endpoint_url,
        aws_access_key_id=settings.access_key_id,
        aws_secret_access_key=settings.secret_access_key,
        region_name=REGION,
        config=Config(
            # http://host/bucket/key instead of http://bucket.host/key, which would need
            # a DNS name for every bucket.
            s3={"addressing_style": "path"},
            # boto3 repeats a failed call by itself, each part on its own.
            retries={"mode": "standard", "max_attempts": 5},
        ),
    )


def upload_if_absent(
    client: BaseClient,
    bucket: str,
    key: str,
    path: Path,
    sha256: str,
    *,
    metadata: Mapping[str, str] | None = None,
    part_size: int = DEFAULT_PART_SIZE,
) -> bool:
    """Store the file ``path`` as ``key``, unless ``key`` already exists.

    Args:
        client: S3 client (``s3_client``).
        bucket: name of the bucket, which must exist.
        key: name of the object.
        path: file to store.
        sha256: SHA-256 of the file. It is saved in the metadata of the object, to
            recognise the same content later without reading it again.
        metadata: other facts to save with the object, such as where it comes from.
        part_size: bytes sent, and kept in memory, at a time.

    Returns:
        True if this call wrote the object, False if the same content was already there.

    Raises:
        ObjectConflictError: the key holds another content. Nothing is overwritten.
        ObjectStorageError: the bytes read from ``path`` do not match ``sha256``, or the
            file is not there any more.
    """
    # Saves a useless upload in the common case. It is not the protection against
    # overwriting: that is the condition in the last call.
    if _same_object_exists(client, bucket, key, sha256):
        logger.info("Skipping %s: s3://%s/%s already exists", path, bucket, key)
        return False

    upload = {"Bucket": bucket, "Key": key}
    created = client.create_multipart_upload(
        **upload, Metadata={**(metadata or {}), "sha256": sha256}
    )
    upload["UploadId"] = created["UploadId"]
    try:
        parts = _upload_parts(client, upload, path, sha256, part_size)
        client.complete_multipart_upload(
            **upload, MultipartUpload={"Parts": parts}, IfNoneMatch="*"
        )
    except BaseException as exc:
        # Also on Ctrl+C: the parts of an unfinished upload take space and are invisible.
        _abort(client, upload)
        if _status(exc) == 412 and _same_object_exists(client, bucket, key, sha256):
            logger.info("Another run has just stored s3://%s/%s", bucket, key)
            return False
        raise
    logger.info("Stored %s as s3://%s/%s", path, bucket, key)
    return True


def _upload_parts(
    client: BaseClient, upload: dict[str, str], path: Path, sha256: str, part_size: int
) -> list[dict]:
    """Send the file in parts; return the list that completes the upload."""
    parts: list[dict] = []
    digest = hashlib.sha256()
    try:
        file = path.open("rb")
    except FileNotFoundError as exc:
        # Another run has stored the same file and deleted the local copy.
        raise ObjectStorageError(f"{path} was deleted by another run: run again") from exc
    with file:
        # An empty file still needs one part, an empty one.
        while (chunk := file.read(part_size)) or not parts:
            number = len(parts) + 1
            sent = client.upload_part(**upload, PartNumber=number, Body=chunk)
            digest.update(chunk)
            # boto3 sends a CRC32 with every part and the server checks it on arrival.
            # The server may want it again to complete the upload.
            checksums = {k: v for k, v in sent.items() if k.startswith("Checksum")}
            parts.append({"PartNumber": number, "ETag": sent["ETag"], **checksums})
    if digest.hexdigest() != sha256:
        raise ObjectStorageError(f"{path} has changed: its SHA-256 is not {sha256}")
    return parts


def object_metadata(client: BaseClient, bucket: str, key: str) -> dict[str, str] | None:
    """Metadata saved with the object ``key``, None if there is no such object."""
    head = head_object(client, bucket, key)
    return None if head is None else head["Metadata"]


def head_object(client: BaseClient, bucket: str, key: str) -> dict | None:
    """Size, date and metadata of the object ``key``, None if there is no such object."""
    try:
        return client.head_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if _status(exc) == 404:
            return None
        raise


def _same_object_exists(client: BaseClient, bucket: str, key: str, sha256: str) -> bool:
    """Whether ``key`` holds the content ``sha256``; error if it holds another one."""
    metadata = object_metadata(client, bucket, key)
    if metadata is None:
        return False
    stored = metadata.get("sha256")
    if stored != sha256:
        raise ObjectConflictError(
            f"s3://{bucket}/{key} already exists with SHA-256 {stored}, not {sha256}"
        )
    return True


def _abort(client: BaseClient, upload: dict[str, str]) -> None:
    """Delete the parts of an unfinished upload, without hiding the original error."""
    try:
        client.abort_multipart_upload(**upload)
    except (BotoCoreError, ClientError) as exc:
        logger.warning("Could not abort the upload of %s: %s", upload["Key"], exc)


def _status(exc: BaseException) -> int | None:
    """HTTP status of an error answered by the server, None for any other error."""
    if isinstance(exc, ClientError):
        return exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return None
