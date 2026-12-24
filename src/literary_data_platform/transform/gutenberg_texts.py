"""Stage the Project Gutenberg texts: decode them and remove the boilerplate.

Input: the raw texts of a complete snapshot, stored with their original names (decisions
D17 and D40)::

    s3://$S3_BUCKET/raw/gutenberg/<YYYY-MM-DD>/texts/1342-0.txt

Output: one Parquet table (decision D21), one row per book::

    $DATA_DIR/staging/gutenberg/<YYYY-MM-DD>/texts.parquet

For every file:

1. Decode the bytes with the encoding of the name suffix: ``-0`` UTF-8, ``-8``
   Windows-1252 (checked on the bytes in step 1.3: not Latin-1), no suffix ASCII.
   ``utf-8-sig`` also removes the byte order mark (BOM) at the start, if there is one.
2. Turn CRLF (and lone CR) line endings into LF.
3. Keep only the text between the ``*** START OF ... ***`` and ``*** END OF ... ***``
   marker lines. Recent files have nothing outside the markers; older ones have a
   header before START and the licence after END.

A file without exactly one START and one END marker stops the run: guessing where a
book begins would silently put licence text into the RAG.

Every run rewrites ``texts.parquet``, so running it twice gives the same file. Run it
with ``make gutenberg-staging`` or::

    python -m literary_data_platform.transform.gutenberg_texts [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from literary_data_platform.config import SettingError, load_env_file, require_path
from literary_data_platform.ingestion.gutenberg import SOURCE
from literary_data_platform.ingestion.gutenberg_texts import TEXTS_PREFIX
from literary_data_platform.object_storage import STORAGE_ERRORS, s3_client, s3_settings
from literary_data_platform.raw_layer import latest_snapshot, read_files
from literary_data_platform.transform.gutenberg_catalog import (
    StagingError,
    staging_dir,
    write_tables,
)

logger = logging.getLogger(__name__)

# Encoding of a raw text by the suffix of its name (step 1.3 checked the bytes).
ENCODING_BY_SUFFIX = {"-0": "utf-8-sig", "-8": "cp1252", "": "ascii"}

_TEXT_NAME = re.compile(r"(\d+)(-0|-8)?\.txt")

# Marker lines, in both generations of files:
#   *** START OF THE PROJECT GUTENBERG EBOOK 1342 ***
#   *** START OF THIS PROJECT GUTENBERG EBOOK PRINCE AND THE PAUPER ***
_START = re.compile(r"^\*\*\* ?START OF TH(?:E|IS) PROJECT GUTENBERG EBOOK.*$", re.MULTILINE)
_END = re.compile(r"^\*\*\* ?END OF TH(?:E|IS) PROJECT GUTENBERG EBOOK.*$", re.MULTILINE)
# Blank lines at the start of the body; the indentation of the first real line stays.
_LEADING_BLANK_LINES = re.compile(r"\A(?:[ \t]*\n)+")


class TextFormatError(StagingError):
    """A raw text cannot be staged: unknown name, bad bytes or markers not found."""


@dataclass(frozen=True)
class Body:
    """The text between the markers, and how much was cut on each side."""

    text: str
    header_chars_removed: int
    footer_chars_removed: int


@dataclass(frozen=True)
class StagedText:
    """One row of ``texts.parquet``."""

    ebook_id: int
    source_file: str
    encoding: str
    had_bom: bool
    had_crlf: bool
    header_chars_removed: int
    footer_chars_removed: int
    chars: int
    text: str


def parse_file_name(name: str) -> tuple[int, str]:
    """Ebook ID and encoding of a raw text from its name: ``1342-0.txt`` -> 1342, UTF-8.

    Raises:
        TextFormatError: the name does not follow the mirror convention.
    """
    match = _TEXT_NAME.fullmatch(name)
    if match is None:
        raise TextFormatError(f"unexpected text file name: {name!r}")
    return int(match.group(1)), ENCODING_BY_SUFFIX[match.group(2) or ""]


def normalize_newlines(text: str) -> str:
    """Turn Windows (CRLF) and old Mac (CR) line endings into LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _single(pattern: re.Pattern[str], text: str, what: str) -> re.Match[str]:
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        raise TextFormatError(f"expected one {what} marker, found {len(matches)}")
    return matches[0]


def extract_body(text: str) -> Body:
    """Text between the START and END marker lines, without blank lines around it.

    ``text`` must already have LF line endings.

    Raises:
        TextFormatError: not exactly one START and one END marker, END before START,
            or nothing between them.
    """
    start = _single(_START, text, "START")
    end = _single(_END, text, "END")
    if end.start() < start.end():
        raise TextFormatError("the END marker comes before the START marker")
    body = _LEADING_BLANK_LINES.sub("", text[start.end() : end.start()]).rstrip()
    if not body:
        raise TextFormatError("no text between the START and END markers")
    return Body(
        text=body,
        header_chars_removed=start.end(),
        footer_chars_removed=len(text) - end.start(),
    )


def stage_text(name: str, raw: bytes) -> StagedText:
    """Decode and clean one raw text file.

    Raises:
        TextFormatError: the name, the bytes or the markers are not as expected; the
            message names the file.
    """
    ebook_id, encoding = parse_file_name(name)
    try:
        decoded = raw.decode(encoding)
    except UnicodeDecodeError as exc:
        raise TextFormatError(f"{name}: not valid {encoding}: {exc}") from exc
    try:
        body = extract_body(normalize_newlines(decoded))
    except TextFormatError as exc:
        raise TextFormatError(f"{name}: {exc}") from exc
    return StagedText(
        ebook_id=ebook_id,
        source_file=name,
        encoding=encoding,
        had_bom=raw.startswith(b"\xef\xbb\xbf"),
        had_crlf=b"\r\n" in raw,
        header_chars_removed=body.header_chars_removed,
        footer_chars_removed=body.footer_chars_removed,
        chars=len(body.text),
        text=body.text,
    )


def build_texts_table(files: Mapping[str, bytes]) -> pd.DataFrame:
    """Stage the raw texts, given by file name, into one table sorted by ebook ID.

    Raises:
        TextFormatError: a file cannot be staged, or two files hold the same book.
    """
    rows = [stage_text(name, raw) for name, raw in sorted(files.items())]
    ids = [row.ebook_id for row in rows]
    duplicates = sorted({ebook_id for ebook_id in ids if ids.count(ebook_id) > 1})
    if duplicates:
        raise TextFormatError(f"more than one file for the books {duplicates}")
    columns = list(StagedText.__dataclass_fields__)
    table = pd.DataFrame([asdict(row) for row in rows], columns=columns)
    return table.sort_values("ebook_id", ignore_index=True).astype(
        {
            "ebook_id": "int64",
            "header_chars_removed": "int64",
            "footer_chars_removed": "int64",
            "chars": "int64",
            "had_bom": "bool",
            "had_crlf": "bool",
        }
    )


def latest_texts_snapshot(data_dir: Path) -> date:
    """The most recent snapshot date with staged texts, for the steps that read them.

    Raises:
        StagingError: no snapshot has staged texts.
    """
    root = data_dir / "staging" / "gutenberg"
    snapshots = []
    for path in root.glob("*/texts.parquet"):
        try:
            snapshots.append(date.fromisoformat(path.parent.name))
        except ValueError:
            continue  # not a snapshot folder
    if not snapshots:
        raise StagingError(f"no staged texts under {root}: run make gutenberg-staging")
    return max(snapshots)


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns 0 on success, 1 on error.

    ``environ`` replaces the process environment in tests.
    """
    parser = argparse.ArgumentParser(description="Stage the Project Gutenberg texts.")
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
        files = read_files(client, storage.bucket, SOURCE, snapshot, TEXTS_PREFIX)
        table = build_texts_table(
            {name.removeprefix(TEXTS_PREFIX): raw for name, raw in files.items()}
        )
    except (SettingError, StagingError, *STORAGE_ERRORS) as exc:
        logger.error("%s", exc)
        return 1

    (path,) = write_tables({"texts": table}, staging_dir(data_dir, snapshot))
    logger.info(
        "texts: %d books, %d characters kept, %d header and %d footer characters removed -> %s",
        len(table),
        table["chars"].sum(),
        table["header_chars_removed"].sum(),
        table["footer_chars_removed"].sum(),
        path,
    )
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
