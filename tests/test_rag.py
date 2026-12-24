import json
from datetime import date

import numpy as np
import pytest
import requests
import responses

from literary_data_platform.ai import rag
from literary_data_platform.ai.load_rag import LoadInfo
from literary_data_platform.ai.rag import (
    NO_ANSWER,
    Answer,
    LLMError,
    LLMSettings,
    answer_question,
    build_messages,
    chat,
    format_answer,
    llm_settings,
    parse_citations,
)
from literary_data_platform.ai.retrieval import QUERY_PREFIX, Hit
from literary_data_platform.config import SettingError

SETTINGS = LLMSettings(
    url="http://ollama.test", model="llama3.1:8b", temperature=0.0, num_ctx=4096, timeout=5
)
CHAT_URL = "http://ollama.test/api/chat"


def hit(rank: int, chapter: int = 3, text: str = "She is tolerable.") -> Hit:
    return Hit(
        rank=rank,
        ebook_id=1342,
        title="Pride and Prejudice",
        author="Austen, Jane",
        chapter_number=chapter,
        chapter_label=f"CHAPTER {chapter}.",
        chunk_index=0,
        distance=0.2,
        text=text,
    )


def ollama_body(content: str, prompt_tokens: int = 900) -> dict:
    return {
        "model": "llama3.1:8b",
        "message": {"role": "assistant", "content": content},
        "done": True,
        "prompt_eval_count": prompt_tokens,
        "eval_count": 40,
        "total_duration": 2_500_000_000,
    }


# --- the prompt -----------------------------------------------------------------------


def test_the_passages_are_numbered_with_book_author_and_chapter():
    messages = build_messages("  What does Darcy say? ", [hit(1), hit(2, chapter=5)])
    assert [m["role"] for m in messages] == ["system", "user"]
    user = messages[1]["content"]
    assert "[1] Pride and Prejudice by Austen, Jane, CHAPTER 3.\nShe is tolerable." in user
    assert "[2] Pride and Prejudice by Austen, Jane, CHAPTER 5." in user
    assert user.endswith("Question: What does Darcy say?")


def test_the_rules_tell_the_model_how_to_decline():
    assert f"reply exactly: {NO_ANSWER}" in build_messages("Q?", [hit(1)])[0]["content"]


# --- citations ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "valid", "invalid"),
    [
        ("He refuses [1]. She laughs [2][1].", [1, 2], []),
        ("Both [1, 3].", [1, 3], []),
        ("Made up [7] and [0].", [], [7, 0]),
        ("No citation at all.", [], []),
        ("A year [1813] is not a passage.", [], [1813]),
    ],
)
def test_parse_citations(text, valid, invalid):
    assert parse_citations(text, n_passages=5) == (valid, invalid)


def test_sources_come_from_the_retrieval_not_from_the_model():
    hits = [hit(1, chapter=3), hit(2, chapter=5)]
    answer = Answer("Q?", "Text [2].", hits, [2], [], None)
    assert [h.chapter_label for h in answer.sources] == ["CHAPTER 5."]
    assert "[2] Pride and Prejudice, CHAPTER 5. (ebook 1342)" in format_answer(answer)


def test_declined_recognises_the_no_answer_sentence():
    assert Answer("Q?", NO_ANSWER, [], [], [], None).declined
    assert not Answer("Q?", "Darcy refuses to dance [1].", [], [1], [], None).declined


# --- the HTTP call (server replaced by responses) ---------------------------------------


@responses.activate
def test_chat_sends_model_messages_and_options_without_streaming():
    responses.post(CHAT_URL, json=ollama_body("He refuses to dance [1]."))
    with requests.Session() as session:
        reply = chat(session, SETTINGS, build_messages("Q?", [hit(1)]))
    sent = json.loads(responses.calls[0].request.body)
    assert sent["model"] == "llama3.1:8b"
    assert sent["stream"] is False
    assert sent["options"] == {"temperature": 0.0, "num_ctx": 4096}
    assert [m["role"] for m in sent["messages"]] == ["system", "user"]
    assert reply.text == "He refuses to dance [1]."
    assert (reply.prompt_tokens, reply.answer_tokens, reply.seconds) == (900, 40, 2.5)


@responses.activate
def test_a_truncated_prompt_is_an_error():
    # Ollama 0.40.19 cuts a prompt longer than the window to num_ctx / 2 + 2 tokens and
    # reports that count (measured with 1024, 2048 and 4096): never num_ctx itself.
    responses.post(CHAT_URL, json=ollama_body("Answer.", prompt_tokens=4096 // 2 + 2))
    with requests.Session() as session, pytest.raises(LLMError, match="LLM_NUM_CTX"):
        chat(session, SETTINGS, build_messages("Q?", [hit(1)]))


@responses.activate
@pytest.mark.parametrize("prompt_tokens", [4096 // 2 + 1, 4096])
def test_a_prompt_over_half_the_window_is_an_error(prompt_tokens):
    responses.post(CHAT_URL, json=ollama_body("Answer.", prompt_tokens=prompt_tokens))
    with requests.Session() as session, pytest.raises(LLMError, match="over half"):
        chat(session, SETTINGS, build_messages("Q?", [hit(1)]))


@responses.activate
def test_a_prompt_of_exactly_half_the_window_is_accepted():
    responses.post(CHAT_URL, json=ollama_body("Answer [1].", prompt_tokens=4096 // 2))
    with requests.Session() as session:
        reply = chat(session, SETTINGS, build_messages("Q?", [hit(1)]))
    assert reply.prompt_tokens == 2048


@responses.activate
def test_an_http_error_becomes_an_llm_error():
    responses.post(CHAT_URL, status=404, json={"error": "model 'llama3.1:8b' not found"})
    with requests.Session() as session, pytest.raises(LLMError, match="404"):
        chat(session, SETTINGS, [])


@responses.activate
def test_a_body_without_message_becomes_an_llm_error():
    responses.post(CHAT_URL, json={"done": True})
    with requests.Session() as session, pytest.raises(LLMError, match="unexpected"):
        chat(session, SETTINGS, [])


@responses.activate
def test_a_body_without_the_prompt_count_becomes_an_llm_error():
    # Without the count nobody can tell whether Ollama cut the prompt: fail closed.
    body = ollama_body("Answer [1].")
    del body["prompt_eval_count"]
    responses.post(CHAT_URL, json=body)
    with requests.Session() as session, pytest.raises(LLMError, match="prompt_eval_count"):
        chat(session, SETTINGS, [])


def test_a_server_that_is_not_running_becomes_an_llm_error():
    closed = LLMSettings("http://127.0.0.1:9", "m", 0.0, 4096, timeout=2)  # port 9: discard
    with requests.Session() as session, pytest.raises(LLMError, match="request failed"):
        chat(session, closed, [])


# --- the whole flow, with retrieval replaced --------------------------------------------


class FakeModel:
    def encode(self, texts, **kwargs):
        self.texts = texts
        return np.ones((len(texts), 3), dtype=np.float32)


@responses.activate
def test_answer_question_uses_paragraph_chunks_with_the_prefix(monkeypatch):
    calls = {}

    def fake_retrieve(connection, vector, strategy, k, ef_search, filters):
        calls.update(strategy=strategy, k=k, ef_search=ef_search)
        return [hit(1), hit(2, chapter=5)]

    monkeypatch.setattr(rag, "retrieve", fake_retrieve)
    responses.post(CHAT_URL, json=ollama_body("Darcy finds her tolerable [1]. Wrong [9]."))
    model = FakeModel()
    with requests.Session() as session:
        answer = answer_question(
            None, model, session, SETTINGS, "What does Darcy say?", k=2, ef_search=80
        )
    assert model.texts == [QUERY_PREFIX + "What does Darcy say?"]
    assert calls == {"strategy": "paragraph", "k": 2, "ef_search": 80}
    assert answer.cited == [1] and answer.invalid_citations == [9]
    assert answer.sources[0].chapter_label == "CHAPTER 3."


@responses.activate
def test_no_passage_means_no_call_to_the_model(monkeypatch):
    monkeypatch.setattr(rag, "retrieve", lambda *args: [])
    with requests.Session() as session:
        answer = answer_question(None, FakeModel(), session, SETTINGS, "Q?", k=5, ef_search=40)
    assert answer.declined and answer.reply is None
    assert len(responses.calls) == 0


# --- settings -------------------------------------------------------------------------


def test_llm_settings_read_the_environment():
    environ = {
        "OLLAMA_URL": "http://127.0.0.1:11434/",
        "LLM_MODEL": "llama3.1:8b",
        "LLM_TEMPERATURE": "0",
        "LLM_NUM_CTX": "4096",
        "LLM_TIMEOUT": "120",
    }
    settings = llm_settings(environ)
    assert settings.url == "http://127.0.0.1:11434"  # trailing slash removed
    assert (settings.num_ctx, settings.timeout) == (4096, 120.0)
    with pytest.raises(SettingError, match="LLM_MODEL"):
        llm_settings({k: v for k, v in environ.items() if k != "LLM_MODEL"})


def test_main_refuses_another_embedding_model_before_loading_it(monkeypatch, caplog):
    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(rag.psycopg, "connect", lambda conninfo: Connection())
    monkeypatch.setattr(
        rag, "read_load_info", lambda connection: LoadInfo(date(2026, 12, 8), "BAAI/bge-small")
    )
    environ = {
        "POSTGRES_HOST": "h",
        "POSTGRES_PORT": "5432",
        "POSTGRES_USER": "u",
        "POSTGRES_PASSWORD": "p",
        "POSTGRES_DB": "d",
        "OLLAMA_URL": "http://ollama.test",
        "LLM_MODEL": "llama3.1:8b",
        "LLM_TEMPERATURE": "0",
        "LLM_NUM_CTX": "4096",
        "LLM_TIMEOUT": "5",
        "RAG_TOP_K": "5",
        "HNSW_EF_SEARCH": "40",
        "EMBEDDING_MODEL": "another/model",
    }
    assert rag.main(["Q?"], environ=environ) == 1
    assert "EMBEDDING_MODEL is another/model" in caplog.text
