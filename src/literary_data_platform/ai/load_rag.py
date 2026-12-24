"""Load the RAG chunks and their embeddings into PostgreSQL with pgvector (step 1.8.4).

Input: ``chunks.parquet`` and ``embeddings.parquet`` of the latest RAG snapshot
(steps 1.8.2 and 1.8.3). Output: the table ``rag.chunks`` of ``sql/rag_chunks.sql``,
with the HNSW indexes of ``sql/rag_indexes.sql`` (decision D29).

Everything happens in one transaction: recreate the table, COPY the rows, build the
indexes, ``ANALYZE``. A failure rolls back to the previous table.

The same transaction writes ``rag.load_info`` (D34), one row with the snapshot and the
embedding model loaded. ``read_load_info`` and ``check_embedding_model`` let the readers
refuse a question embedded with another model: a different model with 384 dimensions
fits the column and gives meaningless distances, with no error from the database.

``rag.chunks`` references ``staging.gutenberg_texts``: load the staging first
(``make gutenberg-load``). Reloading the staging drops its tables with CASCADE, which
also drops this foreign key, so reload the RAG after it.

``--recall N`` then measures recall@10 of the HNSW indexes against exact search, using
N chunk vectors of each strategy as queries. Run it with ``make rag-load`` or::

    python -m literary_data_platform.ai.load_rag [--date YYYY-MM-DD] [--recall N]
"""

from __future__ import annotations

import argparse
import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from importlib import resources
from typing import Any

import numpy as np
import pandas as pd
import psycopg

from literary_data_platform.ai.build_chunks import rag_dir
from literary_data_platform.ai.embed_chunks import KEY, latest_chunks_snapshot
from literary_data_platform.config import (
    SettingError,
    load_env_file,
    postgres_conninfo,
    require_path,
)
from literary_data_platform.transform.gutenberg_catalog import StagingError
from literary_data_platform.transform.load_gutenberg import LoadError, copy_table

logger = logging.getLogger(__name__)

SCHEMA = "rag"
TABLE = "chunks"


def read_sql(name: str) -> str:
    """A SQL file shipped with this package, in ``sql/``."""
    return resources.files(__package__).joinpath("sql", name).read_text(encoding="utf-8")


def vector_literal(vector: Sequence[float]) -> str:
    """Text form of a vector for pgvector: ``[0.1,-0.2,...]``.

    ``%.9g`` keeps 9 significant digits, enough to write a float32 and read back the
    same float32.
    """
    return "[" + ",".join(f"{value:.9g}" for value in vector) + "]"


def join_chunks_and_embeddings(chunks: pd.DataFrame, embeddings: pd.DataFrame) -> pd.DataFrame:
    """One row per chunk with its embedding, ready for COPY into ``rag.chunks``.

    Raises:
        LoadError: a chunk has no embedding or an embedding has no chunk (files from
            different runs).
    """
    merged = chunks.merge(embeddings, on=KEY, how="outer", indicator=True, validate="1:1")
    unmatched = merged[merged["_merge"] != "both"]
    if len(unmatched):
        raise LoadError(
            f"{len(unmatched)} chunks and embeddings do not match: "
            "run make rag-chunks and make rag-embeddings again"
        )
    merged = merged.drop(columns="_merge")
    merged["embedding"] = [vector_literal(vector) for vector in merged["embedding"]]
    return merged


def load_rag(connection: psycopg.Connection[Any], table: pd.DataFrame, snapshot: date) -> float:
    """Recreate ``rag.chunks``, COPY ``table`` and build the indexes, in one transaction.

    ``snapshot`` is the date of the RAG folder ``table`` comes from: it is recorded in
    ``rag.load_info`` with the embedding model.

    Returns the seconds spent building the HNSW indexes.

    Raises:
        LoadError: the columns do not match the table, or the vectors do not all come
            from one model.
        psycopg.Error: the database rejected the load. Nothing changed.
    """
    models = sorted(table["model"].unique())
    if len(models) != 1:
        raise LoadError(f"the chunks must be embedded with exactly one model, found {models}")
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(read_sql("rag_chunks.sql"))
        copy_table(cursor, TABLE, table, schema=SCHEMA)
        started = time.perf_counter()
        cursor.execute(read_sql("rag_indexes.sql"))
        index_seconds = time.perf_counter() - started
        cursor.execute(
            "INSERT INTO rag.load_info (snapshot, model) VALUES (%s, %s)", (snapshot, models[0])
        )
        cursor.execute("ANALYZE rag.chunks")
    return index_seconds


@dataclass(frozen=True)
class LoadInfo:
    """What ``rag.chunks`` holds, from ``rag.load_info``."""

    snapshot: date
    model: str


def read_load_info(connection: psycopg.Connection[Any]) -> LoadInfo:
    """Snapshot and embedding model of the chunks in the database.

    Raises:
        LoadError: the RAG was never loaded, or by a version without ``rag.load_info``.
    """
    try:
        with connection.transaction():
            row = connection.execute("SELECT snapshot, model FROM rag.load_info").fetchone()
    except (psycopg.errors.UndefinedTable, psycopg.errors.InvalidSchemaName):
        row = None
    if row is None:
        raise LoadError("the database does not say which RAG chunks it holds: run make rag-load")
    return LoadInfo(*row)


def check_embedding_model(info: LoadInfo, model_name: str) -> None:
    """Refuse to compare questions with chunks embedded by another model.

    Raises:
        LoadError: ``model_name`` is not the model of the loaded chunks.
    """
    if info.model != model_name:
        raise LoadError(
            f"EMBEDDING_MODEL is {model_name}, but the chunks in the database were embedded "
            f"with {info.model}: use that model, or run make rag-chunks, make rag-embeddings "
            "and make rag-load"
        )


@dataclass(frozen=True)
class Recall:
    """Recall of the HNSW index of one strategy against exact search."""

    strategy: str
    queries: int
    k: int
    ef_search: int
    recall: float  # share of the exact top-k found by the index, averaged
    exact_ms: float  # median time of an exact query
    hnsw_ms: float  # median time of an index query
    uses_index: bool  # the plan of the index query really uses the HNSW index


_NEAREST = (
    "SELECT ebook_id, chapter_number, chunk_index FROM rag.chunks "
    "WHERE strategy = %(strategy)s ORDER BY embedding <=> %(query)s::vector LIMIT %(k)s"
)


def _prefer_index(cursor: psycopg.Cursor[Any], ef_search: int) -> None:
    """Make the index query use HNSW, with ``ef_search`` candidates.

    On small tables the planner rightly prefers an exact plan: a sequential scan, or a
    bitmap scan of the primary key, whose first column is the strategy. The
    measurement would then compare exact search with itself.
    """
    cursor.execute("SET LOCAL enable_seqscan = off")
    cursor.execute("SET LOCAL enable_bitmapscan = off")
    cursor.execute(f"SET LOCAL hnsw.ef_search = {int(ef_search)}")


def measure_recall(
    connection: psycopg.Connection[Any], strategy: str, queries: int, k: int, ef_search: int
) -> Recall:
    """Recall@k of the HNSW index of ``strategy``, with chunk vectors as queries.

    The queries are ``queries`` chunks of the strategy, chosen by a hash of their key,
    so every run uses the same ones. Exact search is forced by disabling index scans;
    the index query by disabling sequential and bitmap scans.

    Every query runs with ``prepare=False``. psycopg prepares a statement after five
    executions, and PostgreSQL may then reuse a generic plan: one made without the
    parameter values, which cannot use a partial index (``WHERE strategy = 'fixed'``),
    and which ignores later ``SET LOCAL`` changes. The measurement would silently
    compare the wrong plans.
    """
    # Every block below must be a top-level transaction: SET LOCAL lasts until the end
    # of the top-level transaction, not of a savepoint. Inside an open transaction,
    # connection.transaction() only makes savepoints, and the first
    # "SET LOCAL enable_indexscan = off" would stay on for every later query.
    if connection.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        raise LoadError("measure_recall needs a connection with no open transaction")
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            "SELECT embedding::text FROM rag.chunks WHERE strategy = %s "
            "ORDER BY md5(ebook_id || '-' || chapter_number || '-' || chunk_index) LIMIT %s",
            (strategy, queries),
        )
        vectors = [vector for (vector,) in cursor.fetchall()]

    hits, exact_times, hnsw_times = 0, [], []
    for vector in vectors:
        params = {"strategy": strategy, "query": vector, "k": k}
        with connection.transaction(), connection.cursor() as cursor:
            cursor.execute("SET LOCAL enable_indexscan = off")
            started = time.perf_counter()
            exact = set(cursor.execute(_NEAREST, params, prepare=False).fetchall())
            exact_times.append(time.perf_counter() - started)
        with connection.transaction(), connection.cursor() as cursor:
            _prefer_index(cursor, ef_search)
            started = time.perf_counter()
            approximate = set(cursor.execute(_NEAREST, params, prepare=False).fetchall())
            hnsw_times.append(time.perf_counter() - started)
        hits += len(exact & approximate)

    with connection.transaction(), connection.cursor() as cursor:
        _prefer_index(cursor, ef_search)
        plan = cursor.execute(
            "EXPLAIN " + _NEAREST,
            {"strategy": strategy, "query": vectors[0], "k": k},
            prepare=False,
        ).fetchall()
    uses_index = any("hnsw" in line for (line,) in plan)

    return Recall(
        strategy=strategy,
        queries=len(vectors),
        k=k,
        ef_search=ef_search,
        recall=hits / (k * len(vectors)) if vectors else 0.0,
        exact_ms=float(np.median(exact_times)) * 1000 if vectors else 0.0,
        hnsw_ms=float(np.median(hnsw_times)) * 1000 if vectors else 0.0,
        uses_index=uses_index,
    )


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns 0 on success, 1 on error."""
    parser = argparse.ArgumentParser(description="Load the RAG chunks into pgvector.")
    parser.add_argument("--date", type=date.fromisoformat, default=None)
    parser.add_argument(
        "--recall",
        type=int,
        default=0,
        metavar="N",
        help="after loading, measure recall@10 with N queries per strategy",
    )
    args = parser.parse_args(argv)

    try:
        data_dir = require_path("DATA_DIR", environ)
        conninfo = postgres_conninfo(environ)
        snapshot = args.date or latest_chunks_snapshot(data_dir)
        folder = rag_dir(data_dir, snapshot)
        table = join_chunks_and_embeddings(
            pd.read_parquet(folder / "chunks.parquet"),
            pd.read_parquet(folder / "embeddings.parquet"),
        )
    except (SettingError, StagingError, LoadError, FileNotFoundError) as exc:
        logger.error("%s", exc)
        return 1

    started = time.perf_counter()
    try:
        with psycopg.connect(conninfo) as connection:
            index_seconds = load_rag(connection, table, snapshot)
            logger.info(
                "rag.chunks: %d rows loaded in %.1f s (HNSW indexes %.1f s)",
                len(table),
                time.perf_counter() - started,
                index_seconds,
            )
            for strategy in sorted(table["strategy"].unique()) if args.recall else []:
                for ef_search in (40, 100):
                    result = measure_recall(connection, strategy, args.recall, 10, ef_search)
                    logger.info("%s", result)
    except (LoadError, psycopg.Error) as exc:
        logger.error("Load failed, nothing changed in the database: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
