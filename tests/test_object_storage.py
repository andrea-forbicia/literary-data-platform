import hashlib
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from literary_data_platform.config import MissingSettingError
from literary_data_platform.object_storage import (
    ObjectConflictError,
    ObjectStorageError,
    s3_settings,
    upload_if_absent,
)

MIB = 1024 * 1024
PART_SIZE = 5 * MIB  # the smallest part S3 accepts
ENVIRON = {
    "S3_ENDPOINT_URL": "http://127.0.0.1:8333",
    "S3_ACCESS_KEY_ID": "key",
    "S3_SECRET_ACCESS_KEY": "very-secret",
    "S3_BUCKET": "lake",
}


class ClientWrapper:
    """A real client in which a test replaces single operations."""

    def __init__(self, client, **replaced):
        self._client = client
        self.__dict__.update(replaced)

    def __getattr__(self, name):
        return getattr(self._client, name)


@pytest.fixture
def key():
    return f"raw/{uuid.uuid4().hex}/dump.txt.gz"


def make_file(folder, body: bytes, name: str = "dump.txt.gz"):
    path = folder / name
    path.write_bytes(body)
    return path, hashlib.sha256(body).hexdigest()


def read(s3, bucket, key) -> bytes:
    return s3.get_object(Bucket=bucket, Key=key)["Body"].read()


def unfinished_uploads(s3, bucket, key) -> list[dict]:
    uploads = s3.list_multipart_uploads(Bucket=bucket).get("Uploads", [])
    return [upload for upload in uploads if upload["Key"] == key]


def test_settings_come_from_the_environment():
    assert s3_settings(ENVIRON).bucket == "lake"


@pytest.mark.parametrize("name", ENVIRON)
def test_missing_setting_is_an_error(name):
    environ = {k: v for k, v in ENVIRON.items() if k != name}

    with pytest.raises(MissingSettingError, match=name):
        s3_settings(environ)


def test_secret_is_not_printed():
    assert "very-secret" not in repr(s3_settings(ENVIRON))


@pytest.mark.integration
@pytest.mark.parametrize(
    "body",
    [b"", b"small", b"x" * PART_SIZE, b"x" * PART_SIZE + b"the last part"],
    ids=["empty", "one small part", "exactly one part", "two parts"],
)
def test_stores_the_file(s3, test_bucket, key, tmp_path, body):
    path, sha256 = make_file(tmp_path, body)

    assert upload_if_absent(s3, test_bucket, key, path, sha256, part_size=PART_SIZE) is True

    assert read(s3, test_bucket, key) == body
    assert s3.head_object(Bucket=test_bucket, Key=key)["Metadata"] == {"sha256": sha256}
    assert unfinished_uploads(s3, test_bucket, key) == []


@pytest.mark.integration
def test_second_run_skips_the_same_content(s3, test_bucket, key, tmp_path):
    path, sha256 = make_file(tmp_path, b"dump")
    upload_if_absent(s3, test_bucket, key, path, sha256)

    def no_upload(**kwargs):
        raise AssertionError("a second upload was started")

    client = ClientWrapper(s3, create_multipart_upload=no_upload)

    assert upload_if_absent(client, test_bucket, key, path, sha256) is False


@pytest.mark.integration
def test_file_deleted_by_another_run_is_a_clear_error(s3, test_bucket, key, tmp_path):
    path, sha256 = make_file(tmp_path, b"dump")
    path.unlink()

    with pytest.raises(ObjectStorageError, match="deleted by another run"):
        upload_if_absent(s3, test_bucket, key, path, sha256)
    assert unfinished_uploads(s3, test_bucket, key) == []


@pytest.mark.integration
def test_different_content_is_an_error_and_is_not_overwritten(s3, test_bucket, key, tmp_path):
    upload_if_absent(s3, test_bucket, key, *make_file(tmp_path, b"first"))

    with pytest.raises(ObjectConflictError, match="already exists"):
        upload_if_absent(s3, test_bucket, key, *make_file(tmp_path, b"second"))

    assert read(s3, test_bucket, key) == b"first"


@pytest.mark.integration
def test_only_one_of_many_simultaneous_uploads_writes(s3, test_bucket, key, tmp_path):
    # Every upload finds the key free and sends its parts. The barrier then releases the
    # final calls together: only the condition checked by the server can choose a winner.
    runs = 4
    barrier = threading.Barrier(runs, timeout=30)

    def complete_together(**kwargs):
        barrier.wait()
        return s3.complete_multipart_upload(**kwargs)

    client = ClientWrapper(s3, complete_multipart_upload=complete_together)
    path, sha256 = make_file(tmp_path, b"dump")

    with ThreadPoolExecutor(runs) as pool:
        futures = [
            pool.submit(upload_if_absent, client, test_bucket, key, path, sha256)
            for _ in range(runs)
        ]
        written = [future.result() for future in futures]

    assert sorted(written) == [False, False, False, True]
    assert read(s3, test_bucket, key) == b"dump"
    assert unfinished_uploads(s3, test_bucket, key) == []


@pytest.mark.integration
def test_interrupted_upload_leaves_nothing_behind(s3, test_bucket, key, tmp_path):
    def interrupted_at_second_part(**kwargs):
        if kwargs["PartNumber"] == 2:
            assert len(unfinished_uploads(s3, test_bucket, key)) == 1
            raise KeyboardInterrupt
        return s3.upload_part(**kwargs)

    client = ClientWrapper(s3, upload_part=interrupted_at_second_part)
    path, sha256 = make_file(tmp_path, b"x" * (PART_SIZE + 1))

    with pytest.raises(KeyboardInterrupt):
        upload_if_absent(client, test_bucket, key, path, sha256, part_size=PART_SIZE)

    assert unfinished_uploads(s3, test_bucket, key) == []
    assert "Contents" not in s3.list_objects_v2(Bucket=test_bucket, Prefix=key)


@pytest.mark.integration
def test_file_that_does_not_match_its_checksum_is_not_stored(s3, test_bucket, key, tmp_path):
    path, _ = make_file(tmp_path, b"changed after the download")

    with pytest.raises(ObjectStorageError, match="has changed"):
        upload_if_absent(s3, test_bucket, key, path, "0" * 64)

    assert "Contents" not in s3.list_objects_v2(Bucket=test_bucket, Prefix=key)
