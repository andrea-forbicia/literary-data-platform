import json
from datetime import date

import pytest

from literary_data_platform.ingestion.gutenberg_manifest import main, snapshot_files
from literary_data_platform.ingestion.gutenberg_texts import Book
from literary_data_platform.object_storage import ObjectStorageError
from literary_data_platform.raw_layer import (
    IncompleteSnapshotError,
    file_names,
    latest_snapshot,
    manifest_key,
    read_files,
    snapshot_prefix,
)

SNAPSHOT = date(2026, 12, 8)
AUSTEN = Book(1342, "Jane Austen", "Pride and Prejudice")
BRADDON = Book(8954, "Mary Elizabeth Braddon", "Lady Audley's Secret")
FILES = {
    "pg_catalog.csv.gz": b"catalogue",
    "texts/1342-0.txt": b"Pride",
    "texts/8954-8.txt": b"Secret",
}


def test_a_complete_snapshot_has_the_catalogue_and_every_book():
    stored = {*FILES, "texts/999-0.txt"}  # a book that is no longer in the list
    assert snapshot_files(stored, [AUSTEN, BRADDON]) == list(FILES)


def test_missing_files_are_all_named():
    with pytest.raises(IncompleteSnapshotError, match="missing: the catalogue, book 8954"):
        snapshot_files({"texts/1342-0.txt"}, [AUSTEN, BRADDON])


@pytest.mark.integration
def test_gutenberg_manifest_is_written_once(s3, gutenberg_bucket, s3_environ, store_snapshot):
    store_snapshot(SNAPSHOT, FILES, manifest=False)

    assert main([], s3_environ, [AUSTEN, BRADDON]) == 0
    key = manifest_key("gutenberg", SNAPSHOT)
    first = s3.get_object(Bucket=gutenberg_bucket, Key=key)
    assert main([], s3_environ, [AUSTEN, BRADDON]) == 0
    second = s3.head_object(Bucket=gutenberg_bucket, Key=key)

    assert second["LastModified"] == first["LastModified"]
    manifest = json.loads(first["Body"].read())
    assert [file["name"] for file in manifest["files"]] == list(FILES)
    # Not sent by the source, or not kept at the time: declared, not invented.
    assert manifest["files"][0]["source_last_modified"] is None


@pytest.mark.integration
def test_incomplete_gutenberg_snapshot_gets_no_manifest(
    s3, gutenberg_bucket, s3_environ, store_snapshot, caplog
):
    store_snapshot(SNAPSHOT, FILES, manifest=False)
    persuasion = Book(105, "Jane Austen", "Persuasion")

    assert main([], s3_environ, [AUSTEN, persuasion]) == 1

    assert "book 105" in caplog.text
    assert file_names(s3, gutenberg_bucket, "gutenberg", SNAPSHOT) == set(FILES)


@pytest.mark.integration
def test_latest_snapshot_ignores_what_is_not_a_date(s3, gutenberg_bucket, store_snapshot):
    store_snapshot(date(2026, 11, 8), FILES)
    store_snapshot(SNAPSHOT, FILES, manifest=False)
    s3.put_object(Bucket=gutenberg_bucket, Key="raw/gutenberg/notes/a.txt", Body=b"x")

    assert latest_snapshot(s3, gutenberg_bucket, "gutenberg") == SNAPSHOT


@pytest.mark.integration
def test_read_files_returns_the_files_of_the_manifest(s3, gutenberg_bucket, store_snapshot):
    store_snapshot(SNAPSHOT, FILES)

    texts = read_files(s3, gutenberg_bucket, "gutenberg", SNAPSHOT, "texts/")

    assert texts == {name: body for name, body in FILES.items() if name.startswith("texts/")}


@pytest.mark.integration
def test_read_files_refuses_a_changed_file(s3, gutenberg_bucket, store_snapshot):
    store_snapshot(SNAPSHOT, FILES)
    key = snapshot_prefix("gutenberg", SNAPSHOT) + "texts/1342-0.txt"
    s3.put_object(Bucket=gutenberg_bucket, Key=key, Body=b"Pr1de")

    with pytest.raises(ObjectStorageError, match="does not match the SHA-256"):
        read_files(s3, gutenberg_bucket, "gutenberg", SNAPSHOT)
