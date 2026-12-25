"""Stage the Project Gutenberg catalogue: clean it and normalise its lists.

Input: the raw catalogue of a complete snapshot (decisions D12 and D40)::

    s3://$S3_BUCKET/raw/gutenberg/<YYYY-MM-DD>/pg_catalog.csv.gz

Output: Parquet files (decision D19), one table each, in the staging folder of the
same snapshot::

    $DATA_DIR/staging/gutenberg/<YYYY-MM-DD>/
        books.parquet             one row per catalogue entry
        authors.parquet           one row per distinct author
        book_authors.parquet      book-author pairs, with role and position
        book_languages.parquet    book-language pairs
        book_subjects.parquet     book-subject pairs
        book_bookshelves.parquet  book-bookshelf pairs

The many-to-many fields become bridge tables (decision D20). The cleaning rules come
from a profile of the real catalogue (step 1.4.1); the main ones:

- Text: invisible format characters (such as right-to-left marks) are removed and
  runs of whitespace become one space.
- Title: the catalogue puts the subtitle on a new line; it goes to ``subtitle``.
- Author: ``Name, years [Role]``. The role is a property of the pair, so it goes to
  ``book_authors`` (``Author`` when missing). The years become ``birth_year`` and
  ``death_year``, negative before Christ, with ``?`` moved to ``years_uncertain``.
  Forms such as ``active 1566`` or ``active 6th century B.C.`` keep only the text.
- Nothing is filtered: entries that are not books (``Type`` such as ``Sound``) stay,
  with their type. Choosing what to use is a curated-layer rule, not a staging one.

Every run rewrites the output of its snapshot, so running it twice gives the same
files. Run it with ``make gutenberg-staging`` or::

    python -m literary_data_platform.transform.gutenberg_catalog [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import io
import logging
import os
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import BinaryIO

import pandas as pd

from literary_data_platform.config import SettingError, load_env_file, require_path
from literary_data_platform.ingestion.gutenberg import CATALOG_FILE_NAME, SOURCE
from literary_data_platform.object_storage import STORAGE_ERRORS, s3_client, s3_settings
from literary_data_platform.raw_layer import latest_snapshot, read_files

logger = logging.getLogger(__name__)

# Separator of the values inside a multi-valued column of the catalogue.
LIST_SEPARATOR = ";"

# Role of an author mention without a role in brackets.
DEFAULT_ROLE = "Author"

# One side of a year range: "1743", "1204?", "428? BCE".
_YEAR = r"(\d{1,4})(\?)?( BCE)?"
# A whole year range, where either side may be missing: "1743-1826", "1950-", "-1931".
_YEAR_RANGE = re.compile(rf"(?:{_YEAR})?-(?:{_YEAR})?")
# Years that are only an approximate period: no birth or death year can be taken.
_YEAR_PERIOD = re.compile(r"(?:active|approximately) .*|\d+(?:st|nd|rd|th) century.*")
# A role at the end of a mention: "Doré, Gustave, 1832-1883 [Illustrator]".
_ROLE = re.compile(r"\s*\[([^\]]+)\]$")
_WHITESPACE = re.compile(r"\s+")


class StagingError(Exception):
    """The staging cannot run, for example because the raw input is missing."""


@dataclass(frozen=True)
class Years:
    """Years parsed from the ``1743-1826`` part of an author mention."""

    birth: int | None
    death: int | None
    uncertain: bool


@dataclass(frozen=True)
class AuthorMention:
    """One author of one book, as written in the ``Authors`` column, parsed."""

    key: str
    name: str
    years_text: str | None
    birth_year: int | None
    death_year: int | None
    years_uncertain: bool
    role: str


def clean_text(value: str) -> str:
    """Remove invisible format characters and collapse whitespace into one space.

    Format characters (Unicode category ``Cf``) are marks such as U+200F, the
    right-to-left mark found in some author names: invisible, but they make two equal
    looking strings different.
    """
    visible = "".join(char for char in value if unicodedata.category(char) != "Cf")
    return _WHITESPACE.sub(" ", visible).strip()


def split_list(value: str) -> list[str]:
    """Values of a multi-valued column, cleaned, without empties or repeats, in order."""
    values = (clean_text(part) for part in value.split(LIST_SEPARATOR))
    return list(dict.fromkeys(part for part in values if part))


def split_title(value: str) -> tuple[str, str | None]:
    """Split a catalogue title into title and subtitle.

    The catalogue writes the subtitle on its own line:
    ``"Lincoln's Gettysburg Address\\nGiven November 19, 1863 ..."``.
    """
    title, _, subtitle = value.strip().partition("\n")
    return clean_text(title), clean_text(subtitle) or None


def _year(digits: str | None, bce: str | None) -> int | None:
    if digits is None:
        return None
    return -int(digits) if bce else int(digits)


def parse_years(text: str) -> Years | None:
    """Years of a range such as ``1743-1826``; None if ``text`` is not a range.

    Years before Christ are negative (``428? BCE-348? BCE`` -> -428, -348). A ``?`` on
    either side makes the range uncertain. A side may be missing: ``1950-`` has no
    death year, ``-1931`` no birth year.
    """
    match = _YEAR_RANGE.fullmatch(text)
    if match is None:
        return None
    birth_digits, birth_doubt, birth_bce, death_digits, death_doubt, death_bce = match.groups()
    if birth_digits is None and death_digits is None:
        return None  # a lone "-"
    return Years(
        birth=_year(birth_digits, birth_bce),
        death=_year(death_digits, death_bce),
        uncertain=bool(birth_doubt or death_doubt),
    )


def parse_author(mention: str) -> AuthorMention:
    """Parse one author mention of the ``Authors`` column.

    The format is ``Name, years [Role]``, with both years and role optional::

        "Jefferson, Thomas, 1743-1826"
        "Doré, Gustave, 1832-1883 [Illustrator]"
        "Homer, active 8th century B.C."
        "Anonymous"

    The last comma-separated part is taken as years only if it is a year range or an
    approximate period (``active ...``): otherwise it belongs to the name, as in
    ``"United States. Army. Armored Division, 4th"``.

    The key identifies the author across books: name and years, without the role,
    which belongs to the book-author pair (decision D20).

    Raises:
        ValueError: the mention is empty.
    """
    text = clean_text(mention)
    role = DEFAULT_ROLE
    role_match = _ROLE.search(text)
    if role_match:
        role = role_match.group(1).strip()
        text = text[: role_match.start()].strip()
    if not text:
        raise ValueError(f"empty author mention: {mention!r}")

    name, years_text, years = text, None, None
    head, separator, tail = text.rpartition(", ")
    if separator:
        years = parse_years(tail)
        if years is not None or _YEAR_PERIOD.fullmatch(tail):
            name, years_text = head, tail

    return AuthorMention(
        key=text,
        name=name,
        years_text=years_text,
        birth_year=years.birth if years else None,
        death_year=years.death if years else None,
        years_uncertain=years.uncertain if years else False,
        role=role,
    )


# Columns the staging reads. A new column in the catalogue is not a problem.
CATALOG_COLUMNS = (
    "Text#",
    "Type",
    "Issued",
    "Title",
    "Language",
    "Authors",
    "Subjects",
    "LoCC",
    "Bookshelves",
)


def read_catalog(source: Path | BinaryIO) -> pd.DataFrame:
    """Read the raw catalogue, every column as text.

    ``keep_default_na=False`` keeps strings such as ``"NA"`` or ``"null"`` as they are:
    by default pandas would turn them into missing values. Empty fields stay empty
    strings, and staging decides what they mean.
    """
    return pd.read_csv(source, dtype=str, keep_default_na=False, compression="gzip")


def _pairs(catalog: pd.DataFrame, column: str, value_name: str) -> pd.DataFrame:
    """Bridge table ``ebook_id, <value_name>`` for a multi-valued column."""
    rows = [
        (ebook_id, value)
        for ebook_id, field in zip(catalog["ebook_id"], catalog[column], strict=True)
        for value in split_list(field)
    ]
    return pd.DataFrame(rows, columns=["ebook_id", value_name]).astype(
        {"ebook_id": "int64", value_name: "str"}
    )


def build_tables(raw: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Build the staging tables from the raw catalogue, as read by ``read_catalog``.

    Raises:
        ValueError: a column is missing, an ebook ID is not an integer or appears twice,
            or an ``Issued`` date is missing or not ``YYYY-MM-DD``. Staging stops instead
            of guessing.
    """
    missing = [column for column in CATALOG_COLUMNS if column not in raw.columns]
    if missing:
        raise ValueError(f"columns missing in the catalogue: {', '.join(missing)}")

    catalog = raw.rename(columns={"Text#": "ebook_id"})
    catalog["ebook_id"] = pd.to_numeric(catalog["ebook_id"], errors="raise").astype("int64")
    duplicates = catalog.loc[catalog["ebook_id"].duplicated(), "ebook_id"].tolist()
    if duplicates:
        raise ValueError(f"duplicate ebook IDs in the catalogue: {duplicates[:10]}")

    # pandas turns an empty date into a missing value without an error; the load would
    # then fail on the NOT NULL column, far from the cause.
    undated = catalog.loc[catalog["Issued"].str.strip() == "", "ebook_id"].tolist()
    if undated:
        raise ValueError(f"ebooks without an Issued date in the catalogue: {undated[:10]}")

    titles = [split_title(value) for value in catalog["Title"]]
    books = pd.DataFrame(
        {
            "ebook_id": catalog["ebook_id"],
            "type": catalog["Type"].map(clean_text),
            "issued": pd.to_datetime(catalog["Issued"], format="%Y-%m-%d").dt.date,
            "title": [title for title, _ in titles],
            "subtitle": [subtitle for _, subtitle in titles],
            "locc": catalog["LoCC"].map(clean_text).replace("", None),
        }
    )

    mentions = [
        (ebook_id, position, parse_author(value))
        for ebook_id, field in zip(catalog["ebook_id"], catalog["Authors"], strict=True)
        for position, value in enumerate(split_list(field), start=1)
    ]
    book_authors = pd.DataFrame(
        [(ebook_id, position, m.key, m.role) for ebook_id, position, m in mentions],
        columns=["ebook_id", "position", "author_key", "role"],
    ).astype({"ebook_id": "int64", "position": "int64", "author_key": "str", "role": "str"})

    authors = (
        pd.DataFrame(
            [
                (m.key, m.name, m.years_text, m.birth_year, m.death_year, m.years_uncertain)
                for _, _, m in mentions
            ],
            columns=[
                "author_key",
                "name",
                "years_text",
                "birth_year",
                "death_year",
                "years_uncertain",
            ],
        )
        .drop_duplicates("author_key")
        .sort_values("author_key", ignore_index=True)
        .astype({"birth_year": "Int64", "death_year": "Int64", "years_uncertain": "bool"})
    )

    return {
        "books": books,
        "authors": authors,
        "book_authors": book_authors,
        "book_languages": _pairs(catalog, "Language", "language"),
        "book_subjects": _pairs(catalog, "Subjects", "subject"),
        "book_bookshelves": _pairs(catalog, "Bookshelves", "bookshelf"),
    }


def staging_dir(data_dir: Path, snapshot: date) -> Path:
    """Folder of the Gutenberg staging tables for a snapshot date."""
    return data_dir / "staging" / "gutenberg" / snapshot.isoformat()


def write_tables(tables: Mapping[str, pd.DataFrame], folder: Path) -> list[Path]:
    """Write each table to ``<folder>/<name>.parquet``, replacing the old file.

    Each file is written under a temporary name and then renamed: the rename is atomic,
    so a reader never sees a half-written file, and a run that crashes leaves the
    previous version in place.
    """
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, table in tables.items():
        path = folder / f"{name}.parquet"
        temporary = path.with_suffix(".parquet.tmp")
        table.to_parquet(temporary, index=False)
        os.replace(temporary, path)
        paths.append(path)
    return paths


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns 0 on success, 1 on error.

    ``environ`` replaces the process environment in tests.
    """
    parser = argparse.ArgumentParser(description="Stage the Project Gutenberg catalogue.")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        help="snapshot date, YYYY-MM-DD (default: the latest one in the raw layer)",
    )
    args = parser.parse_args(argv)

    try:
        data_dir = require_path("DATA_DIR", environ)
        storage = s3_settings(environ)
        client = s3_client(storage)
        snapshot = args.date or latest_snapshot(client, storage.bucket, SOURCE)
        files = read_files(client, storage.bucket, SOURCE, snapshot, CATALOG_FILE_NAME)
    except (SettingError, *STORAGE_ERRORS) as exc:
        logger.error("Raw catalogue not read: %s", exc)
        return 1

    try:
        tables = build_tables(read_catalog(io.BytesIO(files[CATALOG_FILE_NAME])))
    except ValueError as exc:
        logger.error("Catalogue of %s rejected, nothing written: %s", snapshot, exc)
        return 1
    paths = write_tables(tables, staging_dir(data_dir, snapshot))
    for path, (name, table) in zip(paths, tables.items(), strict=True):
        logger.info("%s: %d rows -> %s", name, len(table), path)
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
