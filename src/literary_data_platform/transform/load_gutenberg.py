"""Load the Gutenberg staging tables from Parquet into PostgreSQL.

Input: the Parquet files of a staging snapshot (decisions D19-D21)::

    $DATA_DIR/staging/gutenberg/<YYYY-MM-DD>/*.parquet

Output: the tables of ``sql/staging_gutenberg.sql`` in the ``staging`` schema
(decisions D24 and D25), for example ``staging.gutenberg_books``.

By default the latest staging snapshot is loaded, and it must have every file. The
catalogue and the texts are staged into the folder of their own raw snapshot, so a
catalogue downloaded on a day without texts gives a folder without ``texts.parquet``.
Such a folder is an error, not a reason to fall back on an older complete snapshot:
that would load an old catalogue without saying so.

Everything happens in one transaction:

1. run the DDL file, which drops and recreates the tables;
2. for each table, check that its columns in the database are the Parquet columns;
3. send the rows with ``COPY ... FROM STDIN``, parents before children, so the
   foreign keys find their rows.

If any step fails, the transaction rolls back: the previous tables and rows are
still there, and readers never see an empty or half-loaded table. Running it twice
gives the same tables. Run it with ``make gutenberg-load`` (after ``make up``) or::

    python -m literary_data_platform.transform.load_gutenberg [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import logging
import math
import time
from collections.abc import Iterator, Mapping, Sequence
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg
from psycopg import sql

from literary_data_platform.config import (
    SettingError,
    load_env_file,
    postgres_conninfo,
    require_path,
)
from literary_data_platform.transform.gutenberg_catalog import StagingError, staging_dir

logger = logging.getLogger(__name__)

SCHEMA = "staging"
DDL_FILE = "sql/staging_gutenberg.sql"

# Parquet file name -> table in the schema, in load order: parents before children.
TABLES = {
    "books": "gutenberg_books",
    "authors": "gutenberg_authors",
    "book_authors": "gutenberg_book_authors",
    "book_languages": "gutenberg_book_languages",
    "book_subjects": "gutenberg_book_subjects",
    "book_bookshelves": "gutenberg_book_bookshelves",
    "texts": "gutenberg_texts",
}


class LoadError(Exception):
    """The staging tables cannot be loaded as they are."""


def read_ddl() -> str:
    """The DDL file shipped with the package."""
    return resources.files(__package__).joinpath(DDL_FILE).read_text(encoding="utf-8")


def read_staging(folder: Path) -> dict[str, pd.DataFrame]:
    """Read every Parquet file of ``TABLES`` from a staging folder.

    Raises:
        StagingError: a file is missing: the staging has not run, or the raw catalogue
            and texts of this snapshot date are not both there.
    """
    missing = [name for name in TABLES if not (folder / f"{name}.parquet").is_file()]
    if missing:
        raise StagingError(
            f"missing staging files in {folder}: {', '.join(missing)}. A snapshot needs "
            "the catalogue and the texts of the same date: download both today "
            "(make gutenberg-catalog and make gutenberg-texts) and run make "
            "gutenberg-staging, or load an older snapshot with --date"
        )
    return {name: pd.read_parquet(folder / f"{name}.parquet") for name in TABLES}


def _is_missing(value: Any) -> bool:
    return value is None or value is pd.NA or (isinstance(value, float) and math.isnan(value))


def rows(frame: pd.DataFrame, columns: Sequence[str]) -> Iterator[tuple[Any, ...]]:
    """Rows of ``frame`` as tuples of plain Python values, missing values as None.

    ``tolist`` turns NumPy scalars into Python ones (``numpy.int64`` -> ``int``), which
    psycopg knows how to send; pandas' missing markers (``pd.NA``, ``NaN``) become
    ``None``, which COPY writes as SQL NULL.
    """
    values = [frame[column].tolist() for column in columns]
    for row in zip(*values, strict=True):
        yield tuple(None if _is_missing(value) else value for value in row)


def table_columns(cursor: psycopg.Cursor[Any], table: str, schema: str = SCHEMA) -> list[str]:
    """Columns of ``<schema>.<table>`` in the database, in their order."""
    cursor.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
        (schema, table),
    )
    return [column for (column,) in cursor.fetchall()]


def copy_table(
    cursor: psycopg.Cursor[Any], table: str, frame: pd.DataFrame, schema: str = SCHEMA
) -> None:
    """Send ``frame`` to ``<schema>.<table>`` with COPY, after checking the columns.

    Raises:
        LoadError: the table and the Parquet file do not have the same columns.
    """
    columns = table_columns(cursor, table, schema)
    if sorted(columns) != sorted(frame.columns):
        raise LoadError(
            f"{schema}.{table} has columns {columns}, the Parquet file has "
            f"{list(frame.columns)}: update the DDL or the input file"
        )
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(schema, table),
        sql.SQL(", ").join(sql.Identifier(column) for column in columns),
    )
    with cursor.copy(statement) as copy:
        for row in rows(frame, columns):
            copy.write_row(row)


def load_tables(connection: psycopg.Connection[Any], tables: Mapping[str, pd.DataFrame]) -> None:
    """Recreate the staging tables and fill them, all in one transaction.

    Raises:
        LoadError: the columns do not match.
        psycopg.Error: the database rejected the load, for example a broken key.
            In both cases nothing changed in the database.
    """
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(read_ddl())
        for name, table in TABLES.items():
            copy_table(cursor, table, tables[name])


def count_rows(connection: psycopg.Connection[Any]) -> dict[str, int]:
    """Rows of each staging table, counted in the database."""
    counts = {}
    with connection.cursor() as cursor:
        for table in TABLES.values():
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(SCHEMA, table))
            cursor.execute(query)
            (counts[table],) = cursor.fetchone() or (0,)
    return counts


def rag_needs_reload(connection: psycopg.Connection[Any]) -> bool:
    """Whether ``rag.chunks`` exists without its foreign key to the staging texts.

    The DDL drops the staging tables with CASCADE, which also drops that foreign key:
    from then on nothing guarantees that the chunks match the books and texts loaded.
    """
    row = connection.execute(
        "SELECT to_regclass('rag.chunks') IS NOT NULL AND NOT EXISTS ("
        "SELECT 1 FROM pg_constraint "
        "WHERE conrelid = to_regclass('rag.chunks') AND contype = 'f')"
    ).fetchone()
    return bool(row and row[0])


def latest_staging_snapshot(data_dir: Path) -> date:
    """The most recent staging snapshot date with at least one Parquet file.

    The snapshot is not checked for completeness here: ``read_staging`` rejects an
    incomplete one. Skipping it in favour of an older complete snapshot would load an
    old catalogue silently.

    Raises:
        StagingError: no snapshot has any staging file.
    """
    root = data_dir / "staging" / "gutenberg"
    snapshots = []
    for folder in root.glob("*/"):
        try:
            snapshot = date.fromisoformat(folder.name)
        except ValueError:
            continue  # not a snapshot folder
        if any((folder / f"{name}.parquet").is_file() for name in TABLES):
            snapshots.append(snapshot)
    if not snapshots:
        raise StagingError(f"no staging snapshot under {root}: run make gutenberg-staging")
    return max(snapshots)


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns 0 on success, 1 on error.

    ``environ`` replaces the process environment in tests.
    """
    parser = argparse.ArgumentParser(description="Load the Gutenberg staging into PostgreSQL.")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        help="staging snapshot date, YYYY-MM-DD (default: the latest one, which must be complete)",
    )
    args = parser.parse_args(argv)

    try:
        data_dir = require_path("DATA_DIR", environ)
        conninfo = postgres_conninfo(environ)
        snapshot = args.date or latest_staging_snapshot(data_dir)
        tables = read_staging(staging_dir(data_dir, snapshot))
    except (SettingError, StagingError) as exc:
        logger.error("%s", exc)
        return 1

    started = time.perf_counter()
    try:
        with psycopg.connect(conninfo) as connection:
            load_tables(connection, tables)
            counts = count_rows(connection)
            rag_is_stale = rag_needs_reload(connection)
    except (LoadError, psycopg.Error) as exc:
        logger.error("Load failed, nothing changed in the database: %s", exc)
        return 1

    for table, count in counts.items():
        logger.info("%s.%s: %d rows", SCHEMA, table, count)
    logger.info("Snapshot %s loaded in %.1f s", snapshot, time.perf_counter() - started)
    if rag_is_stale:
        logger.warning(
            "The RAG chunks in the database are no longer tied to these texts: run make "
            "rag-load (after make rag-chunks and make rag-embeddings if the texts are new)"
        )
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
