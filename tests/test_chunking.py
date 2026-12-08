import re

import pytest

from literary_data_platform.ai.chunking import (
    chunk_fixed,
    chunk_paragraphs,
    chunk_text,
    fixed_windows,
    paragraph_spans,
    sentence_spans,
)


def words(text: str) -> list[tuple[int, int]]:
    """A fake tokenizer: one token per word. The real one is bge's (tested apart)."""
    return [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]


def numbered(n: int, start: int = 0) -> str:
    return " ".join(f"w{i}" for i in range(start, start + n))


# --- fixed windows --------------------------------------------------------------------


def test_fixed_windows_overlap_and_cover_every_token():
    assert fixed_windows(range(10), max_tokens=4, overlap=1) == [(0, 4), (3, 7), (6, 10)]


def test_fixed_windows_of_a_short_text_is_one_window():
    assert fixed_windows(range(3), max_tokens=4, overlap=1) == [(0, 3)]


def test_fixed_windows_of_nothing_is_nothing():
    assert fixed_windows([], max_tokens=4, overlap=1) == []


@pytest.mark.parametrize("overlap", [4, 5, -1])
def test_fixed_windows_reject_an_overlap_that_never_moves_forward(overlap):
    with pytest.raises(ValueError, match="overlap"):
        fixed_windows(range(10), max_tokens=4, overlap=overlap)


def test_chunk_fixed_keeps_the_original_text_and_the_overlap():
    text = numbered(10)
    chunks = chunk_fixed(text, words, max_tokens=4, overlap=1)
    assert [c.text for c in chunks] == ["w0 w1 w2 w3", "w3 w4 w5 w6", "w6 w7 w8 w9"]
    assert all(text[c.start : c.end] == c.text for c in chunks)
    assert [c.n_tokens for c in chunks] == [4, 4, 4]


# --- paragraphs and sentences ---------------------------------------------------------


def test_paragraph_spans_split_on_blank_lines_and_strip():
    text = "  First para\nsame para.\n\n\n  Second.  \n \nThird."
    assert [text[s:e] for s, e in paragraph_spans(text)] == [
        "First para\nsame para.",
        "Second.",
        "Third.",
    ]


def test_sentence_spans_do_not_split_after_mr_and_mrs():
    text = "“My dear Mr. Bennet,” said his lady. Mrs. Long told me. Is it true?  Yes!"
    assert [text[s:e] for s, e in sentence_spans(text, 0, len(text))] == [
        "“My dear Mr. Bennet,” said his lady.",
        "Mrs. Long told me.",
        "Is it true?",
        "Yes!",
    ]


def test_sentence_spans_split_after_a_closing_quote():
    text = "He said, “Go away.” She left."
    assert [text[s:e] for s, e in sentence_spans(text, 0, len(text))] == [
        "He said, “Go away.”",
        "She left.",
    ]


def test_paragraphs_are_merged_while_they_fit():
    text = "\n\n".join([numbered(2), numbered(2, 2), numbered(2, 4)])
    chunks = chunk_paragraphs(text, words, max_tokens=4, overlap=1)
    assert [c.text for c in chunks] == ["w0 w1\n\nw2 w3", "w4 w5"]


def test_a_long_paragraph_is_split_into_sentences():
    text = "One two three. Four five six. Seven."
    chunks = chunk_paragraphs(text, words, max_tokens=4, overlap=1)
    assert [c.text for c in chunks] == ["One two three.", "Four five six. Seven."]


def test_a_sentence_longer_than_the_limit_is_cut_with_the_window():
    text = numbered(6) + "."
    chunks = chunk_paragraphs(text, words, max_tokens=4, overlap=1)
    assert [c.text for c in chunks] == ["w0 w1 w2 w3", "w3 w4 w5."]


def test_paragraph_chunks_never_exceed_the_limit_and_keep_the_order():
    text = "\n\n".join(["Short one.", numbered(9) + ". Tail here.", "A. B. C. D. E.", numbered(3)])
    chunks = chunk_paragraphs(text, words, max_tokens=4, overlap=1)
    assert all(c.n_tokens <= 4 for c in chunks)
    assert [c.start for c in chunks] == sorted(c.start for c in chunks)
    assert all(text[c.start : c.end] == c.text for c in chunks)


def test_every_word_is_in_some_chunk_with_both_strategies():
    text = "\n\n".join(["Mr. Darcy came. He left!", numbered(11) + ".", "End."])
    for strategy in ("fixed", "paragraph"):
        chunks = chunk_text(text, strategy, words, max_tokens=4, overlap=1)
        covered = {i for c in chunks for i in range(c.start, c.end)}
        assert all(s in covered for s, _ in words(text)), strategy


def test_chunk_text_rejects_an_unknown_strategy():
    with pytest.raises(ValueError, match="unknown chunking strategy"):
        chunk_text("text", "semantic", words, max_tokens=4, overlap=1)


def test_a_window_whose_slice_retokenizes_longer_is_shortened():
    # A tokenizer like WordPiece: "abcdef" alone is 2 pieces, but as the end of a
    # window cut after its first piece the slice "x abc" is re-read as "x", "ab", "c".
    def pieces(text: str) -> list[tuple[int, int]]:
        spans = []
        for m in re.finditer(r"\S+", text):
            for i in range(m.start(), m.end(), 3 if len(m.group()) > 3 else len(m.group())):
                spans.append((i, min(i + 3, m.end())))
        if text.endswith("abc"):  # the slice alone splits differently
            spans[-1:] = [(len(text) - 3, len(text) - 1), (len(text) - 1, len(text))]
        return spans

    chunks = chunk_fixed("x abcdef", pieces, max_tokens=2, overlap=0)
    assert all(c.n_tokens <= 2 for c in chunks)
    assert all(len(pieces(c.text)) == c.n_tokens for c in chunks)
