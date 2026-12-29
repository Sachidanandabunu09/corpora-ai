import math
import time
from collections.abc import Callable, Sequence

import httpx

from app.adapters.llm.http import post_json
from app.core.telemetry import emit
from app.domain.ports import ProviderError

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GeminiEmbedder:
    """Gemini Embedding 2 takes no task-type field, so the task is written into the text.
    Both templates must contain {text} and can be changed in settings."""

    provider = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        dimensions: int,
        *,
        query_template: str = "task: search result | query: {text}",
        document_template: str = "title: none | text: {text}",
        client: httpx.Client | None = None,
        base_url: str = BASE_URL,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.dimensions = dimensions
        self.query_template = query_template
        self.document_template = document_template
        self.client = client or httpx.Client(timeout=60)
        self.base_url = base_url
        self.sleep = sleep

    def _embed(self, text: str) -> list[float]:
        started = time.monotonic()
        data = post_json(
            self.client,
            f"{self.base_url}/models/{self.model}:embedContent",
            provider=self.provider,
            headers={"x-goog-api-key": self.api_key},
            payload={
                "model": f"models/{self.model}",
                "content": {"parts": [{"text": text}]},
                "outputDimensionality": self.dimensions,
            },
            sleep=self.sleep,
        )
        values = (data.get("embedding") or {}).get("values")
        if not values or len(values) != self.dimensions:
            got = len(values) if values else 0
            raise ProviderError(
                self.provider,
                f"expected {self.dimensions} dimensions, got {got}",
                retryable=False,
            )
        # Shortened vectors are not unit length, so normalise them for cosine search.
        norm = math.sqrt(sum(v * v for v in values)) or 1.0
        vector = [v / norm for v in values]
        emit(
            "embedding.call",
            provider=self.provider,
            model=self.model,
            latency_ms=round((time.monotonic() - started) * 1000),
            dimensions=self.dimensions,
        )
        return vector

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed(self.document_template.format(text=t)) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(self.query_template.format(text=text))
