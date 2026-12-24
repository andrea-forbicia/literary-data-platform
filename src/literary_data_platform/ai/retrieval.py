"""Retrieve the chunks closest to a question, with metadata filters (step 1.8.5).

The question must be embedded with the same model as the chunks (D3): the commands check
it against ``rag.load_info`` before retrieving (D34). Its vector is normalised and
compared with the chunk vectors of one chunking strategy in ``rag.chunks`` by cosine
distance (``<=>``), through the HNSW index of that strategy (D29).

bge v1.5 suggests an instruction before short queries (``QUERY_PREFIX``), and none
before the passages: questions and passages have different shapes (asymmetric
retrieval). ``encode_questions`` adds it unless told not to; step 1.8.5 measures both.

Filters (book, author, language) join the staging tables. A selective filter applied
after the graph search could leave fewer than k rows, so the query turns on pgvector's
iterative index scan, which keeps searching the graph until k rows pass the filter.

Two traps found in step 1.8.4 are avoided here: the strategy is written into the SQL as
a literal, so even a prepared, generic plan can use the partial index of that
strategy; and the ``SET LOCAL`` settings are made inside ``connection.transaction()``.
On a connection with no open transaction that block is a top-level transaction, and
the settings end with it. Inside a transaction the caller already opened, it is only a
savepoint, and the settings last until the caller's transaction ends: harmless here,
because every call sets the same two settings again before its query.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import psycopg
from psycopg import sql

from literary_data_platform.ai.chunking import STRATEGIES
from literary_data_platform.ai.load_rag import vector_literal

# Instruction for queries recommended by the model card of bge-small-en-v1.5.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


@dataclass(frozen=True)
class Filters:
    """Optional restrictions on the chunks searched. Empty means no restriction."""

    ebook_ids: Sequence[int] = field(default_factory=tuple)
    author: str | None = None  # part of an author's name, case-insensitive: "austen"
    language: str | None = None  # catalogue code: "en"


@dataclass(frozen=True)
class Hit:
    """One retrieved chunk, with what a citation needs."""

    rank: int  # 1 = closest
    ebook_id: int
    title: str
    author: str | None  # first contributor with role Author, if any (not an illustrator)
    chapter_number: int
    chapter_label: str
    chunk_index: int
    distance: float  # cosine distance: 0 = same direction, 2 = opposite
    text: str


def encode_questions(model: Any, questions: Sequence[str], use_prefix: bool = True) -> np.ndarray:
    """Normalised vectors of ``questions`` with a sentence-transformers ``model``."""
    texts = [QUERY_PREFIX + q if use_prefix else q for q in questions]
    return model.encode(texts, normalize_embeddings=True, convert_to_numpy=True)


def _like_literal(text: str) -> str:
    """``text`` with the LIKE wildcards escaped, so that they match only themselves."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _filter_sql(filters: Filters) -> tuple[sql.Composable, dict[str, Any]]:
    clauses: list[sql.Composable] = []
    params: dict[str, Any] = {}
    if filters.ebook_ids:
        clauses.append(sql.SQL("c.ebook_id = ANY(%(ebook_ids)s)"))
        params["ebook_ids"] = list(filters.ebook_ids)
    if filters.author:
        clauses.append(
            sql.SQL(
                "EXISTS (SELECT 1 FROM staging.gutenberg_book_authors ba "
                "JOIN staging.gutenberg_authors a USING (author_key) "
                "WHERE ba.ebook_id = c.ebook_id AND ba.role = 'Author' "
                "AND a.name ILIKE %(author)s ESCAPE '\\')"
            )
        )
        params["author"] = f"%{_like_literal(filters.author)}%"
    if filters.language:
        clauses.append(
            sql.SQL(
                "EXISTS (SELECT 1 FROM staging.gutenberg_book_languages l "
                "WHERE l.ebook_id = c.ebook_id AND l.language = %(language)s)"
            )
        )
        params["language"] = filters.language
    where = sql.SQL("").join(sql.SQL(" AND ") + clause for clause in clauses)
    return where, params


def retrieve(
    connection: psycopg.Connection[Any],
    query_vector: Sequence[float],
    strategy: str,
    k: int,
    ef_search: int,
    filters: Filters | None = None,
) -> list[Hit]:
    """The ``k`` chunks of ``strategy`` closest to ``query_vector``, closest first.

    ``ef_search`` is the number of candidates HNSW keeps while searching (1-1000,
    ``HNSW_EF_SEARCH``): higher finds more of the true neighbours and is slower (D29).

    Raises:
        ValueError: unknown strategy or k below 1.
    """
    if strategy not in STRATEGIES:
        raise ValueError(f"unknown strategy {strategy!r}; expected one of {STRATEGIES}")
    if k < 1:
        raise ValueError(f"k must be at least 1, got {k}")
    where, params = _filter_sql(filters or Filters())
    params.update(query=vector_literal(query_vector), k=k)

    # MATERIALIZED keeps the nearest-neighbour search (and its index) apart from the
    # joins that only add title and author to the k rows found.
    query = sql.SQL(
        """
        WITH nearest AS MATERIALIZED (
            SELECT c.ebook_id, c.chapter_number, c.chapter_label, c.chunk_index, c.text,
                   c.embedding <=> %(query)s::vector AS distance
            FROM rag.chunks AS c
            WHERE c.strategy = {strategy}{where}
            ORDER BY distance
            LIMIT %(k)s
        )
        SELECT n.ebook_id, b.title,
               (SELECT a.name FROM staging.gutenberg_book_authors ba
                JOIN staging.gutenberg_authors a USING (author_key)
                WHERE ba.ebook_id = n.ebook_id AND ba.role = 'Author'
                ORDER BY ba.position LIMIT 1) AS author,
               n.chapter_number, n.chapter_label, n.chunk_index, n.distance, n.text
        FROM nearest AS n
        JOIN staging.gutenberg_books AS b USING (ebook_id)
        ORDER BY n.distance
        """
    ).format(strategy=sql.Literal(strategy), where=where)

    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(f"SET LOCAL hnsw.ef_search = {int(ef_search)}")
        cursor.execute("SET LOCAL hnsw.iterative_scan = strict_order")
        rows = cursor.execute(query, params).fetchall()
    return [Hit(rank, *row) for rank, row in enumerate(rows, start=1)]
