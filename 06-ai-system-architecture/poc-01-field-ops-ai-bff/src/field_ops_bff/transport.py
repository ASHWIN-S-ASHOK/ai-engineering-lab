"""BFF binding of the shared ``labkit.http.ResilientHttpTransport``.

Upstream provider error bodies can contain request echoes, quota details or account IDs.
The BFF logs the full detail server-side and returns only a generic message to mobile
clients (OWASP LLM02:2026 Sensitive Information Disclosure).
"""

import logging

from labkit.http import ResilientHttpTransport as _SharedTransport

from field_ops_bff.models import ApiError

logger = logging.getLogger(__name__)


def _upstream_transient(message: str, *, attempts: int, status_code: int | None = None) -> ApiError:
    logger.warning("upstream transient failure after %d attempt(s): %s", attempts, message)
    code = 504 if status_code is None else 502
    return ApiError("Upstream model provider unavailable; retry later.", status_code=code)


def _upstream_fatal(message: str, *, attempts: int = 1, status_code: int | None = None) -> ApiError:
    logger.error("upstream request rejected (status=%s): %s", status_code, message)
    return ApiError("Upstream model provider rejected the request.", status_code=502)


class ResilientHttpTransport(_SharedTransport):
    """Bounded-retry transport that maps upstream failures to sanitized ``ApiError``s."""

    retryable_error = staticmethod(_upstream_transient)
    non_retryable_error = staticmethod(_upstream_fatal)

    def __init__(self, *, base_backoff_seconds: float = 0.2, **kwargs: object) -> None:
        super().__init__(base_backoff_seconds=base_backoff_seconds, **kwargs)  # type: ignore[arg-type]
