import logging
from datetime import date

import pytest
import requests
import responses

from literary_data_platform.ingestion.download import SourceUnavailableError
from literary_data_platform.ingestion.gutenberg import SnapshotDateError
from literary_data_platform.ingestion.gutenberg_texts import (
    Book,
    Pacer,
    TextNotFoundError,
    download_text,
    download_texts,
    main,
    mirror_folder,
    parse_books,
    parse_delay,
    read_books,
    text_url,
    texts_dir,
)
from literary_data_platform.raw_layer import file_names, snapshot_prefix

MIRROR = "https://mirror.example.org"
TODAY = date(2026, 12, 8)
LAST_WEEK = date(2026, 12, 1)
UTF8_TEXT = "Lady Audley’s Secret — chapter I".encode()
LATIN1_TEXT = "Café, señora".encode("latin-1")
BRADDON = Book(8954, "Mary Elizabeth Braddon", "Lady Audley's Secret")
AUSTEN = Book(1342, "Jane Austen", "Pride and Prejudice")


def raw_key(name: str, snapshot: date) -> str:
    return snapshot_prefix("gutenberg", snapshot) + "texts/" + name


def url(ebook_id: int, name: str) -> str:
    return text_url(MIRROR, ebook_id, name)


@pytest.fixture
def mocked():
    with responses.RequestsMock() as rsps:
        yield rsps


@pytest.fixture
def waits():
    return []


@pytest.fixture
def pacer(waits):
    return Pacer(2.0, waits.append)


def env(tmp_path) -> dict[str, str]:
    return {
        "DATA_DIR": str(tmp_path),
        "GUTENBERG_MIRROR_URL": MIRROR,
        "GUTENBERG_DELAY_SECONDS": "2",
        "HTTP_USER_AGENT": "literary-data-platform/test",
    }


@pytest.mark.parametrize(
    ("ebook_id", "folder"),
    [
        (1, "0/1"),  # one digit: under "0", checked on the mirror
        (35, "3/35"),
        (98, "9/98"),
        (1342, "1/3/4/1342"),
        (41286, "4/1/2/8/41286"),
    ],
)
def test_mirror_folder_follows_the_digits_of_the_id(ebook_id, folder):
    assert mirror_folder(ebook_id) == folder


def test_mirror_folder_rejects_an_id_below_one():
    with pytest.raises(ValueError, match="start at 1"):
        mirror_folder(0)


def test_text_url_with_or_without_trailing_slash():
    expected = "https://mirror.example.org/1/3/4/1342/1342-0.txt"
    assert text_url(MIRROR, 1342, "1342-0.txt") == expected
    assert text_url(MIRROR + "/", 1342, "1342-0.txt") == expected


def test_texts_wait_for_the_upload_in_the_folder_of_their_date(tmp_path):
    assert (
        texts_dir(tmp_path, TODAY) == tmp_path / "downloads" / "gutenberg" / "2026-12-08" / "texts"
    )


def test_book_list_matches_decisions_d2_and_d15():
    books = read_books()

    assert len(books) == 21
    ids = {book.ebook_id for book in books}
    # D15: the lowest ID among the complete English editions.
    assert {1342, 2852, 730, 76} <= ids
    assert ids.isdisjoint({42671, 3070, 46675, 32325})


def test_duplicate_ids_in_the_book_list_are_refused():
    text = "ebook_id,author,title\n1342,Austen,Pride\n1342,Austen,Pride again\n"

    with pytest.raises(ValueError, match="duplicate"):
        parse_books(text)


def test_first_choice_name_is_downloaded_and_the_others_never_asked(mocked, pacer, tmp_path):
    mocked.get(url(1342, "1342-0.txt"), body=UTF8_TEXT)

    with requests.Session() as session:
        result = download_text(session, MIRROR, tmp_path, 1342, allow_download=True, pacer=pacer)

    assert result.path == tmp_path / "1342-0.txt"
    assert len(mocked.calls) == 1


def test_falls_back_to_the_next_name_on_404(mocked, pacer, waits, tmp_path):
    # Book 8954 has only "8954-8.txt" on the real mirror.
    mocked.get(url(8954, "8954-0.txt"), status=404)
    mocked.get(url(8954, "8954-8.txt"), body=LATIN1_TEXT)

    with requests.Session() as session:
        result = download_text(session, MIRROR, tmp_path, 8954, allow_download=True, pacer=pacer)

    # Stored with its original name and its bytes untouched: the "-8" suffix is the
    # only hint of the encoding, and decoding is the job of staging.
    assert result.path == tmp_path / "8954-8.txt"
    assert result.path.read_bytes() == LATIN1_TEXT
    assert [call.request.url for call in mocked.calls] == [
        url(8954, "8954-0.txt"),
        url(8954, "8954-8.txt"),
    ]
    assert waits == [2.0]  # a pause before the second request too


def test_no_name_found_is_an_error_and_stores_nothing(mocked, pacer, tmp_path):
    for name in ("8954-0.txt", "8954-8.txt", "8954.txt"):
        mocked.get(url(8954, name), status=404)

    with requests.Session() as session, pytest.raises(TextNotFoundError, match="8954"):
        download_text(session, MIRROR, tmp_path, 8954, allow_download=True, pacer=pacer)

    assert not list(tmp_path.glob("*.txt"))


def test_a_book_stored_under_a_fallback_name_is_skipped_without_requests(mocked, pacer, tmp_path):
    # Otherwise every re-run would ask again for "8954-0.txt" and get a 404.
    (tmp_path / "8954-8.txt").write_bytes(LATIN1_TEXT)

    with requests.Session() as session:
        result = download_text(session, MIRROR, tmp_path, 8954, allow_download=True, pacer=pacer)

    assert result.downloaded is False
    assert len(mocked.calls) == 0


def test_another_date_is_refused_for_a_book_not_stored(mocked, pacer, tmp_path):
    with requests.Session() as session, pytest.raises(SnapshotDateError, match="today"):
        download_text(session, MIRROR, tmp_path, 1342, allow_download=False, pacer=pacer)

    assert len(mocked.calls) == 0


def test_requests_are_spaced_but_skipped_books_do_not_wait(mocked, pacer, waits, tmp_path):
    folder = texts_dir(tmp_path, TODAY)
    folder.mkdir(parents=True)
    (folder / "1342-0.txt").write_bytes(UTF8_TEXT)  # already stored
    mocked.get(url(158, "158-0.txt"), body=UTF8_TEXT)
    mocked.get(url(105, "105-0.txt"), body=UTF8_TEXT)
    books = [AUSTEN, Book(158, "Jane Austen", "Emma"), Book(105, "Jane Austen", "Persuasion")]

    with requests.Session() as session:
        report = download_texts(session, MIRROR, tmp_path, TODAY, TODAY, books, pacer)

    assert len(report.stored) == 3
    assert waits == [2.0]  # no pause before the first request, none for the skip


def test_a_failed_book_does_not_stop_the_others(mocked, pacer, tmp_path):
    for name in ("8954-0.txt", "8954-8.txt", "8954.txt"):
        mocked.get(url(8954, name), status=404)
    mocked.get(url(1342, "1342-0.txt"), body=UTF8_TEXT)

    with requests.Session() as session:
        report = download_texts(session, MIRROR, tmp_path, TODAY, TODAY, [BRADDON, AUSTEN], pacer)

    assert [book for book, _ in report.stored] == [AUSTEN]
    assert [book for book, _ in report.failed] == [BRADDON]


def test_an_unavailable_mirror_stops_the_run(mocked, pacer, tmp_path):
    # The maintenance answer of 2026-11-27: retrying would mean waiting 6 hours, and
    # every other book would fail the same way.
    mocked.get(url(8954, "8954-0.txt"), status=503, headers={"Retry-After": "21600"})

    with requests.Session() as session, pytest.raises(SourceUnavailableError):
        download_texts(session, MIRROR, tmp_path, TODAY, TODAY, [BRADDON, AUSTEN], pacer)

    assert len(mocked.calls) == 1


@pytest.mark.integration
def test_main_stores_the_texts_and_a_second_run_asks_nothing(
    s3, gutenberg_bucket, s3_environ, mocked, waits, tmp_path
):
    # Stored under its second name: the next run must not ask for "8954-0.txt" again.
    mocked.get(url(8954, "8954-0.txt"), status=404)
    mocked.get(url(8954, "8954-8.txt"), body=LATIN1_TEXT)
    environ = env(tmp_path) | s3_environ

    assert main([], environ, lambda: TODAY, [BRADDON], waits.append) == 0
    assert main([], environ, lambda: TODAY, [BRADDON], waits.append) == 0

    stored = s3.get_object(Bucket=gutenberg_bucket, Key=raw_key("8954-8.txt", TODAY))
    assert stored["Body"].read() == LATIN1_TEXT
    assert list(texts_dir(tmp_path, TODAY).glob("*.txt")) == []
    assert len(mocked.calls) == 2
    assert mocked.calls[0].request.headers["User-Agent"] == "literary-data-platform/test"


@pytest.mark.integration
def test_main_fails_when_a_book_is_missing(
    s3, gutenberg_bucket, s3_environ, mocked, waits, tmp_path, caplog
):
    for name in ("8954-0.txt", "8954-8.txt", "8954.txt"):
        mocked.get(url(8954, name), status=404)
    mocked.get(url(1342, "1342-0.txt"), body=UTF8_TEXT)

    with caplog.at_level(logging.INFO):
        exit_code = main(
            [], env(tmp_path) | s3_environ, lambda: TODAY, [BRADDON, AUSTEN], waits.append
        )

    assert exit_code == 1
    assert "1 stored" in caplog.text and "1 failed" in caplog.text
    assert file_names(s3, gutenberg_bucket, "gutenberg", TODAY) == {"texts/1342-0.txt"}


@pytest.mark.integration
def test_main_on_a_past_date_only_uploads_what_is_on_the_disk(
    s3, gutenberg_bucket, s3_environ, mocked, tmp_path
):
    folder = texts_dir(tmp_path, LAST_WEEK)
    folder.mkdir(parents=True)
    (folder / "1342-0.txt").write_bytes(UTF8_TEXT)

    environ = env(tmp_path) | s3_environ

    assert main(["--date", "2026-12-01"], environ, lambda: TODAY, [AUSTEN]) == 0
    assert main(["--date", "2026-12-01"], environ, lambda: TODAY, [BRADDON]) == 1
    assert file_names(s3, gutenberg_bucket, "gutenberg", LAST_WEEK) == {"texts/1342-0.txt"}
    assert len(mocked.calls) == 0


def test_main_fails_cleanly_when_a_setting_is_missing(mocked, tmp_path, caplog):
    settings = env(tmp_path)
    del settings["HTTP_USER_AGENT"]

    with caplog.at_level(logging.ERROR):
        exit_code = main([], settings, lambda: TODAY, [AUSTEN])

    assert exit_code == 1
    assert "HTTP_USER_AGENT" in caplog.text
    assert len(mocked.calls) == 0


@pytest.mark.parametrize("value", ["-1", "nan", "inf", "two"])
def test_a_delay_that_is_not_a_number_of_seconds_is_refused(value):
    with pytest.raises(ValueError):
        parse_delay(value)
