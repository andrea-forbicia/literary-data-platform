"""Convert the Open Library dumps of authors, works and editions to Parquet with Spark.

A ``.gz`` file can only be read from start to end, so Spark reads each dump with a single
task, whatever the number of cores. This job pays for that slow read once: it spreads the
rows over many partitions and writes them as Parquet, which the next steps read in
parallel::

    s3://$S3_BUCKET/staging/openlibrary/<YYYY-MM-DD>/records/<dump>/

The columns are ``key``, ``revision``, ``last_modified`` and ``json``. The JSON is still
text: taking it apart is the next step, and can be repeated without reading the gzip again.

The files become visible only when every task has finished (S3A committer, decision D45),
and ``_SUCCESS`` is written last: a table with ``_SUCCESS`` is complete. Such a table is
not written again, unless ``--force`` is given. Run it with ``make openlibrary-records`` or,
inside the Spark container::

    python -m literary_data_platform.transform.openlibrary_records [--force] [DUMP ...]
"""

from __future__ import annotations

import argparse
import logging
import math
import time
from collections.abc import Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING

from literary_data_platform.config import SettingError, load_env_file
from literary_data_platform.ingestion.openlibrary import dump_file_name, raw_key
from literary_data_platform.object_storage import (
    STORAGE_ERRORS,
    ObjectStorageError,
    head_object,
    s3_client,
    s3_settings,
)
from literary_data_platform.raw_layer import latest_snapshot, read_manifest
from literary_data_platform.transform.spark_session import lake_url, spark_session

if TYPE_CHECKING:
    from botocore.client import BaseClient
    from pyspark.sql import DataFrame, SparkSession

logger = logging.getLogger(__name__)

SOURCE = "openlibrary"

# The dumps with a JSON record, and the type that every row must have. Ratings and reading
# log have plain columns and no JSON: they do not need this step.
RECORD_TYPES = {
    "authors": "/type/author",
    "works": "/type/work",
    "editions": "/type/edition",
}
DEFAULT_DUMPS = ("authors",)

# Bytes of compressed dump for each output file. The Parquet files come out near this size:
# large enough to avoid thousands of small files, small enough to be spread over the tasks.
BYTES_PER_PARTITION = 128 * 1024 * 1024


def records_prefix(dump: str, snapshot: date) -> str:
    """Start of the keys of the Parquet records of a dump."""
    return f"staging/{SOURCE}/{snapshot.isoformat()}/records/{dump}/"


def is_complete(client: BaseClient, bucket: str, prefix: str) -> bool:
    """Whether a table was written to the end: Spark leaves ``_SUCCESS`` as the last thing."""
    return head_object(client, bucket, prefix + "_SUCCESS") is not None


def partition_count(size_bytes: int) -> int:
    """Number of partitions, and so of output files, for a dump of ``size_bytes``."""
    return max(1, math.ceil(size_bytes / BYTES_PER_PARTITION))


def parse_records(lines: DataFrame, record_type: str) -> DataFrame:
    """Split the lines of a dump (column ``value``) into typed columns.

    The boolean column ``valid`` is false for a line that is not a record of
    ``record_type`` with five columns, a whole revision number and a real date.
    """
    from pyspark.sql import functions as F

    # A tab inside the JSON is written \t, so a real tab is always a separator.
    parts = lines.select(F.split("value", "\t").alias("parts"))
    # get and try_cast give NULL where [] and cast would stop the job (ANSI mode): the
    # bad lines are counted, not hidden.
    records = parts.select(
        F.size("parts").alias("columns"),
        F.get("parts", F.lit(0)).alias("type"),
        F.get("parts", F.lit(1)).alias("key"),
        F.get("parts", F.lit(2)).try_cast("int").alias("revision"),
        F.get("parts", F.lit(3)).try_cast("timestamp").alias("last_modified"),
        F.get("parts", F.lit(4)).alias("json"),
    )
    valid = (
        (F.col("columns") == 5)
        & (F.col("type") == record_type)
        & F.col("revision").isNotNull()
        & F.col("last_modified").isNotNull()
    )
    return records.select("key", "revision", "last_modified", "json", valid.alias("valid"))


def write_records(records: DataFrame, path: str, partitions: int) -> tuple[int, int]:
    """Write the valid records to ``path`` as Parquet; return (rows read, rows discarded).

    The rows are counted while they are written (``observe``): a separate ``count`` would
    read the whole gzip a second time.
    """
    from pyspark.sql import Observation
    from pyspark.sql import functions as F

    counts = Observation()
    (
        records.observe(
            counts,
            F.count(F.lit(1)).alias("rows"),
            F.count_if(~F.col("valid")).alias("discarded"),
        )
        .where("valid")
        .drop("valid")
        # By key and not at random: the same dump always gives the same files, also when a
        # task is repeated. The keys are unique, so the files have a similar size.
        .repartition(partitions, "key")
        .write.mode("overwrite")
        .parquet(path, compression="zstd")
    )
    return counts.get["rows"], counts.get["discarded"]


def convert_dump(spark: SparkSession, source: str, target: str, dump: str, size_bytes: int) -> None:
    """Convert one dump and check that the table has all the rows.

    Raises:
        ObjectStorageError: the Parquet files do not hold the rows that were written.
    """
    started = time.monotonic()
    partitions = partition_count(size_bytes)
    logger.info("Converting %s into %d files", source, partitions)
    # Only \n ends a line: by default Spark also breaks lines at \r.
    lines = spark.read.text(source, lineSep="\n")
    rows, discarded = write_records(parse_records(lines, RECORD_TYPES[dump]), target, partitions)

    # Cheap: Parquet keeps the number of rows in the footer of every file.
    stored = spark.read.parquet(target).count()
    if stored != rows - discarded:
        raise ObjectStorageError(
            f"{target} has {stored} rows instead of {rows - discarded}: run again with --force"
        )
    if discarded:
        logger.warning("%s: discarded %d malformed rows of %d", dump, discarded, rows)
    logger.info("%s: %d rows in %s (%.0f s)", dump, stored, target, time.monotonic() - started)


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns the process exit code: 0 on success, 1 on error."""
    parser = argparse.ArgumentParser(description="Convert the Open Library dumps to Parquet.")
    parser.add_argument(
        "dumps",
        nargs="*",
        metavar="DUMP",
        help=f"dumps to convert, among {', '.join(RECORD_TYPES)} (default: authors)",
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
    dumps = args.dumps or DEFAULT_DUMPS
    if unknown := [dump for dump in dumps if dump not in RECORD_TYPES]:
        parser.error(f"unknown dump: {', '.join(unknown)} (choose from {', '.join(RECORD_TYPES)})")

    try:
        storage = s3_settings(environ)
        client = s3_client(storage)
        snapshot = args.date or latest_snapshot(client, storage.bucket, SOURCE)
        manifest = read_manifest(client, storage.bucket, SOURCE, snapshot)
        sizes = {file["name"]: file["size_bytes"] for file in manifest["files"]}
        lake = lake_url(environ)
        for dump in dumps:
            prefix = records_prefix(dump, snapshot)
            if is_complete(client, storage.bucket, prefix) and not args.force:
                logger.info("Skipping %s: %s/%s is already complete", dump, lake, prefix)
                continue
            convert_dump(
                spark_session("openlibrary-records", environ),
                source=f"{lake}/{raw_key(dump, snapshot)}",
                target=f"{lake}/{prefix}",
                dump=dump,
                size_bytes=sizes[dump_file_name(dump, snapshot)],
            )
    except (SettingError, *STORAGE_ERRORS) as exc:
        logger.error("Dumps not converted: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
