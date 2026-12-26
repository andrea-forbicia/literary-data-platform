"""Build the curated layer of Open Library with Spark: a star schema (decision D51).

Only the works of ``subset_works`` and what belongs to them. One Parquet table each::

    s3://$S3_BUCKET/curated/openlibrary/<YYYY-MM-DD>/<table>/

Dimensions, which describe things:

- ``works``: work_id, title, subtitle, first_year, in_period, has_readers
- ``authors``: author_id, name, birth_year, death_year
- ``editions``: edition_id, work_id, title, subtitle, publish_year, number_of_pages,
  canonical_edition_id

Bridges, one row for each pair:

- ``work_authors``: work_id, author_id, position
- ``edition_languages``: edition_id, language
- ``edition_isbns``: edition_id, isbn_13

Facts, one row for each event:

- ``ratings``: work_id, edition_id, rating, date
- ``reading_log``: work_id, edition_id, shelf, date

Aggregate, computed from the tables above:

- ``work_stats``: work_id, editions, ratings, average_rating, want_to_read,
  currently_reading, already_read, stopped_reading

Every identifier in a bridge or in a fact exists in its dimension, so PostgreSQL can enforce
the foreign keys. Duplicate authors are replaced by their canonical record. Duplicate
editions stay, because the canonical one can belong to another work: to count the different
editions, count the distinct ``canonical_edition_id``.

A complete table is not written again, unless ``--force`` is given: after a change in the
staging, rebuild them all. Run it with ``make openlibrary-curated`` or, inside the Spark
container::

    python -m literary_data_platform.transform.openlibrary_curated [--force] [TABLE ...]
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING

from literary_data_platform.config import SettingError, load_env_file
from literary_data_platform.object_storage import STORAGE_ERRORS, s3_client, s3_settings
from literary_data_platform.raw_layer import latest_snapshot
from literary_data_platform.transform import openlibrary_staging as staging
from literary_data_platform.transform.lake_tables import (
    is_complete,
    parse_arguments,
    read_tables,
    write_table,
)
from literary_data_platform.transform.openlibrary_records import SOURCE
from literary_data_platform.transform.spark_session import lake_url, spark_session

if TYPE_CHECKING:
    from pyspark.sql import DataFrame

logger = logging.getLogger(__name__)


def curated_prefix(table: str, snapshot: date) -> str:
    """Start of the keys of a curated table."""
    return f"curated/{SOURCE}/{snapshot.isoformat()}/{table}/"


def build_works(works: DataFrame, subset: DataFrame, snapshot: date) -> DataFrame:
    """The works of the subset, with the year found among their editions."""
    return works.join(subset, "work_id").select(
        "work_id", "title", "subtitle", "first_year", "in_period", "has_readers"
    )


def build_work_authors(
    works: DataFrame,
    subset: DataFrame,
    authors: DataFrame,
    duplicates: DataFrame,
    snapshot: date,
) -> DataFrame:
    """Who wrote what. ``position`` is the order of the source, from 1."""
    from pyspark.sql import functions as F

    pairs = works.join(subset, "work_id", "left_semi").select(
        "work_id", F.posexplode("author_ids").alias("position", "author_id")
    )
    return (
        # The duplicates are few: a copy for every task avoids moving the pairs.
        pairs.join(F.broadcast(duplicates), "author_id", "left")
        .select(
            "work_id",
            F.coalesce("canonical_id", "author_id").alias("author_id"),
            (F.col("position") + 1).alias("position"),
        )
        # Some works name an author that is not in the dump.
        .join(authors, "author_id", "left_semi")
        # Two duplicates of the same author on one work are now the same pair.
        .groupBy("work_id", "author_id")
        .agg(F.min("position").alias("position"))
    )


def build_authors(authors: DataFrame, work_authors: DataFrame, snapshot: date) -> DataFrame:
    """The authors of the works of the subset."""
    from pyspark.sql import functions as F

    def year(column: str):
        return staging.single_year(F.col(column), staging.MIN_BIRTH_YEAR, snapshot.year)

    return authors.join(work_authors, "author_id", "left_semi").select(
        "author_id",
        "name",
        year("birth_date").alias("birth_year"),
        year("death_date").alias("death_year"),
    )


def build_editions(
    editions: DataFrame, works: DataFrame, duplicates: DataFrame, snapshot: date
) -> DataFrame:
    """The editions of the works of the subset.

    Three editions of the snapshot 2026-11-30 have two works: only the first is kept, so that
    an edition is one row.
    """
    from pyspark.sql import functions as F

    return (
        editions.withColumn("work_id", F.get("work_ids", F.lit(0)))
        .join(works, "work_id", "left_semi")
        .join(duplicates, "edition_id", "left")
        .select(
            "edition_id",
            "work_id",
            "title",
            "subtitle",
            "publish_year",
            "number_of_pages",
            F.coalesce("canonical_id", "edition_id").alias("canonical_edition_id"),
        )
    )


def _edition_bridge(editions: DataFrame, kept: DataFrame, values: str, name: str) -> DataFrame:
    """One row for every element of the array ``values`` of the kept editions."""
    from pyspark.sql import functions as F

    return editions.join(kept, "edition_id", "left_semi").select(
        "edition_id", F.explode(values).alias(name)
    )


def build_edition_languages(editions: DataFrame, kept: DataFrame, snapshot: date) -> DataFrame:
    """The languages of the editions."""
    return _edition_bridge(editions, kept, "languages", "language")


def build_edition_isbns(editions: DataFrame, kept: DataFrame, snapshot: date) -> DataFrame:
    """The ISBNs of the editions."""
    return _edition_bridge(editions, kept, "isbn_13", "isbn_13")


def build_events(
    events: DataFrame, works: DataFrame, editions: DataFrame, snapshot: date
) -> DataFrame:
    """Ratings or reading log of the works of the subset, one row for each event.

    An edition that is not in ``editions`` becomes NULL: the event is about the work, and it
    must not be lost because its edition was deleted or moved.
    """
    from pyspark.sql import functions as F

    known = editions.select("edition_id", F.lit(True).alias("known"))
    return (
        events.join(works, "work_id", "left_semi")
        .join(known, "edition_id", "left")
        .withColumn("edition_id", F.when(F.col("known"), F.col("edition_id")))
        .select(*events.columns)
    )


def build_work_stats(
    works: DataFrame,
    editions: DataFrame,
    ratings: DataFrame,
    reading_log: DataFrame,
    snapshot: date,
) -> DataFrame:
    """One row for each work, with the counts of what belongs to it.

    Each table is reduced to one row for each work *before* the joins. Joining first and
    counting later would multiply the rows: a work with 10 editions and 5 ratings would
    have 50.
    """
    from pyspark.sql import functions as F

    by_edition = editions.groupBy("work_id").agg(
        F.count_distinct("canonical_edition_id").alias("editions")
    )
    by_rating = ratings.groupBy("work_id").agg(
        F.count("rating").alias("ratings"), F.avg("rating").alias("average_rating")
    )
    shelves = {
        "want_to_read": "Want to Read",
        "currently_reading": "Currently Reading",
        "already_read": "Already Read",
        "stopped_reading": "Stopped Reading",
    }
    by_shelf = reading_log.groupBy("work_id").agg(
        *[F.count_if(F.col("shelf") == shelf).alias(name) for name, shelf in shelves.items()]
    )
    return (
        works.select("work_id")
        .join(by_edition, "work_id", "left")
        .join(by_rating, "work_id", "left")
        .join(by_shelf, "work_id", "left")
        # No ratings is a count of 0, but not an average of 0: that stays NULL.
        .fillna(0, subset=["editions", "ratings", *shelves])
    )


# For each table, in the order they are built: the tables it needs, from the staging or from
# this layer, and the function that builds it.
TABLES = {
    "works": (["staging.works", "staging.subset_works"], build_works),
    "work_authors": (
        ["staging.works", "staging.subset_works", "staging.authors", "staging.author_duplicates"],
        build_work_authors,
    ),
    "authors": (["staging.authors", "work_authors"], build_authors),
    "editions": (["staging.editions", "works", "staging.edition_duplicates"], build_editions),
    "edition_languages": (["staging.editions", "editions"], build_edition_languages),
    "edition_isbns": (["staging.editions", "editions"], build_edition_isbns),
    "ratings": (["staging.ratings", "works", "editions"], build_events),
    "reading_log": (["staging.reading_log", "works", "editions"], build_events),
    "work_stats": (["works", "editions", "ratings", "reading_log"], build_work_stats),
}


def _prefix(name: str, snapshot: date) -> str:
    """Start of the keys of a table named as in ``TABLES``."""
    if name.startswith("staging."):
        return staging.table_prefix(name.removeprefix("staging."), snapshot)
    return curated_prefix(name, snapshot)


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns the process exit code: 0 on success, 1 on error."""
    args = parse_arguments(argv, "Build the Open Library curated tables.", tuple(TABLES))

    try:
        storage = s3_settings(environ)
        client = s3_client(storage)
        snapshot = args.date or latest_snapshot(client, storage.bucket, SOURCE)
        lake = lake_url(environ)
        for table in args.names:
            prefix = curated_prefix(table, snapshot)
            if is_complete(client, storage.bucket, prefix) and not args.force:
                logger.info("Skipping %s: %s/%s is already complete", table, lake, prefix)
                continue
            started = time.monotonic()
            spark = spark_session("openlibrary-curated", environ)
            needed, build = TABLES[table]
            prefixes = [_prefix(name, snapshot) for name in needed]
            frames = read_tables(spark, client, storage.bucket, prefixes)
            rows = write_table(build(*frames, snapshot), f"{lake}/{prefix}")
            logger.info("%s: %d rows (%.0f s)", table, rows, time.monotonic() - started)
    except (SettingError, *STORAGE_ERRORS) as exc:
        logger.error("Curated tables not built: %s", exc)
        return 1

    logger.info("Curated tables of %s: %s", snapshot, ", ".join(args.names))
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
