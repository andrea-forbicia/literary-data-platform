import numpy as np
import pandas as pd
import pytest

from literary_data_platform.ai.build_chunks import rag_dir
from literary_data_platform.ai.embed_chunks import (
    KEY,
    EmbeddingError,
    embed_chunks,
    latest_chunks_snapshot,
    main,
)
from literary_data_platform.config import load_env_file, require_env

MODEL = "fake-model"


def chunks(n: int = 3) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "strategy": ["fixed"] * n,
            "ebook_id": [1342] * n,
            "chapter_number": [1] * n,
            "chunk_index": list(range(n)),
            "text": [f"text {i}" for i in range(n)],
        }
    )


def unit_vectors(texts):
    """A fake encoder: one normalised 4-dimensional vector per text."""
    vectors = np.array([[len(t), 1.0, 0.0, i] for i, t in enumerate(texts)], dtype=np.float32)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def test_embeddings_are_keyed_like_the_chunks():
    result = embed_chunks(chunks(), unit_vectors, MODEL)
    assert result[KEY].equals(chunks()[KEY])
    assert (result["model"] == MODEL).all()
    assert all(len(v) == 4 and v.dtype == np.float32 for v in result["embedding"])


def test_vectors_that_are_not_normalised_are_rejected():
    with pytest.raises(EmbeddingError, match="not normalised"):
        embed_chunks(chunks(), lambda texts: np.ones((len(texts), 4)), MODEL)


def test_a_missing_vector_is_rejected():
    with pytest.raises(EmbeddingError, match="expected 3 vectors"):
        embed_chunks(chunks(), lambda texts: unit_vectors(texts)[:-1], MODEL)


def test_nan_values_are_rejected():
    def with_nan(texts):
        vectors = unit_vectors(texts)
        vectors[0, 0] = np.nan
        return vectors

    with pytest.raises(EmbeddingError, match="NaN"):
        embed_chunks(chunks(), with_nan, MODEL)


def test_duplicate_chunk_keys_are_rejected():
    with pytest.raises(EmbeddingError, match="duplicate"):
        embed_chunks(pd.concat([chunks(), chunks()]), unit_vectors, MODEL)


def test_embeddings_survive_a_parquet_round_trip(tmp_path):
    result = embed_chunks(chunks(), unit_vectors, MODEL)
    result.to_parquet(tmp_path / "e.parquet", index=False)
    back = pd.read_parquet(tmp_path / "e.parquet")
    np.testing.assert_array_equal(np.stack(back["embedding"]), np.stack(result["embedding"]))


def test_latest_chunks_snapshot_needs_a_chunks_file(tmp_path):
    from datetime import date

    rag_dir(tmp_path, date(2026, 12, 1)).mkdir(parents=True)  # empty
    folder = rag_dir(tmp_path, date(2026, 11, 1))
    folder.mkdir(parents=True)
    chunks().to_parquet(folder / "chunks.parquet")
    assert latest_chunks_snapshot(tmp_path) == date(2026, 11, 1)


def test_main_reports_missing_settings(tmp_path, caplog):
    assert main([], environ={"DATA_DIR": str(tmp_path), "EMBEDDING_MODEL": MODEL}) == 1
    assert "EMBEDDING_BATCH_SIZE is not set" in caplog.text


def test_main_reports_a_date_without_chunks(tmp_path, caplog):
    environ = {"DATA_DIR": str(tmp_path), "EMBEDDING_MODEL": MODEL, "EMBEDDING_BATCH_SIZE": "8"}
    assert main(["--date", "2026-12-15"], environ=environ) == 1
    assert "chunks.parquet is missing: run make rag-chunks" in caplog.text


@pytest.mark.data
def test_the_real_model_gives_384_normalised_and_meaningful_vectors():
    load_env_file()
    try:
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(require_env("EMBEDDING_MODEL"), local_files_only=True)
    except Exception as exc:  # model not downloaded on this machine (CI): skip
        pytest.skip(f"embedding model not available: {exc}")
    texts = [
        "Mr. Darcy said she was tolerable, but not handsome enough to tempt him.",
        "Darcy found Elizabeth only tolerable and refused to dance with her.",
        "The Martians landed near Woking in a cylinder.",
    ]
    vectors = model.encode(texts, normalize_embeddings=True)
    assert vectors.shape == (3, 384)
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-5)
    # Cosine similarity = dot product of normalised vectors: the paraphrase is closer.
    assert vectors[0] @ vectors[1] > vectors[0] @ vectors[2]
