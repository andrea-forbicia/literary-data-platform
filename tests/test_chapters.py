import re

import pandas as pd
import pytest

from literary_data_platform.ai.chapters import (
    GENERIC_CHAPTER_PATTERN,
    Chapter,
    ChapterError,
    ChapterRule,
    check_chapters,
    clean_heading,
    find_chapters,
    parse_chapter_rules,
    read_chapter_rules,
)
from literary_data_platform.config import load_env_file, require_path
from literary_data_platform.ingestion.gutenberg_texts import read_books
from literary_data_platform.transform.gutenberg_texts import latest_texts_snapshot

FILLER = "Some text of the chapter. " * 60  # more than MIN_FIRST_CHAPTER_CHARS


def rule(expected=2, **kwargs) -> ChapterRule:
    return ChapterRule(ebook_id=1, title="Test", expected_chapters=expected, **kwargs)


def book(*sections: str) -> str:
    return "\n\n".join(sections)


# --- generic headings -----------------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "CHAPTER I.",
        "Chapter 1  Mr. Sherlock Holmes",
        "CHAPTER I      The Period",
        "                            Chapter I.]",  # inside an illustration (1342)
        "_Chapter I_",  # italics (41286)
        "CHAPTER THE LAST",
        "_Chapter the Last_",
        "CONCLUSION",
        "THE EPILOGUE",
    ],
)
def test_generic_pattern_matches_the_real_headings(line):
    assert re.fullmatch(GENERIC_CHAPTER_PATTERN, line, flags=re.MULTILINE)


@pytest.mark.parametrize(
    "line",
    [
        "Chapters of this book are short.",
        "CHAPTERS",
        "  He read the chapter I gave him.",  # not at the start of the line
        "The conclusion was obvious.",
    ],
)
def test_generic_pattern_ignores_ordinary_lines(line):
    assert not re.fullmatch(GENERIC_CHAPTER_PATTERN, line, flags=re.MULTILINE)


def test_clean_heading_removes_italics_brackets_and_spaces():
    assert clean_heading("   _Chapter   I_ ]") == "Chapter I"


# --- splitting ------------------------------------------------------------------------


def test_the_table_of_contents_is_skipped():
    text = book(
        "CONTENTS",
        "CHAPTER I.",
        "CHAPTER II.",  # contents entries: a few characters apart
        "CHAPTER I.",
        FILLER,
        "CHAPTER II.",
        FILLER,
    )
    chapters = find_chapters(text, rule())
    assert [c.heading for c in chapters] == ["CHAPTER I.", "CHAPTER II."]
    assert all(c.text.strip() == FILLER.strip() for c in chapters)


def test_a_long_last_contents_entry_does_not_start_the_body():
    # Real case (74): the last contents entry is followed by a long list of
    # illustrations, but it is not numbered I, so the body starts later.
    text = book("CHAPTER I.", "CHAPTER XXXV.", FILLER, "CHAPTER I.", FILLER, "CHAPTER II.", "x")
    chapters = find_chapters(text, rule())
    assert [c.heading for c in chapters] == ["CHAPTER I.", "CHAPTER II."]


def test_chapters_get_the_division_they_belong_to():
    text = book(
        "VOLUME I.",
        "VOLUME II.",  # contents
        "VOLUME I",
        "CHAPTER I",
        FILLER,
        "VOLUME II",
        "CHAPTER I",
        FILLER,
    )
    chapters = find_chapters(text, rule(part_pattern=r"^VOLUME [IVX]+\.?$"))
    assert [c.label for c in chapters] == ["VOLUME I, CHAPTER I", "VOLUME II, CHAPTER I"]
    assert "VOLUME II" not in chapters[0].text  # a division heading ends the chapter


def test_numbers_count_chapters_across_divisions():
    text = book("PART I.", "CHAPTER I.", FILLER, "PART II.", "CHAPTER I.", FILLER)
    chapters = find_chapters(text, rule(part_pattern=r"^PART [IVX]+\.$"))
    assert [c.number for c in chapters] == [1, 2]


def test_a_book_pattern_replaces_the_generic_one():
    # The Time Machine (35): roman numerals alone; contents lines carry a title.
    text = book("I Introduction", "II The Machine", "I.", FILLER, "II.", FILLER)
    chapters = find_chapters(text, rule(chapter_pattern=r"^[ \t]*([IVXLC]+)\.[ \t]*$"))
    assert [c.label for c in chapters] == ["I.", "II."]


def test_without_a_first_chapter_the_split_fails():
    with pytest.raises(ChapterError, match="no chapter numbered I"):
        find_chapters(book("CHAPTER II.", FILLER), rule())


def test_check_chapters_reports_a_different_count():
    chapters = [Chapter(1, None, "CHAPTER I.", "text")]
    with pytest.raises(ChapterError, match="expected 2 chapters, found 1"):
        check_chapters(chapters, rule(expected=2))


# --- rules file -----------------------------------------------------------------------


def test_parse_chapter_rules_uses_the_generic_pattern_when_empty():
    text = "ebook_id,author,title,expected_chapters,chapter_pattern,part_pattern\n7,A,B,3,,\n"
    parsed = parse_chapter_rules(text)[7]
    assert parsed.chapter_pattern == GENERIC_CHAPTER_PATTERN
    assert parsed.part_pattern is None
    assert parsed.expected_chapters == 3


def test_every_rag_book_has_a_rule_with_valid_patterns():
    rules = read_chapter_rules()
    assert set(rules) == {b.ebook_id for b in read_books()}
    for book_rule in rules.values():
        assert book_rule.expected_chapters > 0
        # Group 1 must be the chapter number: it is how the body start is found.
        assert re.compile(book_rule.chapter_pattern).groups >= 1
        if book_rule.part_pattern:
            re.compile(book_rule.part_pattern)


# --- real texts -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def real_texts():
    load_env_file()
    try:
        data_dir = require_path("DATA_DIR")
        snapshot = latest_texts_snapshot(data_dir)
    except Exception as exc:  # no data on this machine (CI): skip
        pytest.skip(f"no staged texts: {exc}")
    path = data_dir / "staging" / "gutenberg" / snapshot.isoformat() / "texts.parquet"
    if not path.is_file():
        pytest.skip(f"no staged texts at {path}")
    return pd.read_parquet(path).set_index("ebook_id")["text"]


@pytest.mark.data
@pytest.mark.parametrize("ebook_id", sorted(read_chapter_rules()))
def test_real_book_has_the_expected_chapters(real_texts, ebook_id):
    book_rule = read_chapter_rules()[ebook_id]
    check_chapters(find_chapters(real_texts[ebook_id], book_rule), book_rule)
