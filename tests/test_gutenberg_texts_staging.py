from datetime import date

import pandas as pd
import pytest

from literary_data_platform.ingestion.gutenberg_texts import texts_dir
from literary_data_platform.transform.gutenberg_catalog import staging_dir
from literary_data_platform.transform.gutenberg_texts import (
    TextFormatError,
    build_texts_table,
    extract_body,
    latest_texts_snapshot,
    main,
    normalize_newlines,
    parse_file_name,
    stage_text,
)

SNAPSHOT = date(2026, 12, 8)

# A recent curated file: only the markers around the book (as 1342-0.txt).
RECENT = (
    "*** START OF THE PROJECT GUTENBERG EBOOK 1342 ***\n\n\n\n"
    "                            [Illustration:\n"
    "It is a truth universally acknowledged.\n\n\n"
    "*** END OF THE PROJECT GUTENBERG EBOOK 1342 ***\n"
)

# An older file: header before START, licence after END (as 1837-0.txt).
OLDER = (
    "The Project Gutenberg EBook of The Prince and The Pauper\n\n"
    "Character set encoding: UTF-8\n\n"
    "*** START OF THIS PROJECT GUTENBERG EBOOK PRINCE AND THE PAUPER ***\n\n"
    "In the ancient city of London.\n\n"
    "*** END OF THIS PROJECT GUTENBERG EBOOK PRINCE AND THE PAUPER ***\n\n"
    "***** This file should be named 1837-0.txt or 1837-0.zip *****\n"
    "Section 1. General Terms of Use and Redistributing Project Gutenberg-tm\n"
)


def write_text(folder, name, data: bytes):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(data)
    return path


# --- names and line endings -----------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("1342-0.txt", (1342, "utf-8-sig")),
        ("8954-8.txt", (8954, "cp1252")),
        ("8602.txt", (8602, "ascii")),
    ],
)
def test_parse_file_name_gives_id_and_encoding(name, expected):
    assert parse_file_name(name) == expected


@pytest.mark.parametrize("name", ["pg1342.txt", "1342-5.txt", "1342-0.txt.lock"])
def test_parse_file_name_rejects_other_names(name):
    with pytest.raises(TextFormatError, match="unexpected"):
        parse_file_name(name)


def test_normalize_newlines_turns_crlf_and_cr_into_lf():
    assert normalize_newlines("a\r\nb\rc\n") == "a\nb\nc\n"


# --- markers --------------------------------------------------------------------------


def test_extract_body_of_a_recent_file_keeps_the_indentation_of_the_first_line():
    body = extract_body(RECENT)
    assert body.text.startswith("                            [Illustration:")
    assert body.text.endswith("universally acknowledged.")


def test_extract_body_of_an_older_file_drops_header_and_licence():
    body = extract_body(OLDER)
    assert body.text == "In the ancient city of London."
    assert OLDER[: body.header_chars_removed].endswith("PRINCE AND THE PAUPER ***")
    assert OLDER[-body.footer_chars_removed :].startswith("*** END OF THIS")


def test_extract_body_counts_nothing_removed_outside_the_markers_of_a_recent_file():
    body = extract_body(RECENT)
    marker = "*** START OF THE PROJECT GUTENBERG EBOOK 1342 ***"
    assert body.header_chars_removed == len(marker)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("no markers at all\n", "one START marker, found 0"),
        (RECENT + RECENT, "one START marker, found 2"),
        ("*** START OF THE PROJECT GUTENBERG EBOOK 1 ***\ntext\n", "one END marker, found 0"),
        (
            "*** END OF THE PROJECT GUTENBERG EBOOK 1 ***\n"
            "*** START OF THE PROJECT GUTENBERG EBOOK 1 ***\n",
            "END marker comes before",
        ),
        (
            "*** START OF THE PROJECT GUTENBERG EBOOK 1 ***\n\n  \n"
            "*** END OF THE PROJECT GUTENBERG EBOOK 1 ***\n",
            "no text between",
        ),
    ],
)
def test_extract_body_refuses_to_guess(text, message):
    with pytest.raises(TextFormatError, match=message):
        extract_body(text)


def test_a_marker_quoted_inside_a_line_is_not_a_marker():
    text = RECENT.replace("truth", "truth, said *** START OF THE PROJECT GUTENBERG EBOOK ***")
    assert "said ***" in extract_body(text).text


# --- one file -------------------------------------------------------------------------


def test_stage_text_removes_bom_and_crlf(tmp_path):
    data = b"\xef\xbb\xbf" + OLDER.replace("\n", "\r\n").encode()
    row = stage_text(write_text(tmp_path, "1837-0.txt", data))
    assert row.had_bom and row.had_crlf
    assert row.text == "In the ancient city of London."
    assert "\r" not in row.text and "﻿" not in row.text


def test_stage_text_decodes_8_files_as_windows_1252(tmp_path):
    # 0x92 is a right single quote in Windows-1252, a control character in Latin-1.
    data = RECENT.encode("ascii").replace(b"truth", b"truth\x92s")
    row = stage_text(write_text(tmp_path, "8954-8.txt", data))
    assert "truth’s" in row.text
    assert row.encoding == "cp1252"


def test_stage_text_names_the_file_with_invalid_bytes(tmp_path):
    path = write_text(tmp_path, "1342-0.txt", RECENT.encode("utf-8") + b"\xff")
    with pytest.raises(TextFormatError, match=r"1342-0.txt: not valid utf-8-sig"):
        stage_text(path)


def test_stage_text_names_the_file_without_markers(tmp_path):
    path = write_text(tmp_path, "35-0.txt", b"just text\n")
    with pytest.raises(TextFormatError, match="35-0.txt: expected one START"):
        stage_text(path)


# --- table and command line -----------------------------------------------------------


def test_build_texts_table_reads_only_txt_files_sorted_by_id(tmp_path):
    write_text(tmp_path, "1837-0.txt", OLDER.encode())
    write_text(tmp_path, "1342-0.txt", RECENT.encode())
    write_text(tmp_path, "8954-0.txt.lock", b"")  # left by the downloader
    table = build_texts_table(tmp_path)
    assert table["ebook_id"].tolist() == [1342, 1837]
    assert (table["chars"] == table["text"].str.len()).all()


def test_build_texts_table_rejects_two_files_of_the_same_book(tmp_path):
    write_text(tmp_path, "8602-8.txt", RECENT.encode())
    write_text(tmp_path, "8602.txt", RECENT.encode())
    with pytest.raises(TextFormatError, match=r"more than one file for the books \[8602\]"):
        build_texts_table(tmp_path)


def test_latest_texts_snapshot_skips_empty_folders(tmp_path):
    write_text(texts_dir(tmp_path, date(2026, 11, 1)), "1342-0.txt", RECENT.encode())
    write_text(texts_dir(tmp_path, SNAPSHOT), "1342-0.txt.lock", b"")  # no texts
    assert latest_texts_snapshot(tmp_path) == date(2026, 11, 1)


def test_main_writes_texts_parquet_and_is_repeatable(tmp_path):
    write_text(texts_dir(tmp_path, SNAPSHOT), "1342-0.txt", RECENT.encode())
    env = {"DATA_DIR": str(tmp_path)}
    assert main([], environ=env) == 0
    path = staging_dir(tmp_path, SNAPSHOT) / "texts.parquet"
    first = pd.read_parquet(path)
    assert main([], environ=env) == 0
    pd.testing.assert_frame_equal(pd.read_parquet(path), first)


def test_main_fails_on_a_bad_file_and_writes_nothing(tmp_path, caplog):
    folder = texts_dir(tmp_path, SNAPSHOT)
    write_text(folder, "1342-0.txt", RECENT.encode())
    write_text(folder, "35-0.txt", b"no markers\n")
    assert main([], environ={"DATA_DIR": str(tmp_path)}) == 1
    assert "35-0.txt" in caplog.text
    assert not (staging_dir(tmp_path, SNAPSHOT) / "texts.parquet").exists()


def test_main_fails_without_raw_texts(tmp_path, caplog):
    assert main([], environ={"DATA_DIR": str(tmp_path)}) == 1
    assert "no raw texts" in caplog.text
