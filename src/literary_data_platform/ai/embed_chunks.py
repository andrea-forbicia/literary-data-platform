"""Embed the RAG chunks with the sentence-transformers model (step 1.8.3, D28).

Input: ``chunks.parquet`` of the latest RAG snapshot (step 1.8.2). Output::

    $DATA_DIR/rag/gutenberg/<YYYY-MM-DD>/embeddings.parquet

One row per chunk, with the chunk key (``strategy``, ``ebook_id``, ``chapter_number``,
``chunk_index``), the ``model`` name and the ``embedding``: a list of float32 of the
model dimension (384 for bge-small-en-v1.5).

Vectors are normalised to length 1, so the cosine similarity of two of them is their
dot product. Chunks are embedded as they are; the instruction prefix that bge
suggests is for queries only (step 1.8.5).

The model runs on the GPU when PyTorch sees one, otherwise on the CPU, in batches of
``EMBEDDING_BATCH_SIZE`` texts. Every run rewrites the file. Run it with
``make rag-embeddings`` or::

    python -m literary_data_platform.ai.embed_chunks [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from literary_data_platform.ai.build_chunks import rag_dir
from literary_data_platform.config import SettingError, load_env_file, require_env, require_path
from literary_data_platform.transform.gutenberg_catalog import StagingError, write_tables

logger = logging.getLogger(__name__)

KEY = ["strategy", "ebook_id", "chapter_number", "chunk_index"]

# Turns a list of texts into a (len(texts), dimension) array of normalised vectors.
Encoder = Callable[[Sequence[str]], np.ndarray]


class EmbeddingError(Exception):
    """The embeddings are not what the next steps expect."""


def sentence_transformer_encoder(model_name: str, batch_size: int) -> tuple[Encoder, str]:
    """Encoder of a sentence-transformers model, and the device it runs on."""
    import torch
    from sentence_transformers import SentenceTransformer

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = SentenceTransformer(model_name, device=device)

    def encode(texts: Sequence[str]) -> np.ndarray:
        return model.encode(
            list(texts),
            batch_size=batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )

    return encode, device


def embed_chunks(chunks: pd.DataFrame, encode: Encoder, model_name: str) -> pd.DataFrame:
    """Embeddings of ``chunks``, one row per chunk, keyed like the chunks.

    Raises:
        EmbeddingError: the encoder returned a different number of vectors, vectors
            not of length 1, or values that are not finite.
    """
    if chunks.duplicated(KEY).any():
        raise EmbeddingError("the chunks have duplicate keys")
    vectors = np.asarray(encode(chunks["text"].tolist()), dtype=np.float32)
    if vectors.ndim != 2 or len(vectors) != len(chunks):
        raise EmbeddingError(f"expected {len(chunks)} vectors, got shape {vectors.shape}")
    if not np.isfinite(vectors).all():
        raise EmbeddingError("some embeddings contain NaN or infinite values")
    norms = np.linalg.norm(vectors, axis=1)
    if len(norms) and not np.allclose(norms, 1.0, atol=1e-3):
        raise EmbeddingError(f"embeddings are not normalised: norms {norms.min()}-{norms.max()}")
    embeddings = chunks[KEY].reset_index(drop=True).copy()
    embeddings["model"] = model_name
    embeddings["embedding"] = list(vectors)
    return embeddings


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns 0 on success, 1 on error."""
    parser = argparse.ArgumentParser(description="Embed the RAG chunks.")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        help="snapshot date, YYYY-MM-DD (default: the latest snapshot with chunks)",
    )
    args = parser.parse_args(argv)

    try:
        data_dir = require_path("DATA_DIR", environ)
        model_name = require_env("EMBEDDING_MODEL", environ)
        batch_size = int(require_env("EMBEDDING_BATCH_SIZE", environ))
        snapshot = args.date or latest_chunks_snapshot(data_dir)
        source = rag_dir(data_dir, snapshot) / "chunks.parquet"
        if not source.is_file():  # only possible with --date
            raise StagingError(f"{source} is missing: run make rag-chunks")
        chunks = pd.read_parquet(source)
    except (SettingError, StagingError, ValueError) as exc:
        logger.error("%s", exc)
        return 1

    encode, device = sentence_transformer_encoder(model_name, batch_size)
    started = time.perf_counter()
    try:
        embeddings = embed_chunks(chunks, encode, model_name)
    except EmbeddingError as exc:
        logger.error("%s", exc)
        return 1
    seconds = time.perf_counter() - started

    (path,) = write_tables({"embeddings": embeddings}, rag_dir(data_dir, snapshot))
    logger.info(
        "%d chunks embedded on %s in %.1f s (%.0f chunks/s), dimension %d -> %s",
        len(embeddings),
        device,
        seconds,
        len(embeddings) / seconds if seconds else 0,
        len(embeddings["embedding"].iloc[0]) if len(embeddings) else 0,
        path,
    )
    return 0


def latest_chunks_snapshot(data_dir: Path) -> date:
    """The most recent RAG snapshot date with a ``chunks.parquet``.

    Raises:
        StagingError: no snapshot has chunks.
    """
    root = data_dir / "rag" / "gutenberg"
    snapshots = []
    for folder in root.glob("*/"):
        try:
            snapshot = date.fromisoformat(folder.name)
        except ValueError:
            continue  # not a snapshot folder
        if (folder / "chunks.parquet").is_file():
            snapshots.append(snapshot)
    if not snapshots:
        raise StagingError(f"no chunks under {root}: run make rag-chunks")
    return max(snapshots)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
