import gzip
import re
from datetime import date

import numpy as np
import pandas as pd
import psycopg
import pytest

from literary_data_platform.ai import evaluate_retrieval
from literary_data_platform.ai.build_chunks import rag_dir
from literary_data_platform.ai.chapters import find_chapters, read_chapter_rules
from literary_data_platform.ai.evaluate_retrieval import (
    Question,
    first_right_rank,
    parse_questions,
    read_questions,
    summarize,
)
from literary_data_platform.ai.load_rag import join_chunks_and_embeddings, load_rag
from literary_data_platform.ai.retrieval import (
    QUERY_PREFIX,
    Filters,
    Hit,
    encode_questions,
    retrieve,
)
from literary_data_platform.config import load_env_file, require_path
from literary_data_platform.ingestion.gutenberg import catalog_path
from literary_data_platform.transform.gutenberg_catalog import build_tables, read_catalog
from literary_data_platform.transform.gutenberg_texts import latest_texts_snapshot
from literary_data_platform.transform.load_gutenberg import load_tables

DIMENSION = 384


def hit(rank: int, ebook_id: int, chapter_number: int) -> Hit:
    return Hit(rank, ebook_id, "Title", "Author", chapter_number, "CHAPTER I.", 0, 0.1, "text")


QUESTION = Question("q1", 1342, 3, "Who?", "evidence")

# --- the evaluation: unit tests ---------------------------------------------------------


def test_first_right_rank_needs_book_and_chapter():
    hits = [hit(1, 1342, 4), hit(2, 98, 3), hit(3, 1342, 3), hit(4, 1342, 3)]
    assert first_right_rank(hits, QUESTION) == 3
    assert first_right_rank(hits[:2], QUESTION) is None


def test_summarize_counts_a_question_not_found_as_a_miss():
    results = pd.DataFrame(
        {
            "strategy": ["fixed"] * 4,
            "prefix": [True] * 4,
            "filter": ["none"] * 4,
            "rank": pd.array([1, 4, None, None], dtype="Float64"),
        }
    )
    row = summarize(results).iloc[0]
    assert row["hit_1"] == 0.25  # 1 of 4, not 1 of the 2 found
    assert row["hit_5"] == 0.5
    assert row["hit_10"] == 0.5
    assert row["mrr_10"] == pytest.approx((1 + 1 / 4) / 4)


def test_duplicate_question_ids_are_rejected():
    text = "question_id,ebook_id,chapter_number,question,evidence\nq1,1,1,A?,a\nq1,1,2,B?,b\n"
    with pytest.raises(ValueError, match="duplicate"):
        parse_questions(text)


def test_the_questions_point_to_chapters_of_the_rag_books():
    questions = read_questions()
    rules = read_chapter_rules()
    assert len(questions) >= 30
    for q in questions:
        assert q.ebook_id in rules, q.question_id
        assert 1 <= q.chapter_number <= rules[q.ebook_id].expected_chapters, q.question_id
        assert q.question.endswith("?") and q.evidence, q.question_id


def test_encode_questions_adds_the_prefix_only_when_asked():
    class Recorder:
        def encode(self, texts, **kwargs):
            self.texts = texts
            return np.zeros((len(texts), 2))

    model = Recorder()
    encode_questions(model, ["Who?"])
    assert model.texts == [QUERY_PREFIX + "Who?"]
    encode_questions(model, ["Who?"], use_prefix=False)
    assert model.texts == ["Who?"]


# --- the evidence is really in the stated chapter: real texts ------------------------------


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text)


@pytest.mark.data
def test_every_evidence_is_in_exactly_its_chapter():
    load_env_file()
    try:
        data_dir = require_path("DATA_DIR")
        snapshot = latest_texts_snapshot(data_dir)
    except Exception as exc:  # no data on this machine (CI): skip
        pytest.skip(f"no staged texts: {exc}")
    path = data_dir / "staging" / "gutenberg" / snapshot.isoformat() / "texts.parquet"
    if not path.is_file():
        pytest.skip(f"no staged texts at {path}")
    texts = pd.read_parquet(path).set_index("ebook_id")["text"]
    rules = read_chapter_rules()
    for q in read_questions():
        chapters = find_chapters(texts[q.ebook_id], rules[q.ebook_id])
        found = [c.number for c in chapters if normalize(q.evidence) in normalize(c.text)]
        assert found == [q.chapter_number], q.question_id


# --- retrieve: integration tests --------------------------------------------------------

CATALOG_CSV = (
    "Text#,Type,Issued,Title,Language,Authors,Subjects,LoCC,Bookshelves\n"
    '1,Text,1813-01-28,Pride and Prejudice,en,"Austen, Jane, 1775-1817",Fiction,PR,\n'
    '2,Text,1898-01-01,The War of the Worlds,en,"Wells, H. G., 1866-1946",Fiction,PR,\n'
    "3,Text,1862-01-01,Les Misérables,fr,"
    '"Bayard, Émile, 1837-1891 [Illustrator]; Hugo, Victor, 1802-1885",Fiction,PQ,\n'
)
N_PER_BOOK = 20


def load_three_books(conninfo: str, tmp_path) -> np.ndarray:
    """Staging for three books and N_PER_BOOK random chunks each; returns the vectors."""
    path = catalog_path(tmp_path, date(2026, 12, 8))
    path.parent.mkdir(parents=True)
    with gzip.open(path, "wt", encoding="utf-8") as file:
        file.write(CATALOG_CSV)
    tables = build_tables(read_catalog(path))
    tables["texts"] = pd.DataFrame(
        {
            "ebook_id": [1, 2, 3],
            "source_file": ["1.txt", "2.txt", "3.txt"],
            "encoding": ["utf-8"] * 3,
            "had_bom": [False] * 3,
            "had_crlf": [False] * 3,
            "header_chars_removed": [0] * 3,
            "footer_chars_removed": [0] * 3,
            "chars": [5] * 3,
            "text": ["Text."] * 3,
        }
    )
    n = 3 * N_PER_BOOK
    vectors = np.random.default_rng(0).normal(size=(n, DIMENSION)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    key = pd.DataFrame(
        {
            "strategy": ["paragraph"] * n,
            "ebook_id": np.repeat([1, 2, 3], N_PER_BOOK),
            "chapter_number": [1] * n,
            "chunk_index": list(range(N_PER_BOOK)) * 3,
        }
    )
    chunks = key.assign(
        chapter_label="CHAPTER I.",
        start_char=0,
        end_char=1,
        n_tokens=1,
        text=[f"chunk {i}" for i in range(n)],
    )
    embeddings = key.assign(model="fake", embedding=list(vectors))
    with psycopg.connect(conninfo) as connection:
        load_tables(connection, tables)
        load_rag(connection, join_chunks_and_embeddings(chunks, embeddings), date(2026, 12, 8))
    return vectors


@pytest.mark.integration
def test_retrieve_finds_the_chunk_itself_first_with_title_and_author(test_db, tmp_path):
    vectors = load_three_books(test_db, tmp_path)
    with psycopg.connect(test_db) as connection:
        hits = retrieve(connection, vectors[N_PER_BOOK + 5], "paragraph", k=5, ef_search=40)
    assert len(hits) == 5
    assert [h.rank for h in hits] == [1, 2, 3, 4, 5]
    assert (hits[0].ebook_id, hits[0].chunk_index) == (2, 5)
    assert hits[0].distance == pytest.approx(0.0, abs=1e-5)
    assert (hits[0].title, hits[0].author) == ("The War of the Worlds", "Wells, H. G.")
    assert [h.distance for h in hits] == sorted(h.distance for h in hits)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("filters", "books"),
    [
        (Filters(ebook_ids=[3]), {3}),
        (Filters(author="AUSTEN"), {1}),
        (Filters(language="fr"), {3}),
        (Filters(language="en", ebook_ids=[1, 3]), {1}),
    ],
)
def test_filters_keep_k_rows_from_the_matching_books_only(test_db, tmp_path, filters, books):
    vectors = load_three_books(test_db, tmp_path)
    with psycopg.connect(test_db) as connection:
        # A query close to book 2: without iterative scan the filter could leave 0 rows.
        query = vectors[N_PER_BOOK]
        hits = retrieve(connection, query, "paragraph", k=10, ef_search=40, filters=filters)
    assert len(hits) == 10
    assert {h.ebook_id for h in hits} == books


@pytest.mark.integration
@pytest.mark.parametrize("author", ["%", "_", "aus%en", "\\"])
def test_wildcards_in_the_author_filter_match_only_themselves(test_db, tmp_path, author):
    vectors = load_three_books(test_db, tmp_path)
    with psycopg.connect(test_db) as connection:
        filters = Filters(author=author)
        hits = retrieve(connection, vectors[0], "paragraph", k=5, ef_search=40, filters=filters)
    assert hits == []


@pytest.mark.integration
def test_the_author_cited_is_the_first_with_role_author(test_db, tmp_path):
    # Book 3 lists its illustrator first: the citation names the author, as the author
    # filter does, not the first contributor.
    vectors = load_three_books(test_db, tmp_path)
    with psycopg.connect(test_db) as connection:
        hits = retrieve(connection, vectors[2 * N_PER_BOOK], "paragraph", k=1, ef_search=40)
    assert (hits[0].ebook_id, hits[0].author) == (3, "Hugo, Victor")


@pytest.mark.integration
def test_a_strategy_without_chunks_returns_nothing(test_db, tmp_path):
    vectors = load_three_books(test_db, tmp_path)
    with psycopg.connect(test_db) as connection:
        assert retrieve(connection, vectors[0], "fixed", k=5, ef_search=40) == []


def test_retrieve_rejects_an_unknown_strategy_or_k_below_one():
    with pytest.raises(ValueError, match="unknown strategy"):
        retrieve(None, [0.0], "sentence", k=5, ef_search=40)
    with pytest.raises(ValueError, match="k must be"):
        retrieve(None, [0.0], "fixed", k=0, ef_search=40)


@pytest.mark.integration
def test_the_evaluation_is_filed_under_the_loaded_snapshot(test_db, tmp_path, monkeypatch):
    # The database holds 2026-12-08; a newer snapshot was chunked but never loaded.
    load_three_books(test_db, tmp_path)
    newer = rag_dir(tmp_path, date(2026, 12, 20))
    newer.mkdir(parents=True)
    (newer / "chunks.parquet").write_bytes(b"not loaded")
    results = pd.DataFrame(
        {"strategy": ["fixed"], "prefix": [True], "filter": ["none"], "rank": [1.0]}
    )
    monkeypatch.setattr(evaluate_retrieval, "evaluate", lambda *args: results)
    monkeypatch.setattr("sentence_transformers.SentenceTransformer", lambda *a, **k: None)
    monkeypatch.setattr(evaluate_retrieval, "postgres_conninfo", lambda environ: test_db)
    environ = {"DATA_DIR": str(tmp_path), "EMBEDDING_MODEL": "fake", "HNSW_EF_SEARCH": "40"}
    assert evaluate_retrieval.main([], environ=environ) == 0
    assert (rag_dir(tmp_path, date(2026, 12, 8)) / "retrieval_eval.csv").is_file()
    assert not (newer / "retrieval_eval.csv").exists()
