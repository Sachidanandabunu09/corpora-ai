import re
import time
import uuid
from contextvars import ContextVar
from logging import WARNING

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.telemetry import emit

HEADER = "X-Request-ID"
_VALID_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


def current_request_id() -> str | None:
    return _request_id.get()


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Give every request an ID, reuse a sane one from the caller, and echo it back."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        supplied = request.headers.get(HEADER, "")
        request_id = supplied if _VALID_ID.match(supplied) else uuid.uuid4().hex
        token = _request_id.set(request_id)
        started = time.perf_counter()
        route_name = "unmatched"
        try:
            response = await call_next(request)
            route_name = getattr(request.scope.get("route"), "path", "unmatched")
            response.headers[HEADER] = request_id
            emit(
                "http.request",
                method=request.method,
                route=route_name,
                status_code=response.status_code,
                duration_ms=round((time.perf_counter() - started) * 1000),
            )
            return response
        except Exception as error:
            emit(
                "http.request.error",
                level=WARNING,
                method=request.method,
                route=route_name,
                status_code=500,
                duration_ms=round((time.perf_counter() - started) * 1000),
                error_type=type(error).__name__,
            )
            raise
        finally:
            _request_id.reset(token)
