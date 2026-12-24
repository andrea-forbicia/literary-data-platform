"""Build the RAG chunks of the Gutenberg books with both strategies (step 1.8.2).

Input: ``texts.parquet`` of the latest staging snapshot (D21) and the chapter rules of
``rag_books.csv`` (D26). Output, one row per chunk and strategy::

    $DATA_DIR/rag/gutenberg/<YYYY-MM-DD>/chunks.parquet

Columns: ``strategy``, ``ebook_id``, ``chapter_number``, ``chapter_label``,
``chunk_index``, ``start_char`` and ``end_char`` (in the chapter text), ``n_tokens``
and ``text``. Sizes are tokens of the embedding model's tokenizer (D3, D27), named by
``EMBEDDING_MODEL``; ``CHUNK_MAX_TOKENS`` and ``CHUNK_OVERLAP`` set the limits.

A book whose chapters do not match the expected count stops the run. Every run
rewrites the file. Run it with ``make rag-chunks`` or::

    python -m literary_data_platform.ai.build_chunks [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import logging
import time
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path

import pandas as pd

from literary_data_platform.ai.chapters import (
    ChapterError,
    check_chapters,
    find_chapters,
    read_chapter_rules,
)
from literary_data_platform.ai.chunking import STRATEGIES, TokenSpans, chunk_text
from literary_data_platform.config import SettingError, load_env_file, require_env, require_path
from literary_data_platform.transform.gutenberg_catalog import (
    StagingError,
    staging_dir,
    write_tables,
)
from literary_data_platform.transform.gutenberg_texts import latest_texts_snapshot

logger = logging.getLogger(__name__)

COLUMNS = [
    "strategy",
    "ebook_id",
    "chapter_number",
    "chapter_label",
    "chunk_index",
    "start_char",
    "end_char",
    "n_tokens",
    "text",
]


def hf_token_spans(model_name: str) -> TokenSpans:
    """Token spans from the tokenizer of a Hugging Face model, special tokens excluded.

    The tokenizer is downloaded once into the Hugging Face cache. Offsets map every
    token back to its characters in the original text.
    """
    from transformers import AutoTokenizer
    from transformers.utils import logging as hf_logging

    # Chapters are longer than the model limit on purpose: we only count tokens here,
    # so the "sequence too long" warning does not apply.
    hf_logging.set_verbosity_error()
    tokenizer = AutoTokenizer.from_pretrained(model_name)

    def token_spans(text: str) -> list[tuple[int, int]]:
        encoded = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)
        return [tuple(span) for span in encoded["offset_mapping"]]

    return token_spans


def rag_dir(data_dir: Path, snapshot: date) -> Path:
    """Folder of the RAG files of a snapshot."""
    return data_dir / "rag" / "gutenberg" / snapshot.isoformat()


def build_chunks(
    texts: pd.Series,
    token_spans: TokenSpans,
    max_tokens: int,
    overlap: int,
    strategies: Sequence[str] = STRATEGIES,
) -> pd.DataFrame:
    """Chunks of every RAG book, chapter by chapter, for each strategy.

    Args:
        texts: staged texts indexed by ebook ID.

    Raises:
        ChapterError: a book has no rule, or not the expected number of chapters.
    """
    rules = read_chapter_rules()
    rows = []
    for ebook_id, text in texts.items():
        if ebook_id not in rules:
            raise ChapterError(f"book {ebook_id} has no chapter rule in rag_books.csv")
        rule = rules[ebook_id]
        chapters = find_chapters(text, rule)
        check_chapters(chapters, rule)
        for chapter in chapters:
            for strategy in strategies:
                for chunk in chunk_text(chapter.text, strategy, token_spans, max_tokens, overlap):
                    rows.append(
                        (
                            strategy,
                            ebook_id,
                            chapter.number,
                            chapter.label,
                            chunk.index,
                            chunk.start,
                            chunk.end,
                            chunk.n_tokens,
                            chunk.text,
                        )
                    )
    return pd.DataFrame(rows, columns=COLUMNS).astype(
        {
            "ebook_id": "int64",
            "chapter_number": "int64",
            "chunk_index": "int64",
            "start_char": "int64",
            "end_char": "int64",
            "n_tokens": "int64",
        }
    )


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns 0 on success, 1 on error."""
    parser = argparse.ArgumentParser(description="Build the RAG chunks of the Gutenberg books.")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        help="snapshot date, YYYY-MM-DD (default: the latest snapshot with staged texts)",
    )
    args = parser.parse_args(argv)

    try:
        data_dir = require_path("DATA_DIR", environ)
        model_name = require_env("EMBEDDING_MODEL", environ)
        max_tokens = int(require_env("CHUNK_MAX_TOKENS", environ))
        overlap = int(require_env("CHUNK_OVERLAP", environ))
        snapshot = args.date or latest_texts_snapshot(data_dir)
        source = staging_dir(data_dir, snapshot) / "texts.parquet"
        if not source.is_file():
            raise StagingError(f"{source} is missing: run make gutenberg-staging")
        texts = pd.read_parquet(source).set_index("ebook_id")["text"]
        started = time.perf_counter()
        chunks = build_chunks(texts, hf_token_spans(model_name), max_tokens, overlap)
    except (SettingError, StagingError, ChapterError, ValueError) as exc:
        logger.error("%s", exc)
        return 1

    (path,) = write_tables({"chunks": chunks}, rag_dir(data_dir, snapshot))
    for strategy, group in chunks.groupby("strategy"):
        logger.info(
            "%s: %d chunks, tokens min %d / median %d / max %d",
            strategy,
            len(group),
            group["n_tokens"].min(),
            group["n_tokens"].median(),
            group["n_tokens"].max(),
        )
    logger.info("Chunks written to %s in %.1f s", path, time.perf_counter() - started)
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
