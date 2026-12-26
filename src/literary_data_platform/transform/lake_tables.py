"""What the jobs on the data lake share: their command line, and reading and writing tables.

A table is a folder of Parquet files in the data lake. ``_SUCCESS`` is the last object that
Spark writes, so a table that has it is complete (decision D45).
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import date
from typing import TYPE_CHECKING

from literary_data_platform.object_storage import ObjectStorageError, head_object

if TYPE_CHECKING:
    from botocore.client import BaseClient
    from pyspark.sql import DataFrame, SparkSession


logger = logging.getLogger(__name__)

# Largest share of the rows of a dump that a job may discard. The dumps always have a few odd
# rows; more than this means that their structure has changed (the same limit as D42).
MAX_DISCARDED_SHARE = 0.01


class MissingTableError(ObjectStorageError):
    """A table that a job needs is not there, or is not complete."""


class RejectedTableError(ObjectStorageError):
    """A table was written, but its content cannot be trusted."""


def is_complete(client: BaseClient, bucket: str, prefix: str) -> bool:
    """Whether the table under ``prefix`` was written to the end."""
    return head_object(client, bucket, prefix + "_SUCCESS") is not None


def mark_incomplete(client: BaseClient, bucket: str, prefix: str) -> None:
    """Remove ``_SUCCESS`` from the table under ``prefix``, if it is there."""
    client.delete_object(Bucket=bucket, Key=prefix + "_SUCCESS")


@contextmanager
def checked_table(client: BaseClient, bucket: str, prefix: str) -> Iterator[None]:
    """Write and check a table inside this block: if it fails, the table is not complete.

    Spark writes ``_SUCCESS`` at the end of the job, before we can compare the counts. Left
    there after a failed check, it would make the next run skip a wrong table.
    """
    try:
        yield
    except BaseException:  # Ctrl+C before the end of the checks too
        mark_incomplete(client, bucket, prefix)
        raise


def check_discarded(table: str, discarded: int, rows: int) -> None:
    """Stop if too many of the ``rows`` read from a dump were discarded, or if it was empty.

    Raises:
        RejectedTableError: more than ``MAX_DISCARDED_SHARE``.
    """
    if rows == 0:
        raise RejectedTableError(f"{table}: the source has no rows")
    if discarded / rows > MAX_DISCARDED_SHARE:
        raise RejectedTableError(
            f"{table}: discarded {discarded} rows of {rows}, more than "
            f"{MAX_DISCARDED_SHARE:.0%}: check the dump with make openlibrary-schema"
        )


def require_complete(client: BaseClient, bucket: str, prefixes: Sequence[str]) -> None:
    """Stop if a table that a job reads is not complete.

    Raises:
        MissingTableError: some of ``prefixes`` are not complete. All of them are named.
    """
    missing = [prefix for prefix in prefixes if not is_complete(client, bucket, prefix)]
    if missing:
        raise MissingTableError(f"tables to build first in s3://{bucket}: {', '.join(missing)}")


def start_build(
    client: BaseClient,
    bucket: str,
    tables: Mapping[str, str],
    inputs: Mapping[str, Sequence[str]],
    force: bool,
) -> list[str]:
    """Choose the tables to write, and mark all of them as not complete before the first one.

    A run with ``force`` that stops halfway leaves some new tables and some old ones. The old
    ones have lost their ``_SUCCESS``, so the next run, with or without ``force``, writes them
    too instead of mixing the two versions.

    Args:
        client: S3 client.
        bucket: bucket of the data lake.
        tables: prefix of each table asked for, in the order they are built.
        inputs: prefixes of the tables that each of them reads.
        force: write also the tables that are already complete.

    Returns:
        The names of the tables to write.

    Raises:
        MissingTableError: a table to read is not complete and is not built by this run.
            Nothing has been changed yet.
    """
    chosen = []
    for name, prefix in tables.items():
        if is_complete(client, bucket, prefix) and not force:
            logger.info("Skipping %s: s3://%s/%s is already complete", name, bucket, prefix)
        else:
            chosen.append(name)
    built_here = {tables[name] for name in chosen}
    needed = dict.fromkeys(prefix for name in chosen for prefix in inputs.get(name, ()))
    require_complete(client, bucket, [prefix for prefix in needed if prefix not in built_here])
    for name in chosen:
        mark_incomplete(client, bucket, tables[name])
    return chosen


def table_files(client: BaseClient, bucket: str, prefix: str) -> list[str]:
    """Keys of the Parquet files of the table under ``prefix``, in order.

    Raises:
        MissingTableError: the table is not there, or was not written to the end.
    """
    if not is_complete(client, bucket, prefix):
        raise MissingTableError(f"table to build first: s3://{bucket}/{prefix}")
    pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
    keys = [item["Key"] for page in pages for item in page.get("Contents", [])]
    return sorted(key for key in keys if key.endswith(".parquet"))


def read_tables(
    spark: SparkSession, client: BaseClient, bucket: str, prefixes: Sequence[str]
) -> list[DataFrame]:
    """The tables under ``prefixes``, in the same order.

    Raises:
        MissingTableError: some of them are not complete. All of them are named.
    """
    require_complete(client, bucket, prefixes)
    return [spark.read.parquet(f"s3a://{bucket}/{prefix}") for prefix in prefixes]


def write_table(table: DataFrame, path: str) -> int:
    """Write a table as Parquet, in place of the one that is there; return its rows.

    The rows are counted while they are written: a separate ``count`` would compute the
    whole table a second time.
    """
    from pyspark.sql import Observation
    from pyspark.sql import functions as F

    counts = Observation()
    table = table.observe(counts, F.count(F.lit(1)).alias("rows"))
    table.write.mode("overwrite").parquet(path, compression="zstd")
    return counts.get["rows"]


def parse_arguments(
    argv: Sequence[str] | None,
    description: str,
    names: Sequence[str],
    default: Sequence[str] | None = None,
) -> argparse.Namespace:
    """Arguments of a job: ``names`` to build, ``date`` of the snapshot and ``force``.

    The names come back in the order of ``names``, whatever the order on the command line: a
    table must be built before the ones that read it.
    """
    default = default or names
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "names",
        nargs="*",
        metavar="NAME",
        help=f"what to build, among {', '.join(names)} (default: {' '.join(default)})",
    )
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        help="snapshot date, YYYY-MM-DD (default: the latest one in the raw layer)",
    )
    parser.add_argument(
        "--force", action="store_true", help="write again a table that is already complete"
    )
    args = parser.parse_args(argv)
    if unknown := [name for name in args.names if name not in names]:
        parser.error(f"unknown: {', '.join(unknown)} (choose from {', '.join(names)})")
    asked = args.names or default
    args.names = [name for name in names if name in asked]
    return args
