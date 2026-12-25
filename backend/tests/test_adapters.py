import json

import httpx
import pytest

from app.adapters.embeddings.gemini import GeminiEmbedder
from app.adapters.factory import ConfigError, build_chat_model, build_embedder
from app.adapters.llm.fallback import FallbackChat
from app.adapters.llm.gemini import GeminiChat
from app.adapters.llm.groq import GroqChat
from app.adapters.vector.memory import InMemoryVectorStore
from app.core.config import Settings
from app.domain.ports import ChatMessage, ChunkRecord, ProviderError

KEY = "super-secret-key-123"
MESSAGES = [
    ChatMessage("system", "Be brief."),
    ChatMessage("user", "Hi"),
    ChatMessage("assistant", "Hello"),
]


def client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def gemini_ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {"content": {"parts": [{"text": "hidden", "thought": True}, {"text": "ready"}]}}
            ],
            "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 2},
        },
    )


def test_gemini_chat_request_and_response() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key_header"] = request.headers["x-goog-api-key"]
        seen["body"] = json.loads(request.content)
        return gemini_ok(request)

    result = GeminiChat(KEY, "m1", client=client_for(handler)).generate(MESSAGES, temperature=0.2)

    assert result.text == "ready"
    assert (result.provider, result.model, result.input_tokens, result.output_tokens) == (
        "gemini",
        "m1",
        7,
        2,
    )
    assert seen["url"].endswith("/models/m1:generateContent")
    assert KEY not in seen["url"] and seen["key_header"] == KEY
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "Be brief."
    assert [c["role"] for c in seen["body"]["contents"]] == ["user", "model"]
    assert seen["body"]["generationConfig"]["temperature"] == 0.2


def test_groq_chat_request_and_response() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ready"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 1},
            },
        )

    result = GroqChat(KEY, "g1", client=client_for(handler)).generate(MESSAGES)

    assert result.text == "ready" and result.input_tokens == 5
    assert seen["auth"] == f"Bearer {KEY}"
    assert seen["body"]["messages"][0] == {"role": "system", "content": "Be brief."}


def test_rate_limits_are_retried_then_succeed() -> None:
    calls, waits = [], []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"Retry-After": "2"}, text="slow down")
        return gemini_ok(request)

    result = GeminiChat(KEY, "m", client=client_for(handler), sleep=waits.append).generate(MESSAGES)

    assert result.text == "ready" and len(calls) == 3 and waits == [2.0, 2.0]


def test_persistent_server_errors_become_retryable_provider_errors() -> None:
    chat = GeminiChat(
        KEY,
        "m",
        client=client_for(lambda r: httpx.Response(503, text="down")),
        sleep=lambda s: None,
    )

    with pytest.raises(ProviderError) as error:
        chat.generate(MESSAGES)

    assert error.value.retryable and "503" in str(error.value)


def test_bad_key_is_not_retryable_and_never_leaks_the_key() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(403, text="API key not valid")

    with pytest.raises(ProviderError) as error:
        GeminiChat(KEY, "m", client=client_for(handler)).generate(MESSAGES)

    assert not error.value.retryable and len(calls) == 1 and KEY not in str(error.value)


def test_network_failures_do_not_leak_the_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(ProviderError) as error:
        GeminiChat(KEY, "m", client=client_for(handler), sleep=lambda s: None).generate(MESSAGES)

    assert error.value.retryable and KEY not in str(error.value)


def test_empty_answers_are_errors() -> None:
    blocked = httpx.Response(200, json={"candidates": [{"finishReason": "SAFETY"}]})

    with pytest.raises(ProviderError, match="SAFETY"):
        GeminiChat(KEY, "m", client=client_for(lambda r: blocked)).generate(MESSAGES)


class Stub:
    def __init__(self, error: ProviderError | None = None) -> None:
        self.error, self.calls = error, 0

    def generate(self, messages, *, temperature=0.0, max_tokens=2048):
        self.calls += 1
        if self.error:
            raise self.error
        return "ok"


def test_fallback_moves_on_only_for_temporary_failures() -> None:
    down, healthy = Stub(ProviderError("a", "down", retryable=True)), Stub()
    assert FallbackChat([down, healthy]).generate(MESSAGES) == "ok" and healthy.calls == 1

    misconfigured, untouched = Stub(ProviderError("a", "bad key", retryable=False)), Stub()
    with pytest.raises(ProviderError, match="bad key"):
        FallbackChat([misconfigured, untouched]).generate(MESSAGES)
    assert untouched.calls == 0

    with pytest.raises(ProviderError, match="down"):
        FallbackChat([down, Stub(ProviderError("b", "down", retryable=True))]).generate(MESSAGES)


def embed_handler(dimensions: int, seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        return httpx.Response(
            200, json={"embedding": {"values": [3.0, 4.0] + [0.0] * (dimensions - 2)}}
        )

    return handler


def test_embedder_uses_task_text_requests_dimensions_and_normalises() -> None:
    seen: list = []
    embedder = GeminiEmbedder(KEY, "e1", 4, client=client_for(embed_handler(4, seen)))

    query = embedder.embed_query("leave?")
    (document,) = embedder.embed_documents(["Annual leave is 20 days."])

    assert seen[0]["content"]["parts"][0]["text"] == "task: search result | query: leave?"
    assert seen[1]["content"]["parts"][0]["text"] == "title: none | text: Annual leave is 20 days."
    assert seen[0]["outputDimensionality"] == 4
    assert query == document == [0.6, 0.8, 0.0, 0.0]


def test_embedder_rejects_wrong_dimensions() -> None:
    embedder = GeminiEmbedder(KEY, "e1", 8, client=client_for(embed_handler(4, [])))

    with pytest.raises(ProviderError, match="expected 8 dimensions, got 4"):
        embedder.embed_query("x")


def chunk(id_: str, doc: str, vector: list[float], visibility: str) -> ChunkRecord:
    return ChunkRecord(id_, doc, f"text {id_}", vector, visibility)


def test_vector_store_ranks_and_filters_by_visibility() -> None:
    store = InMemoryVectorStore()
    store.add(
        [
            chunk("a", "d1", [1.0, 0.0], "general"),
            chunk("b", "d2", [0.9, 0.1], "hr"),
            chunk("c", "d3", [0.0, 1.0], "general"),
        ]
    )

    everything = store.search([1.0, 0.0], limit=3, allowed_visibilities={"general", "hr"})
    general_only = store.search([1.0, 0.0], limit=3, allowed_visibilities={"general"})
    nothing = store.search([1.0, 0.0], limit=3, allowed_visibilities=set())

    assert [h.chunk_id for h in everything] == ["a", "b", "c"]
    assert [h.chunk_id for h in general_only] == ["a", "c"]
    assert nothing == []
    store.delete_document("d1")
    assert [
        h.chunk_id for h in store.search([1.0, 0.0], limit=3, allowed_visibilities={"general"})
    ] == ["c"]


def test_factory_builds_providers_from_settings_and_reports_problems() -> None:
    both = Settings(gemini_api_key="k1", groq_api_key="k2", _env_file=None)
    assert isinstance(build_chat_model(both), FallbackChat)
    assert isinstance(
        build_chat_model(both.model_copy(update={"chat_providers": "groq"})), GroqChat
    )
    assert build_embedder(both).dimensions == 1536

    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        build_chat_model(Settings(_env_file=None))
    with pytest.raises(ConfigError, match="Unknown"):
        build_chat_model(Settings(chat_providers="other", _env_file=None))
