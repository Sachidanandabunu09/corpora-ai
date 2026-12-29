import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.core.telemetry import emit
from app.domain.ports import ProviderError

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def _delay(response: httpx.Response | None, attempt: int) -> float:
    if response is not None:
        try:
            return min(float(response.headers["Retry-After"]), 10.0)
        except (KeyError, ValueError):
            pass
    return float(2 ** (attempt - 1))


def post_json(
    client: httpx.Client,
    url: str,
    *,
    provider: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    sleep: Callable[[float], None] = time.sleep,
    max_attempts: int = 3,
) -> dict[str, Any]:
    """POST JSON, retrying rate limits and server errors. Never puts secrets in errors."""
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.post(url, headers=headers, json=payload)
        except httpx.TransportError as error:
            if attempt == max_attempts:
                emit(
                    "llm.provider_error",
                    level=logging.WARNING,
                    provider=provider,
                    attempt=attempt,
                    error_type=type(error).__name__,
                    retryable=True,
                )
                raise ProviderError(
                    provider, f"network error ({type(error).__name__})", retryable=True
                ) from None
            emit(
                "llm.retry",
                level=logging.WARNING,
                provider=provider,
                attempt=attempt,
                max_attempts=max_attempts,
                error_type=type(error).__name__,
            )
            sleep(_delay(None, attempt))
            continue
        if response.status_code == 200:
            return response.json()
        retryable = response.status_code in RETRYABLE_STATUS
        if retryable and attempt < max_attempts:
            emit(
                "llm.retry",
                level=logging.WARNING,
                provider=provider,
                attempt=attempt,
                max_attempts=max_attempts,
                status_code=response.status_code,
            )
            sleep(_delay(response, attempt))
            continue
        emit(
            "llm.provider_error",
            level=logging.WARNING,
            provider=provider,
            attempt=attempt,
            status_code=response.status_code,
            retryable=retryable,
        )
        raise ProviderError(provider, f"HTTP {response.status_code}", retryable=retryable)
    raise AssertionError("unreachable")
