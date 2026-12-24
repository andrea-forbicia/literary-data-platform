"""Split the text of a RAG book into chapters (decision D26).

The RAG cites "book, chapter", so every chunk must know its chapter. Chapter headings
are not uniform across the 21 books, so the split uses:

- a generic heading rule for the common cases: ``CHAPTER I.``, ``Chapter 1  Title``,
  ``_Chapter I_`` (italics), ``CHAPTER THE LAST``, ``_Chapter the Last_``,
  ``CONCLUSION``, ``THE EPILOGUE``;
- for the books that do not follow it, a heading pattern in ``rag_books.csv``;
- for the books whose chapter numbers restart inside BOOK, PART or VOLUME divisions, a
  pattern of those divisions, so that the label says which "Chapter I" it is;
- the expected number of chapters of each book, counted by hand on the text, which
  the tests compare with what the split finds.

A table of contents repeats the headings before the text starts. The body starts at
the first heading numbered I (or 1) that is followed by at least
``MIN_FIRST_CHAPTER_CHARS`` characters: in a table of contents the next heading comes
after a few characters. Everything before the body (title page, contents, list of
illustrations) is not a chapter and is not indexed.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from importlib import resources

# Heading of a chapter. Group 1 is the chapter number, when there is one.
GENERIC_CHAPTER_PATTERN = (
    r"^[ \t]*_?(?:CHAPTER|Chapter)[ \t]+([IVXLC]+|\d+)(?![A-Za-z\d])[^\n]*$"
    r"|^[ \t]*_?(?:CHAPTER THE LAST|Chapter the [Ll]ast)(?![A-Za-z\d])[^\n]*$"
    r"|^[ \t]*(?:THE )?(?:CONCLUSION|EPILOGUE)\.?[ \t]*$"
)

# The first chapter of the body must be followed by at least this much text; a table
# of contents entry is followed by the next entry after a few dozen characters.
MIN_FIRST_CHAPTER_CHARS = 1000

_FIRST_NUMBERS = {"I", "1"}
_BOOKS_FILE = "rag_books.csv"


class ChapterError(ValueError):
    """The chapters of a book cannot be found as configured."""


@dataclass(frozen=True)
class ChapterRule:
    """How to split one book, from ``rag_books.csv``."""

    ebook_id: int
    title: str
    expected_chapters: int
    chapter_pattern: str = GENERIC_CHAPTER_PATTERN
    part_pattern: str | None = None


@dataclass(frozen=True)
class Chapter:
    """One chapter of a book."""

    number: int  # position in the book, 1 = first chapter of the body
    part: str | None  # BOOK/PART/VOLUME heading the chapter belongs to, if any
    heading: str  # heading line, cleaned: "CHAPTER III."
    text: str  # text after the heading, up to the next heading

    @property
    def label(self) -> str:
        """Name for citations: ``"VOLUME I, CHAPTER III."`` or ``"CHAPTER III."``."""
        return f"{self.part}, {self.heading}" if self.part else self.heading


def clean_heading(line: str) -> str:
    """A heading line without italics marks, brackets and extra spaces."""
    return " ".join(line.replace("_", " ").replace("]", " ").split())


def find_chapters(text: str, rule: ChapterRule) -> list[Chapter]:
    """Split ``text`` into chapters following ``rule``.

    Raises:
        ChapterError: no heading numbered I (or 1) starts the body.
    """
    headings = list(re.finditer(rule.chapter_pattern, text, flags=re.MULTILINE))
    body_start = _body_start(text, headings)
    headings = [match for match in headings if match.start() >= body_start]
    # All division headings: the last one before a chapter names its division, and
    # the one just before the first chapter is still before the body start.
    parts = list(re.finditer(rule.part_pattern or r"(?!)", text, flags=re.MULTILINE))

    # A chapter ends where the next chapter or division heading of the body starts.
    boundaries = sorted(
        [m.start() for m in headings] + [m.start() for m in parts if m.start() >= body_start]
    )
    chapters = []
    for number, heading in enumerate(headings, start=1):
        end = next((b for b in boundaries if b > heading.start()), len(text))
        part = next((p for p in reversed(parts) if p.start() < heading.start()), None)
        chapters.append(
            Chapter(
                number=number,
                part=clean_heading(part.group(0)) if part else None,
                heading=clean_heading(heading.group(0)),
                text=text[heading.end() : end].strip("\n"),
            )
        )
    return chapters


def _body_start(text: str, headings: list[re.Match[str]]) -> int:
    for index, heading in enumerate(headings):
        following = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        number = heading.group(1) if heading.re.groups else None
        long_enough = following - heading.end() >= MIN_FIRST_CHAPTER_CHARS
        if number in _FIRST_NUMBERS and long_enough:
            return heading.start()
    raise ChapterError("no chapter numbered I or 1 followed by text: check the pattern")


def check_chapters(chapters: list[Chapter], rule: ChapterRule) -> None:
    """Fail if the split did not find the expected number of chapters.

    Raises:
        ChapterError: the count differs: a table of contents counted as chapters, a
            lost heading, or a pattern that no longer matches.
    """
    if len(chapters) != rule.expected_chapters:
        raise ChapterError(
            f"book {rule.ebook_id} ({rule.title}): expected {rule.expected_chapters} "
            f"chapters, found {len(chapters)}"
        )


def parse_chapter_rules(text: str) -> dict[int, ChapterRule]:
    """Chapter rules from the CSV of the RAG books, by ebook ID."""
    rules = {}
    for row in csv.DictReader(io.StringIO(text)):
        ebook_id = int(row["ebook_id"])
        rules[ebook_id] = ChapterRule(
            ebook_id=ebook_id,
            title=row["title"].strip(),
            expected_chapters=int(row["expected_chapters"]),
            chapter_pattern=row["chapter_pattern"].strip() or GENERIC_CHAPTER_PATTERN,
            part_pattern=row["part_pattern"].strip() or None,
        )
    return rules


def read_chapter_rules() -> dict[int, ChapterRule]:
    """Chapter rules of the RAG books, from ``rag_books.csv`` shipped with the package."""
    books_file = resources.files("literary_data_platform.ingestion").joinpath(_BOOKS_FILE)
    return parse_chapter_rules(books_file.read_text(encoding="utf-8"))
