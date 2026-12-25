"""Check that the Open Library dumps still have the structure the project expects.

The checksum proves that a file is the one the source published, not that it has the form
our code can read. The dumps have no header, so an added or moved column would be read as
another one without any error. This check runs after the manifest and before Spark
(decision D42): it reads the first ``SAMPLE_ROWS`` rows of every dump and stops if

- a column has values that do not look like that column, or the number of columns changed;
- a JSON field the project uses has disappeared or has another type.

A change of structure touches almost every row, so a sample is enough to see it. A few bad
rows are normal dirty data: they are tolerated here and handled in staging, where every row
is read. The files stay in ``raw/`` in any case: that layer keeps what arrived, also when
we cannot read it yet. Run it with ``make openlibrary-schema`` or::

    python -m literary_data_platform.quality.openlibrary_schema [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import gzip
import json
import logging
import re
import zlib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from itertools import islice

from botocore.client import BaseClient

from literary_data_platform.config import SettingError, load_env_file
from literary_data_platform.ingestion.openlibrary import DUMPS, raw_key
from literary_data_platform.object_storage import (
    STORAGE_ERRORS,
    head_object,
    s3_client,
    s3_settings,
)
from literary_data_platform.raw_layer import (
    IncompleteSnapshotError,
    latest_snapshot,
    manifest_key,
)

logger = logging.getLogger(__name__)

SOURCE = "openlibrary"

# Rows read from the start of each dump.
SAMPLE_ROWS = 10_000

# Largest share of rows that may break a rule before it counts as a change of structure.
MAX_BAD_SHARE = 0.01

# Smallest share of rows that must have a JSON field. Most fields are optional, so a row
# without one is normal; a renamed field disappears from all the rows. The rarest field we
# use, the languages of an edition, is in 67% of the sample (snapshot 2026-11-30).
MIN_FIELD_SHARE = 0.01

DATE = r"\d{4}-\d{2}-\d{2}"
WORK_KEY = r"/works/OL\d+W"
EDITION_KEY = r"/books/OL\d+M"


@dataclass(frozen=True)
class DumpSchema:
    """What a dump must look like."""

    # Name and pattern of every column, in order. The patterns are what detects two
    # columns that swapped places, since the files have no header.
    columns: Mapping[str, str]
    # JSON fields the project uses, with their type. New fields are not a problem.
    fields: Mapping[str, type] = field(default_factory=dict)


def _record_schema(kind: str, key: str, fields: Mapping[str, type]) -> DumpSchema:
    """Schema of authors, works and editions: a JSON record in the last of five columns."""
    columns = {
        "type": f"/type/{kind}",
        "key": key,
        "revision": r"\d+",
        "last_modified": rf"{DATE}T.+",
        "json": r"\{.*\}",
    }
    return DumpSchema(columns, fields)


SCHEMAS = {
    "authors": _record_schema("author", r"/authors/OL\d+A", {"name": str}),
    "works": _record_schema("work", WORK_KEY, {"title": str, "authors": list}),
    "editions": _record_schema(
        "edition",
        EDITION_KEY,
        {
            "title": str,
            "works": list,
            "authors": list,
            "publish_date": str,
            "languages": list,
            "isbn_10": list,
            "isbn_13": list,
        },
    ),
    # \N is the NULL marker of database exports: the edition is optional.
    "ratings": DumpSchema(
        {
            "work": WORK_KEY,
            "edition": rf"{EDITION_KEY}|\\N",
            "rating": "[1-5]",
            "date": DATE,
        }
    ),
    "reading-log": DumpSchema(
        {
            "work": WORK_KEY,
            "edition": rf"{EDITION_KEY}|\\N",
            "shelf": "Want to Read|Currently Reading|Already Read|Stopped Reading",
            "date": DATE,
        }
    ),
}


def find_problems(lines: Iterable[bytes], schema: DumpSchema) -> list[str]:
    """Differences between the rows of a dump and its schema; empty if there are none."""
    patterns = {name: re.compile(pattern) for name, pattern in schema.columns.items()}
    bad: Counter[str] = Counter()
    examples: dict[str, str] = {}  # the first bad value of every rule
    present: Counter[str] = Counter()
    rows = 0

    def note(rule: str, value: str) -> None:
        bad[rule] += 1
        examples.setdefault(rule, value[:80])

    for line in lines:
        rows += 1
        # Bytes that are not UTF-8 become a replacement character: no error, one bad row.
        text = line.decode("utf-8", errors="replace").rstrip("\n")
        values = text.split("\t")
        if len(values) != len(patterns):
            note(f"{len(patterns)} columns", f"{len(values)} columns: {text}")
            continue  # we do not know which value belongs to which column
        for (name, pattern), value in zip(patterns.items(), values, strict=True):
            if not pattern.fullmatch(value):
                note(f"column {name}", value)
        if not schema.fields:
            continue
        try:
            record = json.loads(values[-1])
        except ValueError:
            note("valid JSON", values[-1])
            continue
        if isinstance(record, dict):
            present.update(
                name for name, kind in schema.fields.items() if isinstance(record.get(name), kind)
            )

    if rows == 0:
        return ["the file has no rows"]
    problems = [
        f"{rule}: {count} of {rows} rows do not match, for example {examples[rule]!r}"
        for rule, count in bad.items()
        if count / rows > MAX_BAD_SHARE
    ]
    problems += [
        f"JSON field {name!r} ({kind.__name__}): found in {present[name]} of {rows} rows"
        for name, kind in schema.fields.items()
        if present[name] / rows < MIN_FIELD_SHARE
    ]
    return problems


def check_dump(client: BaseClient, bucket: str, dump: str, snapshot: date) -> list[str]:
    """Problems in the first rows of a stored dump.

    Only the start of the object is read: gzip is decompressed as it arrives, and closing
    the body drops the rest of the transfer.
    """
    body = client.get_object(Bucket=bucket, Key=raw_key(dump, snapshot))["Body"]
    try:
        with gzip.open(body) as lines:
            return find_problems(islice(lines, SAMPLE_ROWS), SCHEMAS[dump])
    except (gzip.BadGzipFile, EOFError, zlib.error) as exc:
        return [f"not a readable gzip file: {exc}"]
    finally:
        body.close()


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns the process exit code: 0 on success, 1 on error."""
    parser = argparse.ArgumentParser(description="Check the structure of the stored dumps.")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        help="snapshot date, YYYY-MM-DD (default: the latest one in the raw layer)",
    )
    args = parser.parse_args(argv)

    changed = []
    try:
        storage = s3_settings(environ)
        client = s3_client(storage)
        snapshot = args.date or latest_snapshot(client, storage.bucket, SOURCE)
        if head_object(client, storage.bucket, manifest_key(SOURCE, snapshot)) is None:
            raise IncompleteSnapshotError(
                f"the {SOURCE} snapshot {snapshot} has no manifest: run make openlibrary-manifest"
            )
        # Every dump is checked before stopping: one run shows all that has changed.
        for dump in DUMPS:
            problems = check_dump(client, storage.bucket, dump, snapshot)
            for problem in problems:
                logger.error("%s: %s", dump, problem)
            if problems:
                changed.append(dump)
            else:
                logger.info("%s: structure as expected", dump)
    except (SettingError, *STORAGE_ERRORS) as exc:
        logger.error("Schema not checked: %s", exc)
        return 1

    if changed:
        logger.error("Snapshot %s has changed structure: %s", snapshot, ", ".join(changed))
        return 1
    logger.info("Snapshot %s has the expected structure", snapshot)
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
