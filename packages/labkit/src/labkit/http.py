"""Resilient async JSON POST transport shared by every lab.

Each lab keeps its own exception hierarchy (``RetryableLLMError``, ``RetryableApiError``, ...)
and plugs it in by subclassing and setting ``retryable_error`` / ``non_retryable_error``.
The retry policy, telemetry and error classification live here once.
"""

import asyncio
import logging
import time
from collections.abc import Mapping
from types import TracebackType
from typing import Any, ClassVar, Protocol, Self

import httpx

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})
_ERROR_DETAIL_CHARS = 240


class PreparedRequest(Protocol):
    """Anything with a URL, headers and a JSON body (each lab's ``PreparedHttpRequest``)."""

    @property
    def url(self) -> str: ...

    @property
    def headers(self) -> Mapping[str, str]: ...

    @property
    def json_body(self) -> dict[str, Any]: ...


class ErrorFactory(Protocol):
    def __call__(
        self, message: str, *, attempts: int, status_code: int | None = None
    ) -> Exception: ...


class RetryableApiError(Exception):
    """Default transient error (timeouts, 429, 5xx) raised after retries are exhausted."""

    def __init__(self, message: str, *, attempts: int, status_code: int | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.status_code = status_code


class NonRetryableApiError(Exception):
    """Default deterministic error (4xx, malformed JSON)."""

    def __init__(self, message: str, *, attempts: int = 1, status_code: int | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.status_code = status_code


class ResilientHttpTransport:
    """Async context-managed JSON POST client with exponential-backoff retries.

    ``post_json`` returns ``(payload, latency_ms, attempts)``.
    """

    retryable_error: ClassVar[ErrorFactory] = RetryableApiError
    non_retryable_error: ClassVar[ErrorFactory] = NonRetryableApiError

    def __init__(
        self,
        *,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        base_backoff_seconds: float = 0.25,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        self._max_retries = max_retries
        self._base_backoff_seconds = base_backoff_seconds
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
        )

    @property
    def client(self) -> httpx.AsyncClient:
        """Underlying client, for subclasses that add streaming or other verbs."""
        return self._client

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying httpx connection pool."""
        await self._client.aclose()

    def backoff_delay(self, attempt: int) -> float:
        """Exponential backoff: base, 2*base, 4*base, ..."""
        return self._base_backoff_seconds * (2 ** (attempt - 1))

    async def post_json(self, prepared: PreparedRequest) -> tuple[dict[str, Any], float, int]:
        """Send a JSON POST with bounded retries; return ``(payload, latency_ms, attempts)``."""
        started = time.perf_counter()
        total_budget = self._max_retries + 1

        for attempt in range(1, total_budget + 1):
            should_retry, payload, error = await self._attempt_post(prepared, attempt)
            if payload is not None:
                latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
                return payload, latency_ms, attempt
            assert error is not None
            if not should_retry or attempt == total_budget:
                raise error

            delay = self.backoff_delay(attempt)
            logger.info(
                "Retrying %s in %.2fs (attempt %d/%d)", prepared.url, delay, attempt, total_budget
            )
            await asyncio.sleep(delay)

        raise AssertionError("Unreachable retry loop termination")

    async def _attempt_post(
        self, prepared: PreparedRequest, attempt: int
    ) -> tuple[bool, dict[str, Any] | None, Exception | None]:
        """Execute one POST; classify the outcome as success, transient or deterministic."""
        try:
            response = await self._client.post(
                prepared.url, headers=dict(prepared.headers), json=prepared.json_body
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            logger.warning("Transport error for %s on attempt %d: %s", prepared.url, attempt, exc)
            return True, None, self.retryable_error(
                f"Transport error calling {prepared.url}: {exc}", attempts=attempt
            )

        status = response.status_code
        if status in RETRYABLE_STATUS_CODES:
            logger.warning("Retryable HTTP %d from %s on attempt %d", status, prepared.url, attempt)
            return True, None, self.retryable_error(
                f"HTTP {status} from {prepared.url}: {error_detail(response)}",
                attempts=attempt,
                status_code=status,
            )
        if status >= 400:
            return False, None, self.non_retryable_error(
                f"HTTP {status} from {prepared.url}: {error_detail(response)}",
                attempts=attempt,
                status_code=status,
            )

        # Malformed JSON on a 2xx is deterministic: _parse_json_object raises immediately.
        return False, self._parse_json_object(response, url=prepared.url, attempt=attempt), None

    def _parse_json_object(
        self, response: httpx.Response, *, url: str, attempt: int
    ) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError as exc:
            raise self.non_retryable_error(
                f"Invalid JSON from {url}: {exc}",
                attempts=attempt,
                status_code=response.status_code,
            ) from exc
        if not isinstance(data, dict):
            raise self.non_retryable_error(
                f"Expected JSON object from {url}, got {type(data).__name__}",
                attempts=attempt,
                status_code=response.status_code,
            )
        return data


def error_detail(response: httpx.Response) -> str:
    """Concise, truncated error body (never echoes request headers or secrets)."""
    return response.text[:_ERROR_DETAIL_CHARS].strip() or "empty error body"
