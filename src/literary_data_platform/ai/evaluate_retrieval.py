"""Evaluate the retrieval on the hand-written questions (step 1.8.5, D30).

Each question in ``retrieval_questions.csv`` names the book and chapter that answer
it, with an evidence sentence from that chapter (checked by the tests). For every
configuration (chunking strategy, query prefix on or off, filter on the right book or
none) the evaluation retrieves the 10 closest chunks and finds the rank of the first
chunk from the right chapter.

Metrics, averaged over the questions:

- hit@k: share of questions with a chunk of the right chapter among the first k;
- MRR@10 (mean reciprocal rank): mean of 1 / rank of the first right chunk, 0 if none
  in the first 10. It rewards putting the right chunk first rather than fifth.

With about 30 questions one question is about 3 percentage points: small differences
are noise. Results per question go to ``retrieval_eval.csv`` in the RAG folder of the
snapshot loaded in the database (``rag.load_info``, D34), because those are the chunks
evaluated, whatever newer snapshot is on disk. The summary goes to the log.
Run it with ``make rag-eval`` (after ``make rag-load``).
"""

from __future__ import annotations

import argparse
import csv
import io
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib import resources

import pandas as pd
import psycopg

from literary_data_platform.ai.build_chunks import rag_dir
from literary_data_platform.ai.chunking import STRATEGIES
from literary_data_platform.ai.load_rag import check_embedding_model, read_load_info
from literary_data_platform.ai.retrieval import Filters, Hit, encode_questions, retrieve
from literary_data_platform.config import (
    SettingError,
    load_env_file,
    postgres_conninfo,
    require_env,
    require_path,
)
from literary_data_platform.transform.load_gutenberg import LoadError

logger = logging.getLogger(__name__)

QUESTIONS_FILE = "retrieval_questions.csv"
K = 10  # part of the metrics (hit@10, MRR@10), not a setting


@dataclass(frozen=True)
class Question:
    question_id: str
    ebook_id: int
    chapter_number: int
    question: str
    evidence: str


def parse_questions(text: str) -> list[Question]:
    """Questions from the CSV text.

    Raises:
        ValueError: a question ID appears twice.
    """
    questions = [
        Question(
            question_id=row["question_id"],
            ebook_id=int(row["ebook_id"]),
            chapter_number=int(row["chapter_number"]),
            question=row["question"].strip(),
            evidence=row["evidence"],
        )
        for row in csv.DictReader(io.StringIO(text))
    ]
    ids = [q.question_id for q in questions]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate question IDs in the evaluation set")
    return questions


def read_questions() -> list[Question]:
    """The evaluation questions shipped with the package."""
    text = resources.files(__package__).joinpath(QUESTIONS_FILE).read_text(encoding="utf-8")
    return parse_questions(text)


def first_right_rank(hits: Sequence[Hit], question: Question) -> int | None:
    """Rank of the first hit from the question's chapter, or None."""
    for hit in hits:
        if (hit.ebook_id, hit.chapter_number) == (question.ebook_id, question.chapter_number):
            return hit.rank
    return None


def summarize(results: pd.DataFrame) -> pd.DataFrame:
    """hit@1, hit@5, hit@10 and MRR@10 per configuration, from one row per question.

    ``results`` has the configuration columns and ``rank`` (missing when not found).
    A missing rank counts as a miss: with nullable types ``NA <= 5`` is NA, and
    ``mean`` would skip it, dropping the misses from the denominator.
    """
    ranks = results["rank"].astype("float64")  # NA becomes NaN, and NaN <= k is False
    scored = results.assign(
        hit_1=ranks.le(1),
        hit_5=ranks.le(5),
        hit_10=ranks.le(10),
        rr=(1 / ranks).fillna(0.0),
    )
    configuration = ["strategy", "prefix", "filter"]
    return (
        scored.groupby(configuration)[["hit_1", "hit_5", "hit_10", "rr"]]
        .mean()
        .rename(columns={"rr": "mrr_10"})
        .reset_index()
    )


def evaluate(
    connection: psycopg.Connection, model, questions: Sequence[Question], ef_search: int
) -> pd.DataFrame:
    """One row per question and configuration, with the rank of the first right chunk."""
    rows = []
    for use_prefix in (True, False):
        vectors = encode_questions(model, [q.question for q in questions], use_prefix)
        for strategy in STRATEGIES:
            for filter_name in ("none", "book"):
                for question, vector in zip(questions, vectors, strict=True):
                    book_only = Filters(ebook_ids=[question.ebook_id])
                    filters = book_only if filter_name == "book" else None
                    hits = retrieve(connection, vector, strategy, K, ef_search, filters)
                    rows.append(
                        {
                            "strategy": strategy,
                            "prefix": use_prefix,
                            "filter": filter_name,
                            "question_id": question.question_id,
                            "rank": first_right_rank(hits, question),
                            "right_book_at_1": bool(hits) and hits[0].ebook_id == question.ebook_id,
                            "top_chapter": hits[0].chapter_label if hits else None,
                        }
                    )
    return pd.DataFrame(rows).astype({"rank": "Float64"})


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns 0 on success, 1 on error."""
    parser = argparse.ArgumentParser(description="Evaluate the RAG retrieval.")
    parser.parse_args(argv)
    try:
        data_dir = require_path("DATA_DIR", environ)
        conninfo = postgres_conninfo(environ)
        model_name = require_env("EMBEDDING_MODEL", environ)
        ef_search = int(require_env("HNSW_EF_SEARCH", environ))
    except (SettingError, ValueError) as exc:
        logger.error("%s", exc)
        return 1

    questions = read_questions()
    try:
        with psycopg.connect(conninfo) as connection:
            info = read_load_info(connection)
            check_embedding_model(info, model_name)

            import torch  # slow imports: after the check
            from sentence_transformers import SentenceTransformer

            device = "cuda" if torch.cuda.is_available() else "cpu"
            model = SentenceTransformer(model_name, device=device)
            results = evaluate(connection, model, questions, ef_search)
    except (LoadError, psycopg.Error) as exc:
        logger.error("Evaluation failed: %s", exc)
        return 1

    path = rag_dir(data_dir, info.snapshot) / "retrieval_eval.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    results.to_csv(path, index=False)
    summary = summarize(results).to_string(index=False)
    logger.info("%d questions, k = %d, ef_search = %d\n%s", len(questions), K, ef_search, summary)
    logger.info("Results per question in %s", path)
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
