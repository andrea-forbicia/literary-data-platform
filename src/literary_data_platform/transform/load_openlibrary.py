"""Load the curated tables of Open Library from the data lake into PostgreSQL (step 2.9).

Input: the star schema built by Spark (decision D51), nine Parquet tables in::

    s3://$S3_BUCKET/curated/openlibrary/<YYYY-MM-DD>/<table>/

Output: the tables of ``sql/curated_openlibrary.sql`` in the ``curated`` schema, for example
``curated.works``, with ``reading_log`` partitioned by year (decision D52).

Everything happens in one transaction, as for Gutenberg (decisions D24 and D25):

1. drop and recreate the tables, and create one partition for each year;
2. send the rows with ``COPY ... FROM STDIN``;
3. add primary keys, indexes and foreign keys (``sql/curated_openlibrary_keys.sql``);
4. ``ANALYZE``, which gives the planner the statistics of the new rows.

If any step fails, the previous tables are still there. Running it twice gives the same
tables. Until the end of the transaction whoever reads the old tables has to wait.

The tables are too big to be held in memory as the Gutenberg ones: one Parquet file at a time
is read, and its rows are sent in batches. PyArrow turns a batch into CSV in one call, without
creating a Python object for each value.

By default the latest snapshot of the raw layer is loaded, and its curated tables must all be
complete: an older snapshot is never loaded in silence. Run it with ``make openlibrary-load``
(after ``make up`` and ``make openlibrary-curated``) or::

    python -m literary_data_platform.transform.load_openlibrary [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import io
import logging
import time
from collections.abc import Mapping, Sequence
from datetime import date
from importlib import resources
from typing import TYPE_CHECKING, Any

import psycopg
import pyarrow as pa
import pyarrow.parquet as pq
from psycopg import sql
from pyarrow import csv

from literary_data_platform.config import (
    SettingError,
    load_env_file,
    postgres_conninfo,
    require_env,
)
from literary_data_platform.object_storage import STORAGE_ERRORS, s3_client, s3_settings
from literary_data_platform.raw_layer import latest_snapshot
from literary_data_platform.transform.lake_tables import table_files
from literary_data_platform.transform.load_gutenberg import LoadError, table_columns
from literary_data_platform.transform.openlibrary_curated import TABLES, curated_prefix
from literary_data_platform.transform.openlibrary_records import SOURCE

if TYPE_CHECKING:
    from botocore.client import BaseClient

logger = logging.getLogger(__name__)

SCHEMA = "curated"
TABLES_FILE = "curated_openlibrary.sql"
KEYS_FILE = "curated_openlibrary_keys.sql"

# The reading log of Open Library starts in October 2017.
FIRST_LOG_YEAR = 2017

# Rows turned into CSV and sent at a time.
BATCH_ROWS = 100_000


def read_sql(name: str) -> str:
    """A SQL file shipped with this package, in ``sql/``."""
    return resources.files(__package__).joinpath("sql", name).read_text(encoding="utf-8")


def create_partitions(cursor: psycopg.Cursor[Any], last_year: int) -> None:
    """Create the partitions of ``reading_log``, one for each year up to ``last_year``.

    The first bound of a range is included and the second is not: December 31 goes into its
    year, and January 1 into the next one.
    """
    for year in range(FIRST_LOG_YEAR, last_year + 1):
        cursor.execute(
            sql.SQL("CREATE TABLE {} PARTITION OF {} FOR VALUES FROM ({}) TO ({})").format(
                sql.Identifier(SCHEMA, f"reading_log_{year}"),
                sql.Identifier(SCHEMA, "reading_log"),
                sql.Literal(date(year, 1, 1)),
                sql.Literal(date(year + 1, 1, 1)),
            )
        )


def csv_bytes(batch: pa.RecordBatch) -> bytes:
    """``batch`` as the CSV that COPY reads.

    Strings are always in quotes and a missing value is an empty field without quotes, which
    is how COPY tells an empty string from NULL.
    """
    output = io.BytesIO()
    csv.write_csv(batch, output, csv.WriteOptions(include_header=False))
    return output.getvalue()


def copy_files(
    cursor: psycopg.Cursor[Any], table: str, client: BaseClient, bucket: str, keys: Sequence[str]
) -> int:
    """Send the Parquet files ``keys`` to ``curated.<table>``; return the rows sent.

    Raises:
        LoadError: a file and the table do not have the same columns.
    """
    columns = table_columns(cursor, table, SCHEMA)
    statement = sql.SQL("COPY {} ({}) FROM STDIN (FORMAT csv)").format(
        sql.Identifier(SCHEMA, table),
        sql.SQL(", ").join(sql.Identifier(column) for column in columns),
    )
    sent = 0
    with cursor.copy(statement) as copy:
        for key in keys:
            body = client.get_object(Bucket=bucket, Key=key)["Body"].read()
            file = pq.ParquetFile(io.BytesIO(body))
            names = file.schema_arrow.names
            if sorted(names) != sorted(columns):
                raise LoadError(
                    f"{SCHEMA}.{table} has columns {columns}, s3://{bucket}/{key} has {names}: "
                    "update the DDL or build the table again"
                )
            for batch in file.iter_batches(batch_size=BATCH_ROWS):
                # The CSV has no header: the order must be the one of the statement.
                copy.write(csv_bytes(batch.select(columns)))
                sent += batch.num_rows
    return sent


def load_tables(
    connection: psycopg.Connection[Any],
    client: BaseClient,
    bucket: str,
    files: Mapping[str, Sequence[str]],
    snapshot: date,
    memory: str,
) -> dict[str, int]:
    """Recreate the curated tables and fill them with ``files``, all in one transaction.

    Args:
        connection: connection to the warehouse.
        client: S3 client.
        bucket: bucket of the data lake.
        files: keys of the Parquet files of every table.
        snapshot: date of the snapshot; its year is the last partition of the reading log.
        memory: memory to build an index or check a foreign key, such as ``1GB``. It holds
            only for this transaction.

    Returns:
        The rows of each table.

    Raises:
        LoadError: the columns do not match.
        psycopg.Error: the database rejected the load, for example a broken key.
            In both cases nothing changed in the database.
    """
    counts = {}
    with connection.transaction(), connection.cursor() as cursor:
        # SET does not accept parameters; the last argument makes it a SET LOCAL.
        cursor.execute("SELECT set_config('maintenance_work_mem', %s, true)", (memory,))
        cursor.execute(read_sql(TABLES_FILE))
        create_partitions(cursor, snapshot.year)
        for table, keys in files.items():
            started = time.perf_counter()
            counts[table] = copy_files(cursor, table, client, bucket, keys)
            seconds = time.perf_counter() - started
            logger.info("%s.%s: %d rows (%.1f s)", SCHEMA, table, counts[table], seconds)

        started = time.perf_counter()
        cursor.execute(read_sql(KEYS_FILE))
        logger.info("Keys and indexes: %.1f s", time.perf_counter() - started)

        # Autovacuum analyses the partitions by itself, but never the partitioned table.
        started = time.perf_counter()
        for table in files:
            cursor.execute(sql.SQL("ANALYZE {}").format(sql.Identifier(SCHEMA, table)))
        logger.info("Statistics: %.1f s", time.perf_counter() - started)
    return counts


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns 0 on success, 1 on error.

    ``environ`` replaces the process environment in tests.
    """
    parser = argparse.ArgumentParser(description="Load the Open Library curated tables.")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        help="snapshot date, YYYY-MM-DD (default: the latest one in the raw layer)",
    )
    args = parser.parse_args(argv)

    started = time.perf_counter()
    try:
        conninfo = postgres_conninfo(environ)
        memory = require_env("POSTGRES_MAINTENANCE_MEMORY", environ)
        storage = s3_settings(environ)
        client = s3_client(storage)
        snapshot = args.date or latest_snapshot(client, storage.bucket, SOURCE)
        # Before touching the database: every table must be there.
        files = {
            table: table_files(client, storage.bucket, curated_prefix(table, snapshot))
            for table in TABLES
        }
        with psycopg.connect(conninfo) as connection:
            load_tables(connection, client, storage.bucket, files, snapshot, memory)
    except (SettingError, LoadError, psycopg.Error, *STORAGE_ERRORS) as exc:
        logger.error("Load failed, nothing changed in the database: %s", exc)
        return 1

    logger.info("Snapshot %s loaded in %.1f s", snapshot, time.perf_counter() - started)
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
