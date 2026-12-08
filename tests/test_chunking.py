import re

import pytest

from literary_data_platform.ai.chunking import (
    chunk_fixed,
    chunk_paragraphs,
    chunk_text,
    paragraph_spans,
    sentence_spans,
)


def words(text: str) -> list[tuple[int, int]]:
    """A fake tokenizer: one token per word. The real one is bge's (tested apart)."""
    return [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]


def numbered(n: int, start: int = 0) -> str:
    return " ".join(f"w{i}" for i in range(start, start + n))


# --- fixed windows --------------------------------------------------------------------


def test_fixed_chunks_of_a_short_text_are_one_chunk():
    chunks = chunk_fixed(numbered(3), words, max_tokens=4, overlap=1)
    assert [c.text for c in chunks] == ["w0 w1 w2"]


def test_fixed_chunks_of_an_empty_text_are_none():
    assert chunk_fixed("", words, max_tokens=4, overlap=1) == []


@pytest.mark.parametrize("overlap", [4, 5, -1])
def test_fixed_chunks_reject_an_overlap_that_never_moves_forward(overlap):
    with pytest.raises(ValueError, match="overlap"):
        chunk_fixed(numbered(10), words, max_tokens=4, overlap=overlap)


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


def covers_every_character(text: str, chunks) -> bool:
    """Every non-space character of ``text`` is inside some chunk."""
    covered = {i for c in chunks for i in range(c.start, c.end)}
    return all(i in covered for i, char in enumerate(text) if not char.isspace())


def wordpiece_like(text: str) -> list[tuple[int, int]]:
    """A fake tokenizer like WordPiece: a word re-reads differently when cut.

    Words of up to 3 characters are one token, longer ones pieces of 3 characters:
    "abcdef" is "abc", "def". But a text ending in "abc" (a word cut after its first
    piece) reads that ending as "ab", "c": the slice has one token more.
    """
    spans = []
    for m in re.finditer(r"\S+", text):
        for i in range(m.start(), m.end(), 3 if len(m.group()) > 3 else len(m.group())):
            spans.append((i, min(i + 3, m.end())))
    if text.endswith("abc"):
        spans[-1:] = [(len(text) - 3, len(text) - 1), (len(text) - 1, len(text))]
    return spans


def test_a_window_whose_slice_retokenizes_longer_is_shortened():
    # "x abcdef" is "x", "abc", "def". The first window "x abc" re-reads as 3 tokens,
    # over the limit of 2, so it is shortened to "x".
    chunks = chunk_fixed("x abcdef", wordpiece_like, max_tokens=2, overlap=0)
    assert all(c.n_tokens <= 2 for c in chunks)
    assert all(len(wordpiece_like(c.text)) == c.n_tokens for c in chunks)


def test_the_window_after_a_shortened_one_starts_where_it_really_ended():
    # The tokens cut from a shortened window must start the next one: planned in
    # advance, the next window would start at "def" and "abc" would be in no chunk.
    text = "x abcdef"
    chunks = chunk_fixed(text, wordpiece_like, max_tokens=2, overlap=0)
    assert [c.text for c in chunks] == ["x", "abcdef"]
    assert covers_every_character(text, chunks)


def test_a_window_shortened_down_to_the_overlap_still_moves_forward():
    # "x abc" is shortened to "x", one token. With overlap 1 the next window would
    # start one token before its end, at "x" again, and be shortened again, forever.
    # It starts one token further instead, at "abc".
    text = "x abcdef gh"
    chunks = chunk_fixed(text, wordpiece_like, max_tokens=2, overlap=1)
    assert [c.text for c in chunks] == ["x", "abcdef", "def gh"]
    assert covers_every_character(text, chunks)
