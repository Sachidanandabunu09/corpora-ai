import logging
from collections.abc import Sequence

from app.core.telemetry import emit
from app.domain.ports import ChatMessage, ChatModel, ChatResult, ProviderError


class FallbackChat:
    """Try each model in order, moving on only after a temporary failure.

    Configuration errors (a bad key, a wrong model name) are raised at once so they are noticed.
    """

    def __init__(self, models: Sequence[ChatModel]) -> None:
        if not models:
            raise ValueError("FallbackChat needs at least one model")
        self.models = list(models)

    def generate(
        self, messages: Sequence[ChatMessage], *, temperature: float = 0.0, max_tokens: int = 2048
    ) -> ChatResult:
        last_error: ProviderError | None = None
        for attempt, model in enumerate(self.models, 1):
            try:
                return model.generate(messages, temperature=temperature, max_tokens=max_tokens)
            except ProviderError as error:
                if not error.retryable:
                    raise
                emit(
                    "llm.fallback",
                    level=logging.WARNING,
                    provider=error.provider,
                    attempt=attempt,
                    retryable=True,
                    fallback_available=attempt < len(self.models),
                )
                last_error = error
        assert last_error is not None
        raise last_error
