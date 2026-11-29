"""SSE / NDJSON framing parsers and a streaming extension of the shared labkit transport."""

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx
from labkit.http import RETRYABLE_STATUS_CODES
from labkit.http import ResilientHttpTransport as _SharedTransport

from structured_stream_lab.models import (
    NonRetryableStreamError,
    PreparedHttpRequest,
    RetryableStreamError,
    StreamFraming,
)

logger = logging.getLogger(__name__)


async def iter_sse_json(lines: AsyncIterator[str]) -> AsyncIterator[dict[str, Any]]:
    """Parse Server-Sent Events (SSE) ``data:`` lines into JSON dictionaries."""
    data_buffer: list[str] = []

    async for raw_line in lines:
        line = raw_line.rstrip("\r")
        if line == "":
            if data_buffer:
                payload = _decode_sse_buffer("\n".join(data_buffer))
                data_buffer.clear()
                if payload is not None:
                    yield payload
            continue

        if line.startswith(":"):
            continue
        if line.startswith("data:"):
            data_buffer.append(line[5:].lstrip())

    if data_buffer:
        payload = _decode_sse_buffer("\n".join(data_buffer))
        if payload is not None:
            yield payload


async def iter_ndjson(lines: AsyncIterator[str]) -> AsyncIterator[dict[str, Any]]:
    """Parse Newline-Delimited JSON (NDJSON) lines into JSON dictionaries."""
    async for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        yield _parse_json_dict(stripped, source="NDJSON")


def _decode_sse_buffer(raw_data: str) -> dict[str, Any] | None:
    stripped = raw_data.strip()
    if not stripped or stripped == "[DONE]":
        return None
    return _parse_json_dict(stripped, source="SSE")


def _parse_json_dict(text: str, *, source: str) -> dict[str, Any]:
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise NonRetryableStreamError(f"Malformed {source} JSON chunk: {exc}") from exc
    if not isinstance(parsed, dict):
        raise NonRetryableStreamError(
            f"Expected JSON object in {source} chunk, got {type(parsed).__name__}."
        )
    return parsed


class ResilientHttpTransport(_SharedTransport):
    """Shared retried JSON POST (``labkit``) plus single-shot SSE/NDJSON streaming."""

    retryable_error = RetryableStreamError
    non_retryable_error = NonRetryableStreamError

    async def stream_events(
        self,
        prepared: PreparedHttpRequest,
        *,
        framing: StreamFraming,
    ) -> AsyncIterator[dict[str, Any]]:
        """Open a streaming POST request and yield decoded SSE or NDJSON objects."""
        try:
            async with self.client.stream(
                "POST",
                prepared.url,
                headers=prepared.headers,
                json=prepared.json_body,
            ) as response:
                if response.status_code in RETRYABLE_STATUS_CODES:
                    body = (await response.aread()).decode("utf-8", errors="replace")[:240]
                    raise RetryableStreamError(
                        f"HTTP {response.status_code} from {prepared.url}: {body}",
                        attempts=1,
                        status_code=response.status_code,
                    )
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", errors="replace")[:240]
                    raise NonRetryableStreamError(
                        f"HTTP {response.status_code} from {prepared.url}: {body}",
                        attempts=1,
                        status_code=response.status_code,
                    )

                parser = iter_sse_json if framing == "sse" else iter_ndjson
                async for event in parser(response.aiter_lines()):
                    yield event
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise RetryableStreamError(
                f"Streaming transport error calling {prepared.url}: {exc}",
                attempts=1,
            ) from exc
