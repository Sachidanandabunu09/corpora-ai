import time
from collections.abc import Callable, Sequence

import httpx

from app.adapters.llm.http import post_json
from app.core.telemetry import emit
from app.domain.ports import ChatMessage, ChatResult, ProviderError

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GeminiChat:
    provider = "gemini"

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
        system = [m.content for m in messages if m.role == "system"]
        payload: dict = {
            "contents": [
                {
                    "role": "model" if m.role == "assistant" else "user",
                    "parts": [{"text": m.content}],
                }
                for m in messages
                if m.role != "system"
            ],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system)}]}
        started = time.monotonic()
        data = post_json(
            self.client,
            f"{self.base_url}/models/{self.model}:generateContent",
            provider=self.provider,
            headers={"x-goog-api-key": self.api_key},
            payload=payload,
            sleep=self.sleep,
        )
        candidates = data.get("candidates") or [{}]
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text.strip():
            reason = candidates[0].get("finishReason", "unknown")
            raise ProviderError(
                self.provider, f"empty response (finishReason={reason})", retryable=False
            )
        usage = data.get("usageMetadata") or {}
        result = ChatResult(
            text=text,
            provider=self.provider,
            model=self.model,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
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
