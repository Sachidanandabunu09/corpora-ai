import time
from collections.abc import Callable, Sequence

import httpx

from app.adapters.llm.http import post_json
from app.core.telemetry import emit
from app.domain.ports import ChatMessage, ChatResult, ProviderError

BASE_URL = "https://api.groq.com/openai/v1"


class GroqChat:
    provider = "groq"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        client: httpx.Client | None = None,
        base_url: str = BASE_URL,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.client = client or httpx.Client(timeout=60)
        self.base_url = base_url
        self.sleep = sleep

    def generate(
        self, messages: Sequence[ChatMessage], *, temperature: float = 0.0, max_tokens: int = 2048
    ) -> ChatResult:
        started = time.monotonic()
        data = post_json(
            self.client,
            f"{self.base_url}/chat/completions",
            provider=self.provider,
            headers={"Authorization": f"Bearer {self.api_key}"},
            payload={
                "model": self.model,
                "messages": [{"role": m.role, "content": m.content} for m in messages],
                "temperature": temperature,
                "max_completion_tokens": max_tokens,
            },
            sleep=self.sleep,
        )
        choices = data.get("choices") or [{}]
        text = (choices[0].get("message") or {}).get("content") or ""
        if not text.strip():
            reason = choices[0].get("finish_reason", "unknown")
            raise ProviderError(
                self.provider, f"empty response (finish_reason={reason})", retryable=False
            )
        usage = data.get("usage") or {}
        result = ChatResult(
            text=text,
            provider=self.provider,
            model=self.model,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            latency_ms=int((time.monotonic() - started) * 1000),
        )
        emit(
            "llm.call",
            provider=result.provider,
            model=result.model,
            latency_ms=result.latency_ms,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )
        return result
