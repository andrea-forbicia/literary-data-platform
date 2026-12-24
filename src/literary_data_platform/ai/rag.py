"""Answer a question from the retrieved chunks with the local LLM (step 1.8.6).

The flow:

1. retrieve the ``RAG_TOP_K`` closest ``paragraph`` chunks, with the bge query prefix
   (D31) and the optional filters;
2. number them in the prompt, each with book, author and chapter:
   ``[1] Pride and Prejudice by Austen, Jane, CHAPTER III.``;
3. ask ``llama3.1:8b`` on Ollama (``POST /api/chat``, D32) to answer only from those
   passages and to cite them by number, or to say that they do not contain the answer;
4. turn the numbers cited into the sources (book and chapter) from the retrieval
   metadata, not from the model's text: the model cannot invent a chapter name, and a
   number that matches no passage is reported as an invalid citation.

``LLM_NUM_CTX`` must hold the system prompt, the passages and the answer. Ollama
silently drops the start of a prompt longer than the window: the passages, which come
before the question. Measured on Ollama 0.40.19 (D32 update), a truncated prompt is
cut to ``num_ctx / 2 + 2`` tokens and reported with that count, never with
``num_ctx``. So the prompt must fit in half the window: a reported count above
``num_ctx // 2`` is a truncated prompt, or one that leaves less than half the window
for the answer, and both are errors here.

Run it with ``make rag-ask Q="..."`` or::

    python -m literary_data_platform.ai.rag "question" [--author NAME] [--book ID]
"""

from __future__ import annotations

import argparse
import logging
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import psycopg
import requests

from literary_data_platform.ai.load_rag import check_embedding_model, read_load_info
from literary_data_platform.ai.retrieval import Filters, Hit, encode_questions, retrieve
from literary_data_platform.config import (
    SettingError,
    load_env_file,
    postgres_conninfo,
    require_env,
)
from literary_data_platform.transform.load_gutenberg import LoadError

logger = logging.getLogger(__name__)

STRATEGY = "paragraph"  # D31
NO_ANSWER = "The passages do not contain the answer."

SYSTEM_PROMPT = f"""You answer questions about classic books using only the numbered \
passages given with the question.

Rules:
- Use only the passages. Do not use anything else you know about the books.
- After every sentence that uses a passage, cite it with its number in square brackets, \
for example [2]. Cite only numbers that appear in the passages.
- If the passages do not contain the answer, reply exactly: {NO_ANSWER}
- Answer in at most five sentences, in plain English."""

_CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")  # [2] or [1, 3]


class LLMError(Exception):
    """The LLM server failed or answered in an unexpected way."""


@dataclass(frozen=True)
class LLMSettings:
    url: str  # Ollama base URL: http://127.0.0.1:11434
    model: str
    temperature: float
    num_ctx: int  # context window in tokens
    timeout: float  # seconds for one answer


@dataclass(frozen=True)
class LLMReply:
    text: str
    prompt_tokens: int  # tokens of the prompt, as counted by the model
    answer_tokens: int
    seconds: float  # total time reported by Ollama (model load included)


@dataclass(frozen=True)
class Answer:
    question: str
    text: str
    hits: list[Hit]
    cited: list[int]  # passage numbers cited, valid ones, in order of first citation
    invalid_citations: list[int]  # numbers that match no passage
    reply: LLMReply | None  # None when no passage was retrieved

    @property
    def sources(self) -> list[Hit]:
        """The cited passages, with book and chapter for the citation."""
        return [self.hits[n - 1] for n in self.cited]

    @property
    def declined(self) -> bool:
        """The model said the passages do not contain the answer."""
        return NO_ANSWER.rstrip(".").lower() in self.text.lower()


def llm_settings(environ: Mapping[str, str] | None = None) -> LLMSettings:
    """LLM settings from the environment.

    Raises:
        SettingError: a setting is missing.
        ValueError: a number does not parse.
    """
    return LLMSettings(
        url=require_env("OLLAMA_URL", environ).rstrip("/"),
        model=require_env("LLM_MODEL", environ),
        temperature=float(require_env("LLM_TEMPERATURE", environ)),
        num_ctx=int(require_env("LLM_NUM_CTX", environ)),
        timeout=float(require_env("LLM_TIMEOUT", environ)),
    )


def format_passages(hits: Sequence[Hit]) -> str:
    """The retrieved chunks, numbered from 1, each under a line naming its source."""
    blocks = []
    for number, hit in enumerate(hits, start=1):
        author = f" by {hit.author}" if hit.author else ""
        blocks.append(f"[{number}] {hit.title}{author}, {hit.chapter_label}\n{hit.text.strip()}")
    return "\n\n".join(blocks)


def build_messages(question: str, hits: Sequence[Hit]) -> list[dict[str, str]]:
    """Chat messages for the model: the rules, then the passages and the question."""
    user = f"Passages:\n\n{format_passages(hits)}\n\nQuestion: {question.strip()}"
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def prompt_budget(num_ctx: int) -> int:
    """Most prompt tokens accepted with a window of ``num_ctx`` tokens: half of it.

    Ollama 0.40.19 cuts a prompt longer than the window to ``num_ctx / 2 + 2`` tokens,
    so a reported count above half the window may be a truncated prompt. The other half
    is left for the answer.
    """
    return num_ctx // 2


def chat(
    session: requests.Session, settings: LLMSettings, messages: list[dict[str, str]]
) -> LLMReply:
    """One non-streaming ``POST /api/chat`` to Ollama.

    Raises:
        LLMError: connection failure, timeout, HTTP error, unexpected body (also one
            without ``prompt_eval_count``), or a prompt over half the context window
            (Ollama may have cut its start).
    """
    body = {
        "model": settings.model,
        "messages": messages,
        "stream": False,
        "options": {"temperature": settings.temperature, "num_ctx": settings.num_ctx},
    }
    try:
        response = session.post(f"{settings.url}/api/chat", json=body, timeout=settings.timeout)
        response.raise_for_status()
        data = response.json()
        text = data["message"]["content"]
        # Required, not defaulted to 0: without it a truncated prompt would go unnoticed.
        prompt_tokens = int(data["prompt_eval_count"])
    except requests.RequestException as exc:
        raise LLMError(f"Ollama request failed: {exc}") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise LLMError(f"unexpected answer from Ollama: {exc!r}") from exc

    if prompt_tokens > prompt_budget(settings.num_ctx):
        raise LLMError(
            f"the prompt ({prompt_tokens} tokens) is over half the context window of "
            f"{settings.num_ctx} tokens, so Ollama may have cut its start: raise "
            "LLM_NUM_CTX or lower RAG_TOP_K"
        )
    return LLMReply(
        text=text.strip(),
        prompt_tokens=prompt_tokens,
        answer_tokens=int(data.get("eval_count", 0)),
        seconds=int(data.get("total_duration", 0)) / 1e9,  # nanoseconds
    )


def parse_citations(text: str, n_passages: int) -> tuple[list[int], list[int]]:
    """Passage numbers cited in ``text``: (valid, invalid), each in order, no repeats."""
    valid: list[int] = []
    invalid: list[int] = []
    for match in _CITATION.finditer(text):
        for number in (int(n) for n in match.group(1).split(",")):
            target = valid if 1 <= number <= n_passages else invalid
            if number not in target:
                target.append(number)
    return valid, invalid


def answer_question(
    connection: psycopg.Connection[Any],
    embedding_model: Any,
    session: requests.Session,
    settings: LLMSettings,
    question: str,
    k: int,
    ef_search: int,
    filters: Filters | None = None,
) -> Answer:
    """Retrieve, ask the LLM, and map its citations to book and chapter."""
    (vector,) = encode_questions(embedding_model, [question], use_prefix=True)
    hits = retrieve(connection, vector, STRATEGY, k, ef_search, filters)
    if not hits:  # filters that match no book: nothing to ask the model about
        return Answer(question, NO_ANSWER, [], [], [], None)
    reply = chat(session, settings, build_messages(question, hits))
    cited, invalid = parse_citations(reply.text, len(hits))
    return Answer(question, reply.text, hits, cited, invalid, reply)


def format_answer(answer: Answer) -> str:
    """The answer followed by its sources, for the terminal."""
    lines = [answer.text, ""]
    for number, hit in zip(answer.cited, answer.sources, strict=True):
        lines.append(f"[{number}] {hit.title}, {hit.chapter_label} (ebook {hit.ebook_id})")
    if answer.invalid_citations:
        lines.append(f"Invalid citations: {answer.invalid_citations}")
    if answer.reply:
        r = answer.reply
        lines.append(
            f"({r.prompt_tokens} prompt tokens, {r.answer_tokens} answer tokens, {r.seconds:.1f} s)"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    """Command line entry point. Returns 0 on success, 1 on error."""
    parser = argparse.ArgumentParser(description="Ask a question to the RAG.")
    parser.add_argument("question")
    parser.add_argument("--author", help="part of the author's name, e.g. austen")
    parser.add_argument("--book", type=int, action="append", help="ebook ID (repeatable)")
    args = parser.parse_args(argv)
    try:
        conninfo = postgres_conninfo(environ)
        settings = llm_settings(environ)
        model_name = require_env("EMBEDDING_MODEL", environ)
        k = int(require_env("RAG_TOP_K", environ))
        ef_search = int(require_env("HNSW_EF_SEARCH", environ))
    except (SettingError, ValueError) as exc:
        logger.error("%s", exc)
        return 1

    filters = Filters(ebook_ids=args.book or (), author=args.author)
    try:
        with psycopg.connect(conninfo) as connection, requests.Session() as session:
            check_embedding_model(read_load_info(connection), model_name)

            from sentence_transformers import SentenceTransformer  # slow import: after the check

            embedding_model = SentenceTransformer(model_name, device="cpu")  # one query
            started = time.perf_counter()
            answer = answer_question(
                connection, embedding_model, session, settings, args.question, k, ef_search, filters
            )
    except (LLMError, LoadError, psycopg.Error) as exc:
        logger.error("%s", exc)
        return 1
    logger.info("Answer in %.1f s\n%s", time.perf_counter() - started, format_answer(answer))
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    load_env_file()
    raise SystemExit(main())
