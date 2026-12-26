"""Build the Open Library staging tables with Spark.

Reads the records of ``openlibrary_records`` (Parquet with the JSON still as text) and the
dumps of ratings and reading log, and writes one table per entity::

    s3://$S3_BUCKET/staging/openlibrary/<YYYY-MM-DD>/<table>/

- ``authors``: author_id, name, alternate_names, birth_date, death_date
- ``works``: work_id, title, subtitle, author_ids, subjects, first_publish_date,
  first_publish_year
- ``editions``: edition_id, title, subtitle, work_ids, author_ids, publish_date, languages,
  isbn_13, invalid_isbns, publishers, number_of_pages, publish_year
- ``ratings``: work_id, edition_id, rating, date
- ``reading_log``: work_id, edition_id, shelf, date
- ``author_duplicates``: author_id, canonical_id
- ``edition_duplicates``: edition_id, canonical_id
- ``subset_works``: work_id, first_year, in_period, has_readers

The last three are built from the others and must be rebuilt after them. The duplicates are
the records that describe the same person or book as an older one, ``canonical_id``
(decision D49). ``subset_works`` lists the works that go on to the curated layer (decision
D50). Nothing is deleted from the other tables.

The first three also keep ``revision`` and ``last_modified``. Fields with several values are
array columns (decision D46): one row per entity here, bridge tables in the curated layer. A
missing list is an empty array, a missing or blank text is NULL. Identifiers lose their path:
``/authors/OL1A`` becomes ``OL1A``.

A table with ``_SUCCESS`` is complete and is not written again, unless ``--force`` is given.
Run it with ``make openlibrary-staging`` or, inside the Spark container::

    python -m literary_data_platform.transform.openlibrary_staging [--force] [TABLE ...]
"""

from __future__ import annotations

import argparse
import logging
import time
from collections.abc import Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING

from literary_data_platform.config import SettingError, load_env_file
from literary_data_platform.ingestion.openlibrary import raw_key
from literary_data_platform.object_storage import STORAGE_ERRORS, s3_client, s3_settings
from literary_data_platform.raw_layer import (
    IncompleteSnapshotError,
    latest_snapshot,
    read_manifest,
)
from literary_data_platform.transform.openlibrary_records import (
    SOURCE,
    is_complete,
    records_prefix,
)
from literary_data_platform.transform.spark_session import lake_url, spark_session

if TYPE_CHECKING:
    from pyspark.sql import Column, DataFrame, SparkSession

logger = logging.getLogger(__name__)

TABLES = (
    "authors",
    "works",
    "editions",
    "ratings",
    "reading_log",
    "author_duplicates",
    "edition_duplicates",
    "subset_works",
)

# The JSON fields to read, for each dump. The schema is written here and not inferred:
# inferring it would read every record twice, and one odd record could change the type of a
# column. A value of another type becomes NULL and fills _corrupt with the whole record.
# The author of a work is a STRING because it has two forms, {"key": "/authors/OL1A"} and,
# in a few records, "/authors/OL1A": Spark gives the text of both.
JSON_SCHEMAS = {
    "authors": """
        key STRING, name STRING, alternate_names ARRAY<STRING>,
        birth_date STRING, death_date STRING, _corrupt STRING""",
    "works": """
        key STRING, title STRING, subtitle STRING, authors ARRAY<STRUCT<author: STRING>>,
        subjects ARRAY<STRING>, first_publish_date STRING, _corrupt STRING""",
    "editions": """
        key STRING, title STRING, subtitle STRING, works ARRAY<STRUCT<key: STRING>>,
        authors ARRAY<STRUCT<key: STRING>>, publish_date STRING,
        languages ARRAY<STRUCT<key: STRING>>, isbn_10 ARRAY<STRING>, isbn_13 ARRAY<STRING>,
        publishers ARRAY<STRING>, number_of_pages INT, _corrupt STRING""",
}


# The text with the publication date, and the column with the year found in it.
PUBLICATION_COLUMNS = {
    "works": ("first_publish_date", "first_publish_year"),
    "editions": ("publish_date", "publish_year"),
}

# Exactly four digits: 1998 in "November 21, 1998", nothing in "20130106" or "200u".
YEAR_PATTERN = r"(?<!\d)\d{4}(?!\d)"

# Printing with movable type started in Europe about 1450. The few older years in the dumps
# are mostly placeholders, such as 1000 or 1200.
MIN_YEAR = 1450

# Authors can be older than printing. Years of three digits are not looked for.
MIN_BIRTH_YEAR = 1000

# The works of the subset by language and period (decisions D1 and D50).
SUBSET_LANGUAGE = "eng"
SUBSET_YEARS = (1800, 1930)


# Codes that are not in the MARC list used by Open Library, with the one to use. cmn and yue
# (Mandarin and Cantonese) come from ISO 639-3: the MARC list has only chi, Chinese. esp and
# gae are the retired codes of Esperanto and Scottish Gaelic.
LANGUAGE_REPLACEMENTS = {"cmn": "chi", "yue": "chi", "esp": "epo", "gae": "gla"}

# "Undetermined": the same as no language.
UNKNOWN_LANGUAGE = "und"


def table_prefix(table: str, snapshot: date) -> str:
    """Start of the keys of a staging table."""
    return f"staging/{SOURCE}/{snapshot.isoformat()}/{table}/"


def _text(value: Column) -> Column:
    """Text without spaces around it and NUL characters; NULL if nothing is left.

    JSON allows the character NUL (``\\u0000``), PostgreSQL does not.
    """
    from pyspark.sql import functions as F

    return F.nullif(F.trim(F.translate(value, "\x00", "")), F.lit(""))


def _identifier(value: Column, letter: str) -> Column:
    """The identifier inside a key: ``/authors/OL1A`` gives ``OL1A``; NULL if there is none."""
    from pyspark.sql import functions as F

    return F.nullif(F.regexp_extract(value, rf"OL\d+{letter}\b", 0), F.lit(""))


def _array(values: Column, convert) -> Column:
    """Apply ``convert`` to every element, without NULLs and repetitions, in the same order.

    A missing list becomes an empty array.
    """
    from pyspark.sql import functions as F

    converted = F.array_distinct(F.array_compact(F.transform(values, convert)))
    return F.coalesce(converted, F.array().cast("array<string>"))


def language_text(key: Column) -> Column:
    """The code in a key such as ``/languages/eng``, as it is written."""
    from pyspark.sql import functions as F

    return _text(F.regexp_replace(key, "^/languages/", ""))


def language_code(code: Column) -> Column:
    """The MARC code to use instead of ``code``; NULL if the language is unknown.

    One flat chain of conditions. Nesting them (``code = when(...).otherwise(code)`` in a
    loop) would double the expression at every step, because it contains ``code`` twice.
    """
    from pyspark.sql import functions as F

    chain = F.when(code == UNKNOWN_LANGUAGE, None)
    for old, new in LANGUAGE_REPLACEMENTS.items():
        chain = chain.when(code == old, new)
    return chain.otherwise(code)


def isbn_characters(value: Column) -> Column:
    """An ISBN without hyphens, spaces and invisible characters, in upper case."""
    from pyspark.sql import functions as F

    return F.upper(F.regexp_replace(value, "[^0-9A-Za-z]", ""))


def isbn_13(clean: Column) -> Column:
    """An ISBN of 10 or 13 digits as ISBN-13, NULL if it is not valid (decision D48).

    ``clean`` is the result of ``isbn_characters``, already computed: it appears tens of times
    in this formula, and Spark would repeat its regular expression every time.

    The last digit of an ISBN is computed from the others, so it reveals typing mistakes:

    - ISBN-13: the digits are multiplied by 1, 3, 1, 3, ... and the sum must be a multiple
      of 10;
    - ISBN-10: the digits are multiplied by 10, 9, ..., 1 and the sum must be a multiple of
      11. The last one can be X, which stands for 10.

    An ISBN-10 becomes an ISBN-13 with 978 in front and a new last digit.
    """
    from pyspark.sql import functions as F

    def weighted_sum(text: Column, weights: Sequence[int]) -> Column:
        # try_cast: Spark may compute this also for a value that is not a number.
        digits = [
            F.substring(text, i, 1).try_cast("int") * w for i, w in enumerate(weights, start=1)
        ]
        return sum(digits[1:], digits[0])

    def with_check_digit(first_12: Column) -> Column:
        total = weighted_sum(first_12, [1, 3] * 6)
        return F.concat(first_12, F.pmod(10 - total % 10, F.lit(10)).cast("string"))

    last = F.substring(clean, 10, 1)
    last_value = F.when(last == "X", 10).otherwise(last.try_cast("int"))
    valid_10 = (
        clean.rlike(r"^\d{9}[\dX]$")
        # Ten equal digits, such as 0000000000, pass the check but are placeholders.
        & ~clean.rlike(r"^(\d)\1{9}$")
        & ((weighted_sum(clean, range(10, 1, -1)) + last_value) % 11 == 0)
    )
    # Every book number starts with 978 or 979; 977, for example, is for periodicals.
    valid_13 = clean.rlike(r"^97[89]\d{10}$") & (
        with_check_digit(F.substring(clean, 1, 12)) == clean
    )
    converted = with_check_digit(F.concat(F.lit("978"), F.substring(clean, 1, 9)))
    return F.when(valid_13, clean).when(valid_10, converted)


def single_year(text: Column, min_year: int, max_year: int) -> Column:
    """The year written in a free-text date, NULL when in doubt (decision D47).

    There is a year only if the text has a single plausible one. The same year twice
    (``2007;2007``) is no doubt; ``between 1995 and 1999`` is, and so is ``200u``.
    """
    from pyspark.sql import functions as F

    found = F.regexp_extract_all(text, F.lit(YEAR_PATTERN), F.lit(0)).cast("array<int>")
    years = F.array_distinct(F.filter(found, lambda year: year.between(min_year, max_year)))
    return F.when(F.size(years) == 1, F.get(years, F.lit(0)))


def publication_year(text: Column, max_year: int) -> Column:
    """The year of a publication date, from the start of printing to ``max_year``."""
    return single_year(text, MIN_YEAR, max_year)


def parse_json(records: DataFrame, dump: str) -> DataFrame:
    """Add to the records the column ``r`` with the fields of ``JSON_SCHEMAS``."""
    from pyspark.sql import functions as F

    options = {"columnNameOfCorruptRecord": "_corrupt"}
    return records.withColumn("r", F.from_json("json", JSON_SCHEMAS[dump], options))


def build_authors(parsed: DataFrame) -> DataFrame:
    """One row per author."""
    from pyspark.sql import functions as F

    return parsed.select(
        _identifier(F.col("key"), "A").alias("author_id"),
        _text(F.col("r.name")).alias("name"),
        _array(F.col("r.alternate_names"), _text).alias("alternate_names"),
        _text(F.col("r.birth_date")).alias("birth_date"),
        _text(F.col("r.death_date")).alias("death_date"),
        "revision",
        "last_modified",
    )


def build_works(parsed: DataFrame) -> DataFrame:
    """One row per work."""
    from pyspark.sql import functions as F

    authors = _array(F.col("r.authors"), lambda item: _identifier(item["author"], "A"))
    return parsed.select(
        _identifier(F.col("key"), "W").alias("work_id"),
        _text(F.col("r.title")).alias("title"),
        _text(F.col("r.subtitle")).alias("subtitle"),
        authors.alias("author_ids"),
        _array(F.col("r.subjects"), _text).alias("subjects"),
        _text(F.col("r.first_publish_date")).alias("first_publish_date"),
        "revision",
        "last_modified",
    )


def build_editions(parsed: DataFrame) -> DataFrame:
    """One row per edition."""
    from pyspark.sql import functions as F

    works = _array(F.col("r.works"), lambda item: _identifier(item["key"], "W"))
    authors = _array(F.col("r.authors"), lambda item: _identifier(item["key"], "A"))
    codes = F.transform("r.languages", lambda item: language_text(item["key"]))
    languages = _array(codes, language_code)
    # Both lists together: some values are in the wrong one. NULL marks an ISBN not valid.
    no_isbn = F.array().cast("array<string>")
    values = F.concat(F.coalesce("r.isbn_13", no_isbn), F.coalesce("r.isbn_10", no_isbn))
    # Two steps, so that every value is cleaned once.
    isbns = F.transform(F.transform(values, isbn_characters), isbn_13)
    parsed = parsed.withColumn("isbns", isbns)
    return parsed.select(
        _identifier(F.col("key"), "M").alias("edition_id"),
        _text(F.col("r.title")).alias("title"),
        _text(F.col("r.subtitle")).alias("subtitle"),
        works.alias("work_ids"),
        authors.alias("author_ids"),
        _text(F.col("r.publish_date")).alias("publish_date"),
        languages.alias("languages"),
        F.array_distinct(F.array_compact("isbns")).alias("isbn_13"),
        F.size(F.filter("isbns", lambda isbn: isbn.isNull())).alias("invalid_isbns"),
        _array(F.col("r.publishers"), _text).alias("publishers"),
        F.col("r.number_of_pages").alias("number_of_pages"),
        "revision",
        "last_modified",
    )


def build_events(lines: DataFrame, name: str, kind: str) -> DataFrame:
    """Table of ratings or reading log, from the lines of the dump (column ``value``).

    ``name`` and ``kind`` are the name and type of the third column. A missing edition is
    written ``\\N`` in the dump and has no identifier inside, so it becomes NULL.
    """
    from pyspark.sql import functions as F

    parts = lines.select(F.split("value", "\t").alias("parts"))
    return parts.select(
        _identifier(F.get("parts", F.lit(0)), "W").alias("work_id"),
        _identifier(F.get("parts", F.lit(1)), "M").alias("edition_id"),
        F.get("parts", F.lit(2)).try_cast(kind).alias(name),
        F.get("parts", F.lit(3)).try_cast("date").alias("date"),
    )


def _comparable(text: Column) -> Column:
    """Text to compare names and titles: lower case, only letters, accents and digits."""
    from pyspark.sql import functions as F

    return F.nullif(F.regexp_replace(F.lower(text), r"[^\p{L}\p{M}\p{N}]", ""), F.lit(""))


def find_duplicates(rows: DataFrame, identifier: str, *key: Column) -> DataFrame:
    """Rows with the same ``key`` as an older one: ``identifier`` and ``canonical_id``.

    The canonical record is the one with the smallest number in the identifier, the first
    that was created: the choice does not change when newer records arrive. A row with a NULL
    in the key is never a duplicate, and it is removed before the shuffle: the rows without a
    key would all end up in the same partition.
    """
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    names = [f"key_{i}" for i in range(len(key))]
    # As a number: as text, OL10M would come before OL9M.
    number = F.regexp_extract(identifier, r"\d+", 0).cast("bigint")
    keyed = rows.select(
        identifier,
        number.alias("number"),
        *[column.alias(name) for column, name in zip(key, names, strict=True)],
    ).dropna(subset=names)
    oldest = F.min_by(identifier, "number").over(Window.partitionBy(*names))
    return (
        keyed.withColumn("canonical_id", oldest)
        .where(F.col(identifier) != F.col("canonical_id"))
        .select(identifier, "canonical_id")
    )


def find_author_duplicates(authors: DataFrame, snapshot: date) -> DataFrame:
    """Authors with the same name and the same year of birth."""
    from pyspark.sql import functions as F

    born = single_year(F.col("birth_date"), MIN_BIRTH_YEAR, snapshot.year)
    return find_duplicates(authors, "author_id", _comparable(F.col("name")), born)


def find_edition_duplicates(editions: DataFrame, snapshot: date) -> DataFrame:
    """Editions with the same ISBN and the same title.

    An edition with several ISBNs is compared by the smallest one, so that every edition is
    in one group only.
    """
    from pyspark.sql import functions as F

    return find_duplicates(
        editions, "edition_id", F.array_min("isbn_13"), _comparable(F.col("title"))
    )


def select_works(
    works: DataFrame,
    editions: DataFrame,
    ratings: DataFrame,
    reading_log: DataFrame,
    snapshot: date,
) -> DataFrame:
    """The works of the subset: of the chosen period, or with readers (decision D50).

    ``in_period``: the work has an edition in ``SUBSET_LANGUAGE`` and its first year, the
    earliest among its own and the ones of its editions, is in ``SUBSET_YEARS``.
    ``has_readers``: it is in the ratings or in the reading log.
    """
    from pyspark.sql import functions as F

    by_work = (
        editions.select(
            F.explode("work_ids").alias("work_id"),
            "publish_year",
            F.array_contains("languages", SUBSET_LANGUAGE).alias("in_language"),
        )
        .groupBy("work_id")
        .agg(
            F.min("publish_year").alias("first_edition_year"),
            F.bool_or("in_language").alias("in_language"),
        )
    )
    readers = ratings.select("work_id").union(reading_log.select("work_id")).distinct()
    readers = readers.withColumn("has_readers", F.lit(True))
    first_year = F.least("first_publish_year", "first_edition_year")  # ignores the NULLs
    in_period = F.col("in_language") & first_year.between(*SUBSET_YEARS)
    return (
        # From works, so that a rating of a work that does not exist any more adds nothing.
        works.select("work_id", "first_publish_year")
        .join(by_work, "work_id", "left")
        .join(readers, "work_id", "left")
        .select(
            "work_id",
            first_year.alias("first_year"),
            # NULL without editions, without a year or without readers: it means no.
            F.coalesce(in_period, F.lit(False)).alias("in_period"),
            F.coalesce("has_readers", F.lit(False)).alias("has_readers"),
        )
        .where("in_period OR has_readers")
    )


RECORD_TABLES = {"authors": build_authors, "works": build_works, "editions": build_editions}
EVENT_TABLES = {
    "ratings": ("ratings", "rating", "int"),
    "reading_log": ("reading-log", "shelf", "string"),
}
# Tables built from other staging tables: the ones they need, and the function.
DERIVED_TABLES = {
    "author_duplicates": (("authors",), find_author_duplicates),
    "edition_duplicates": (("editions",), find_edition_duplicates),
    "subset_works": (("works", "editions", "ratings", "reading_log"), select_works),
}


def write_table(table: DataFrame, path: str) -> int:
    """Write a table as Parquet, counting its rows on the way."""
    from pyspark.sql import Observation
    from pyspark.sql import functions as F

    counts = Observation()
    table = table.observe(counts, F.count(F.lit(1)).alias("rows"))
    table.write.mode("overwrite").parquet(path, compression="zstd")
    return counts.get["rows"]


def stage_records(
    spark: SparkSession, source: str, target: str, table: str, snapshot: date
) -> None:
    """Build authors, works or editions from the Parquet records in ``source``."""
    from pyspark.sql import Observation
    from pyspark.sql import functions as F

    odd = Observation()
    parsed = parse_json(spark.read.parquet(source), table).observe(
        odd,
        # No key: the text is not JSON at all. Otherwise only some fields were lost.
        F.count_if(F.col("r.key").isNull()).alias("unreadable"),
        F.count_if(F.col("r.key").isNotNull() & F.col("r._corrupt").isNotNull()).alias("partial"),
    )
    built = RECORD_TABLES[table](parsed.where("r.key IS NOT NULL"))
    # The identifier is the first column. A few editions have a key of another form, such as
    # /books/ia:woodturning00barr: no other table can refer to them.
    identifier = F.col(built.columns[0])
    unidentified = Observation()
    built = built.observe(unidentified, F.count_if(identifier.isNull()).alias("rows"))
    built = built.where(identifier.isNotNull())
    years = Observation()
    if table in PUBLICATION_COLUMNS:
        text, year = PUBLICATION_COLUMNS[table]
        # Books announced for the next year are already in the catalogue.
        built = built.withColumn(year, publication_year(F.col(text), snapshot.year + 1)).observe(
            years,
            F.count(text).alias("dates"),
            F.count(year).alias("years"),
        )
    rows = write_table(built, target)
    logger.info("%s: %d rows", table, rows)
    if table in PUBLICATION_COLUMNS:
        logger.info("%s: a year in %d of %d dates", table, years.get["years"], years.get["dates"])
    if unidentified.get["rows"]:
        logger.warning(
            "%s: discarded %d records without an identifier", table, unidentified.get["rows"]
        )
    if odd.get["unreadable"]:
        logger.warning("%s: discarded %d records, not JSON", table, odd.get["unreadable"])
    if odd.get["partial"]:
        logger.warning(
            "%s: %d records with a field of an unexpected type, now NULL",
            table,
            odd.get["partial"],
        )


def stage_events(spark: SparkSession, source: str, target: str, table: str) -> None:
    """Build ratings or reading_log from the dump in ``source``."""
    from pyspark.sql import Observation
    from pyspark.sql import functions as F

    _, name, kind = EVENT_TABLES[table]
    valid = F.col("work_id").isNotNull() & F.col(name).isNotNull() & F.col("date").isNotNull()
    odd = Observation()
    events = build_events(spark.read.text(source, lineSep="\n"), name, kind)
    events = events.observe(odd, F.count_if(~valid).alias("discarded")).where(valid)
    logger.info("%s: %d rows", table, write_table(events, target))
    if odd.get["discarded"]:
        logger.warning("%s: discarded %d malformed rows", table, odd.get["discarded"])


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns the process exit code: 0 on success, 1 on error."""
    parser = argparse.ArgumentParser(description="Build the Open Library staging tables.")
    parser.add_argument(
        "tables",
        nargs="*",
        metavar="TABLE",
        help=f"tables to build, among {', '.join(TABLES)} (default: all)",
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
    tables = args.tables or TABLES
    if unknown := [table for table in tables if table not in TABLES]:
        parser.error(f"unknown table: {', '.join(unknown)} (choose from {', '.join(TABLES)})")

    try:
        storage = s3_settings(environ)
        client = s3_client(storage)
        snapshot = args.date or latest_snapshot(client, storage.bucket, SOURCE)
        read_manifest(client, storage.bucket, SOURCE, snapshot)  # stops if not complete
        # Checked before the first table: a missing input must not stop the run halfway.
        for table in tables:
            if table in RECORD_TABLES and not is_complete(
                client, storage.bucket, records_prefix(table, snapshot)
            ):
                raise IncompleteSnapshotError(
                    f"no Parquet records of {table} for {snapshot}: "
                    f'run make openlibrary-records DUMPS="{table}"'
                )
        lake = lake_url(environ)
        for table in tables:
            prefix = table_prefix(table, snapshot)
            if is_complete(client, storage.bucket, prefix) and not args.force:
                logger.info("Skipping %s: %s/%s is already complete", table, lake, prefix)
                continue
            started = time.monotonic()
            spark = spark_session("openlibrary-staging", environ)
            target = f"{lake}/{prefix}"
            if table in DERIVED_TABLES:
                needed, derive = DERIVED_TABLES[table]
                sources = {name: table_prefix(name, snapshot) for name in needed}
                missing = [
                    name
                    for name, source in sources.items()
                    if not is_complete(client, storage.bucket, source)
                ]
                if missing:
                    raise IncompleteSnapshotError(
                        f"no staging table {', '.join(missing)} for {snapshot}: run "
                        f'make openlibrary-staging TABLES="{" ".join(missing)} {table}"'
                    )
                frames = [spark.read.parquet(f"{lake}/{source}") for source in sources.values()]
                logger.info("%s: %d rows", table, write_table(derive(*frames, snapshot), target))
            elif table in RECORD_TABLES:
                source = f"{lake}/{records_prefix(table, snapshot)}"
                stage_records(spark, source, target, table, snapshot)
            else:
                dump = EVENT_TABLES[table][0]
                stage_events(spark, f"{lake}/{raw_key(dump, snapshot)}", target, table)
            logger.info("%s: stored in %s (%.0f s)", table, target, time.monotonic() - started)
    except (SettingError, *STORAGE_ERRORS) as exc:
        logger.error("Staging not built: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
