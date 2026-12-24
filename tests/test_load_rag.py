import gzip
from datetime import date

import numpy as np
import pandas as pd
import psycopg
import pytest

from literary_data_platform.ai.load_rag import (
    LoadInfo,
    check_embedding_model,
    join_chunks_and_embeddings,
    load_rag,
    measure_recall,
    read_load_info,
    read_sql,
    vector_literal,
)
from literary_data_platform.ingestion.gutenberg import catalog_path
from literary_data_platform.transform.gutenberg_catalog import build_tables, read_catalog
from literary_data_platform.transform.load_gutenberg import LoadError, load_tables

KEY = ["strategy", "ebook_id", "chapter_number", "chunk_index"]
DIMENSION = 384
SNAPSHOT = date(2026, 12, 8)


def chunks(n: int) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "strategy": ["fixed"] * n,
            "ebook_id": [1] * n,
            "chapter_number": [1] * n,
            "chapter_label": ["CHAPTER I."] * n,
            "chunk_index": list(range(n)),
            "start_char": [10 * i for i in range(n)],
            "end_char": [10 * i + 9 for i in range(n)],
            "n_tokens": [3] * n,
            "text": [f"chunk {i}" for i in range(n)],
        }
    )


def embeddings(n: int, seed: int = 0) -> pd.DataFrame:
    vectors = np.random.default_rng(seed).normal(size=(n, DIMENSION)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    frame = chunks(n)[KEY].copy()
    frame["model"] = "fake"
    frame["embedding"] = list(vectors)
    return frame


# --- unit tests -----------------------------------------------------------------------


def test_vector_literal_round_trips_float32():
    vector = np.array([0.1, -1 / 3, 1e-8], dtype=np.float32)
    text = vector_literal(vector)
    assert text.startswith("[") and text.endswith("]")
    back = np.array([float(v) for v in text[1:-1].split(",")], dtype=np.float32)
    np.testing.assert_array_equal(back, vector)


def test_join_keeps_one_row_per_chunk_with_its_vector():
    table = join_chunks_and_embeddings(chunks(3), embeddings(3))
    assert len(table) == 3
    assert table["embedding"].str.startswith("[").all()


def test_join_rejects_chunks_without_embeddings():
    with pytest.raises(LoadError, match="do not match"):
        join_chunks_and_embeddings(chunks(3), embeddings(2))


def test_the_ddl_indexes_each_strategy_with_hnsw():
    indexes = read_sql("rag_indexes.sql")
    assert indexes.count("USING hnsw (embedding vector_cosine_ops)") == 2
    assert "WHERE strategy = 'fixed'" in indexes
    assert "WHERE strategy = 'paragraph'" in indexes


# --- integration tests ----------------------------------------------------------------

CATALOG_CSV = (
    "Text#,Type,Issued,Title,Language,Authors,Subjects,LoCC,Bookshelves\n"
    '1,Text,1813-01-28,Pride and Prejudice,en,"Austen, Jane, 1775-1817",Fiction,PR,\n'
)


def load_staging(conninfo: str, tmp_path) -> None:
    path = catalog_path(tmp_path, date(2026, 12, 8))
    path.parent.mkdir(parents=True)
    with gzip.open(path, "wt", encoding="utf-8") as file:
        file.write(CATALOG_CSV)
    tables = build_tables(read_catalog(path))
    tables["texts"] = pd.DataFrame(
        {
            "ebook_id": [1],
            "source_file": ["1342-0.txt"],
            "encoding": ["utf-8-sig"],
            "had_bom": [False],
            "had_crlf": [False],
            "header_chars_removed": [49],
            "footer_chars_removed": [48],
            "chars": [5],
            "text": ["Text."],
        }
    )
    with psycopg.connect(conninfo) as connection:
        load_tables(connection, tables)


@pytest.mark.integration
def test_load_rag_fills_the_table_and_builds_both_indexes(test_db, tmp_path):
    load_staging(test_db, tmp_path)
    with psycopg.connect(test_db) as connection:
        load_rag(connection, join_chunks_and_embeddings(chunks(50), embeddings(50)), SNAPSHOT)
        (count,) = connection.execute("SELECT count(*) FROM rag.chunks").fetchone()
        indexes = connection.execute(
            "SELECT indexname FROM pg_indexes WHERE schemaname = 'rag' AND indexdef LIKE '%hnsw%'"
        ).fetchall()
        title, author = connection.execute(
            "SELECT b.title, a.name FROM rag.chunks c "
            "JOIN staging.gutenberg_books b USING (ebook_id) "
            "JOIN staging.gutenberg_book_authors ba USING (ebook_id) "
            "JOIN staging.gutenberg_authors a USING (author_key) LIMIT 1"
        ).fetchone()
    assert count == 50
    assert len(indexes) == 2
    assert (title, author) == ("Pride and Prejudice", "Austen, Jane")


@pytest.mark.integration
def test_the_stored_vector_is_the_computed_one(test_db, tmp_path):
    load_staging(test_db, tmp_path)
    vectors = embeddings(3)
    with psycopg.connect(test_db) as connection:
        load_rag(connection, join_chunks_and_embeddings(chunks(3), vectors), SNAPSHOT)
        (text,) = connection.execute(
            "SELECT embedding::text FROM rag.chunks WHERE chunk_index = 0"
        ).fetchone()
    stored = np.array([float(v) for v in text[1:-1].split(",")], dtype=np.float32)
    np.testing.assert_array_equal(stored, vectors["embedding"][0])


@pytest.mark.integration
def test_a_chunk_of_a_book_without_text_is_rejected_and_nothing_changes(test_db, tmp_path):
    load_staging(test_db, tmp_path)
    with psycopg.connect(test_db) as connection:
        load_rag(connection, join_chunks_and_embeddings(chunks(2), embeddings(2)), SNAPSHOT)
        bad = join_chunks_and_embeddings(chunks(2), embeddings(2)).assign(ebook_id=999)
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            load_rag(connection, bad, SNAPSHOT)
        (count,) = connection.execute("SELECT count(*) FROM rag.chunks").fetchone()
    assert count == 2


@pytest.mark.integration
def test_recall_is_measured_with_the_index(test_db, tmp_path):
    load_staging(test_db, tmp_path)
    with psycopg.connect(test_db) as connection:
        load_rag(connection, join_chunks_and_embeddings(chunks(300), embeddings(300)), SNAPSHOT)
        result = measure_recall(connection, "fixed", queries=10, k=5, ef_search=100)
    assert result.queries == 10
    assert result.uses_index
    assert 0.8 <= result.recall <= 1.0  # tiny data: HNSW finds almost everything


@pytest.mark.integration
def test_recall_refuses_a_connection_inside_a_transaction(test_db, tmp_path):
    load_staging(test_db, tmp_path)
    with psycopg.connect(test_db) as connection:
        load_rag(connection, join_chunks_and_embeddings(chunks(20), embeddings(20)), SNAPSHOT)
        connection.execute("SELECT 1")  # opens a transaction: later blocks are savepoints
        with pytest.raises(LoadError, match="no open transaction"):
            measure_recall(connection, "fixed", queries=2, k=5, ef_search=40)


# --- rag.load_info (D34) --------------------------------------------------------------


def test_a_question_embedded_with_another_model_is_refused():
    info = LoadInfo(SNAPSHOT, "BAAI/bge-small-en-v1.5")
    check_embedding_model(info, "BAAI/bge-small-en-v1.5")
    with pytest.raises(LoadError, match="all-MiniLM-L6-v2.*bge-small"):
        check_embedding_model(info, "sentence-transformers/all-MiniLM-L6-v2")


def test_chunks_embedded_with_two_models_are_refused_before_the_load():
    table = join_chunks_and_embeddings(chunks(2), embeddings(2)).assign(model=["a", "b"])
    with pytest.raises(LoadError, match="exactly one model"):
        load_rag(None, table, SNAPSHOT)  # no connection needed: checked first


@pytest.mark.integration
def test_load_info_describes_the_last_load(test_db, tmp_path):
    load_staging(test_db, tmp_path)
    table = join_chunks_and_embeddings(chunks(2), embeddings(2))
    with psycopg.connect(test_db) as connection:
        load_rag(connection, table, date(2026, 11, 8))
        load_rag(connection, table.assign(model="newer"), SNAPSHOT)
        assert read_load_info(connection) == LoadInfo(SNAPSHOT, "newer")
        bad = table.assign(ebook_id=999)
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            load_rag(connection, bad, date(2026, 12, 20))
        assert read_load_info(connection) == LoadInfo(SNAPSHOT, "newer")  # rolled back too


@pytest.mark.integration
def test_a_database_without_load_info_asks_for_the_load(test_db):
    with psycopg.connect(test_db) as connection:
        with pytest.raises(LoadError, match="make rag-load"):
            read_load_info(connection)  # no rag schema at all
        connection.execute("CREATE SCHEMA rag")
        with pytest.raises(LoadError, match="make rag-load"):
            read_load_info(connection)  # loaded before D34: the table is missing
