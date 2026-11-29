"""ResilientHttpTransport retry classification and pluggable error types."""

from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest

from labkit.http import NonRetryableApiError, ResilientHttpTransport, RetryableApiError


@dataclass(frozen=True)
class _Req:
    url: str = "https://api.example.test/v1/x"
    headers: dict[str, str] = field(default_factory=dict)
    json_body: dict[str, Any] = field(default_factory=lambda: {"q": 1})


def _transport(*responses: httpx.Response | Exception) -> tuple[httpx.MockTransport, list[int]]:
    calls: list[int] = []
    queue = list(responses)

    def handler(_: httpx.Request) -> httpx.Response:
        calls.append(1)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return httpx.MockTransport(handler), calls


async def test_retries_429_then_succeeds() -> None:
    mock, calls = _transport(httpx.Response(429), httpx.Response(200, json={"ok": True}))
    async with ResilientHttpTransport(transport=mock, base_backoff_seconds=0) as t:
        payload, latency_ms, attempts = await t.post_json(_Req())
    assert payload == {"ok": True}
    assert attempts == 2
    assert latency_ms >= 0
    assert len(calls) == 2


async def test_timeout_is_retried_until_budget_exhausted() -> None:
    mock, calls = _transport(*[httpx.ReadTimeout("slow")] * 3)
    async with ResilientHttpTransport(transport=mock, max_retries=2, base_backoff_seconds=0) as t:
        with pytest.raises(RetryableApiError) as info:
            await t.post_json(_Req())
    assert info.value.attempts == 3
    assert len(calls) == 3


async def test_4xx_is_not_retried() -> None:
    mock, calls = _transport(httpx.Response(401, text="bad key"))
    async with ResilientHttpTransport(transport=mock, base_backoff_seconds=0) as t:
        with pytest.raises(NonRetryableApiError) as info:
            await t.post_json(_Req())
    assert info.value.status_code == 401
    assert len(calls) == 1


async def test_non_object_json_is_rejected() -> None:
    mock, _ = _transport(httpx.Response(200, json=[1, 2]))
    async with ResilientHttpTransport(transport=mock) as t:
        with pytest.raises(NonRetryableApiError, match="Expected JSON object"):
            await t.post_json(_Req())


class _LabRetryable(Exception):
    def __init__(self, message: str, *, attempts: int, status_code: int | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts


class _LabTransport(ResilientHttpTransport):
    retryable_error = _LabRetryable


async def test_subclass_plugs_in_lab_specific_errors() -> None:
    mock, _ = _transport(httpx.Response(503))
    async with _LabTransport(transport=mock, max_retries=0) as t:
        with pytest.raises(_LabRetryable):
            await t.post_json(_Req())
