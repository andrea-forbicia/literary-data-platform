"""Split chapters into chunks for the RAG, with two strategies (step 1.8.2, D27).

Sizes are counted in tokens of the embedding model's tokenizer, never estimated from
characters: the model reads at most 512 tokens and silently drops the rest, so a
chunk must be measured with the same tokenizer that will embed it. Every chunk is at
most ``max_tokens`` (256) tokens, special tokens excluded, and never crosses the
boundary of a chapter, so its citation is exact.

The chunk text is always a slice of the original chapter text, found through the
character offsets of the tokens. Decoding tokens back to text would not work: the
bge tokenizer lowercases and splits words into pieces.

Strategies:

``fixed``
    Windows of ``max_tokens`` consecutive tokens; each window starts ``overlap``
    tokens before the end of the previous one, so a sentence cut at the end of a
    window appears whole at the start of the next.

``paragraph``
    Whole paragraphs (separated by blank lines) merged in order while they fit. A
    paragraph longer than the limit is split into sentences, merged the same way; a
    single sentence longer than the limit is cut with the fixed window.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

# Character span (start, end) of each token of a text, special tokens excluded.
TokenSpans = Callable[[str], list[tuple[int, int]]]

STRATEGIES = ("fixed", "paragraph")

# A blank line (possibly with spaces) separates two paragraphs.
_PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")
# Possible end of a sentence: . ! or ? with optional closing quotes or brackets, then
# whitespace, then an optional opening quote and a capital letter.
_SENTENCE_END = re.compile(r"[.!?][\"'’”)\]_]*\s+(?=[\"'‘“(\[_]*[A-Z])")
# Words after which a full stop does not end a sentence: "Mr. Darcy".
ABBREVIATIONS = frozenset(
    {
        "Mr", "Mrs", "Messrs", "Dr", "St", "Mme", "Mlle", "Capt", "Col", "Gen", "Lt",
        "Sgt", "Rev", "Hon", "Esq", "Prof", "No", "Mt", "Jr", "Sr", "Co", "Ltd",
    }
)  # fmt: skip


@dataclass(frozen=True)
class Chunk:
    """A piece of one chapter: ``text`` is ``chapter_text[start:end]``."""

    index: int  # position in the chapter, from 0
    start: int
    end: int
    text: str
    n_tokens: int


def chunk_fixed(text: str, token_spans: TokenSpans, max_tokens: int, overlap: int) -> list[Chunk]:
    """Split ``text`` into windows of ``max_tokens`` tokens overlapping by ``overlap``."""
    return _window_chunks(text, 0, len(text), token_spans, max_tokens, overlap)


def _window_chunks(
    text: str,
    start: int,
    end: int,
    token_spans: TokenSpans,
    max_tokens: int,
    overlap: int,
) -> list[Chunk]:
    """Chunks of overlapping token windows over ``text[start:end]``.

    A window can start or end inside a word ("innu|merable"): tokenized alone, the
    slice can then give a token or two more than the window had. The window is
    shortened until the slice itself fits, so ``n_tokens`` is always the count of the
    chunk text as the embedding model will see it.

    The next window starts ``overlap`` tokens before the end of the window as it was
    kept, after any shortening, and at least one token after the start of the previous
    one. Planning every window in advance would lose the tokens cut from a window
    shortened by more than ``overlap``: they would be in no chunk.

    Raises:
        ValueError: ``overlap`` is not in ``[0, max_tokens)``: the windows would never
            move forward.
    """
    if not 0 <= overlap < max_tokens:
        raise ValueError(f"overlap must be in [0, {max_tokens}), got {overlap}")
    spans = token_spans(text[start:end])
    chunks: list[Chunk] = []
    first = 0
    while first < len(spans):
        last = min(first + max_tokens, len(spans))  # window of tokens first..last-1
        while True:
            chunk_start, chunk_end = start + spans[first][0], start + spans[last - 1][1]
            n_tokens = len(token_spans(text[chunk_start:chunk_end]))
            if n_tokens <= max_tokens or last - first == 1:
                break
            last -= 1
        chunks.append(
            Chunk(len(chunks), chunk_start, chunk_end, text[chunk_start:chunk_end], n_tokens)
        )
        if last == len(spans):
            break
        first = max(last - overlap, first + 1)
    return chunks


def paragraph_spans(text: str) -> list[tuple[int, int]]:
    """Character spans of the paragraphs of ``text``, without surrounding whitespace."""
    spans = []
    position = 0
    for match in [*_PARAGRAPH_BREAK.finditer(text), None]:
        end = match.start() if match else len(text)
        _append_stripped(text, position, end, spans)
        position = match.end() if match else len(text)
    return spans


def sentence_spans(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Character spans of the sentences of ``text[start:end]``.

    A full stop after a word of ``ABBREVIATIONS`` ("Mr.") is not a sentence end.
    """
    spans = []
    position = start
    for match in _SENTENCE_END.finditer(text, start, end):
        word = re.search(r"(\w+)\W*$", text[position : match.start() + 1])
        if word and word.group(1) in ABBREVIATIONS and text[match.start()] == ".":
            continue
        _append_stripped(text, position, match.end(), spans)
        position = match.end()
    _append_stripped(text, position, end, spans)
    return spans


def _append_stripped(text: str, start: int, end: int, spans: list[tuple[int, int]]) -> None:
    piece = text[start:end]
    stripped = piece.strip()
    if stripped:
        left = start + len(piece) - len(piece.lstrip())
        spans.append((left, left + len(stripped)))


def chunk_paragraphs(
    text: str, token_spans: TokenSpans, max_tokens: int, overlap: int
) -> list[Chunk]:
    """Merge whole paragraphs (or sentences of long paragraphs) up to ``max_tokens``.

    ``overlap`` is used only to cut a single sentence longer than ``max_tokens``.
    """

    def count(start: int, end: int) -> int:
        return len(token_spans(text[start:end]))

    # Units: paragraphs that fit, otherwise their sentences, otherwise windows.
    units: list[tuple[int, int]] = []
    for p_start, p_end in paragraph_spans(text):
        if count(p_start, p_end) <= max_tokens:
            units.append((p_start, p_end))
            continue
        for s_start, s_end in sentence_spans(text, p_start, p_end):
            if count(s_start, s_end) <= max_tokens:
                units.append((s_start, s_end))
            else:
                windows = _window_chunks(text, s_start, s_end, token_spans, max_tokens, overlap)
                units.extend((w.start, w.end) for w in windows)

    # Greedy merge: extend the current chunk with the next unit while it fits. The
    # count is made on the real slice, separators included.
    chunks: list[Chunk] = []
    current: tuple[int, int] | None = None
    for unit in units:
        if current is not None and count(current[0], unit[1]) <= max_tokens:
            current = (current[0], unit[1])
            continue
        if current is not None:
            chunks.append(_chunk(text, len(chunks), current, count))
        current = unit
    if current is not None:
        chunks.append(_chunk(text, len(chunks), current, count))
    return chunks


def _chunk(text: str, index: int, span: tuple[int, int], count: Callable[[int, int], int]) -> Chunk:
    start, end = span
    return Chunk(index, start, end, text[start:end], count(start, end))


def chunk_text(
    text: str, strategy: str, token_spans: TokenSpans, max_tokens: int, overlap: int
) -> list[Chunk]:
    """Split one chapter with the named strategy.

    Raises:
        ValueError: unknown strategy.
    """
    if strategy == "fixed":
        return chunk_fixed(text, token_spans, max_tokens, overlap)
    if strategy == "paragraph":
        return chunk_paragraphs(text, token_spans, max_tokens, overlap)
    raise ValueError(f"unknown chunking strategy {strategy!r}; expected one of {STRATEGIES}")
