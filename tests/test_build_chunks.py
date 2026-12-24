import re

import pandas as pd
import pytest

from literary_data_platform.ai.build_chunks import COLUMNS, build_chunks, main
from literary_data_platform.ai.chapters import ChapterError

ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII",
         "XIV", "XV", "XVI"]  # fmt: skip
PARAGRAPH = "The Time Traveller smiled. " * 50


def words(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]


def time_machine() -> str:
    """A text shaped like book 35: contents, then 16 chapters headed "I." to "XVI."."""
    contents = "\n".join(f"{n} Title" for n in ROMAN)
    chapters = "\n\n".join(f"{n}.\n\n{PARAGRAPH}\n\n{PARAGRAPH}" for n in ROMAN)
    return f"{contents}\n\n{chapters}"


def test_build_chunks_has_every_chapter_for_both_strategies():
    chunks = build_chunks(pd.Series({35: time_machine()}), words, max_tokens=64, overlap=8)
    assert list(chunks.columns) == COLUMNS
    for _strategy, group in chunks.groupby("strategy"):
        assert sorted(group["chapter_number"].unique()) == list(range(1, 17))
    assert set(chunks["chapter_label"]) == {f"{n}." for n in ROMAN}
    assert chunks["n_tokens"].max() <= 64


def test_paragraph_chunks_do_not_cross_paragraphs_that_do_not_fit_together():
    chunks = build_chunks(
        pd.Series({35: time_machine()}), words, max_tokens=200, overlap=8, strategies=["paragraph"]
    )
    # Each paragraph has 200 words: alone it fits, two together do not.
    assert (chunks["n_tokens"] == 200).all()
    assert len(chunks) == 16 * 2


def test_a_book_without_rule_stops_the_build():
    with pytest.raises(ChapterError, match="no chapter rule"):
        build_chunks(pd.Series({999999: "text"}), words, max_tokens=64, overlap=8)


def test_a_book_with_the_wrong_number_of_chapters_stops_the_build():
    text = time_machine().replace("XVI.\n", "Sixteen\n")  # lose the last heading
    with pytest.raises(ChapterError, match="expected 16 chapters, found 15"):
        build_chunks(pd.Series({35: text}), words, max_tokens=64, overlap=8)


def test_main_reports_missing_settings(tmp_path, caplog):
    assert main([], environ={"DATA_DIR": str(tmp_path)}) == 1
    assert "EMBEDDING_MODEL is not set" in caplog.text
