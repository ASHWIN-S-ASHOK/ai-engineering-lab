"""Shared resilient async HTTP POST transport."""

import asyncio
import logging
import time
from types import TracebackType
from typing import Any

import httpx

from field_ops_bff.models import ApiError, PreparedHttpRequest

logger = logging.getLogger(__name__)
_RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})


class ResilientHttpTransport:
    """Async HTTP POST client with bounded retries on transient upstream failures."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        base_backoff_seconds: float = 0.2,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._max_retries = max_retries
        self._base_backoff_seconds = base_backoff_seconds
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
        )

    async def __aenter__(self) -> "ResilientHttpTransport":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close underlying httpx connection pool."""
        await self._client.aclose()

    async def post_json(self, prepared: PreparedHttpRequest) -> tuple[dict[str, Any], float]:
        """Send JSON POST and return ``(payload, latency_ms)``."""
        started = time.perf_counter()
        total_budget = self._max_retries + 1

        for attempt in range(1, total_budget + 1):
            should_retry, payload, error = await self._attempt_post(prepared)
            if payload is not None:
                return payload, round((time.perf_counter() - started) * 1000.0, 2)
            if not should_retry or attempt == total_budget:
                assert error is not None
                raise error
            await asyncio.sleep(self._base_backoff_seconds * (2 ** (attempt - 1)))

        raise AssertionError("Unreachable retry termination")

    async def _attempt_post(
        self,
        prepared: PreparedHttpRequest,
    ) -> tuple[bool, dict[str, Any] | None, ApiError | None]:
        try:
            resp = await self._client.post(
                prepared.url,
                headers=prepared.headers,
                json=prepared.json_body,
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            return True, None, ApiError(f"Upstream transport error: {exc}", status_code=504)

        if resp.status_code in _RETRYABLE_STATUS_CODES:
            return True, None, ApiError(f"Upstream HTTP {resp.status_code}", status_code=502)
        if resp.status_code >= 400:
            return False, None, ApiError(f"Upstream HTTP {resp.status_code}", status_code=502)

        try:
            data = resp.json()
        except ValueError as exc:
            return False, None, ApiError(f"Invalid upstream JSON: {exc}", status_code=502)
        if not isinstance(data, dict):
            return False, None, ApiError("Expected JSON object from upstream", status_code=502)
        return False, data, None
