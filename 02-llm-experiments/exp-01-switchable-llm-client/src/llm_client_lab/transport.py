"""Lab-specific binding of the shared ``labkit.http.ResilientHttpTransport``.

The retry/backoff/classification logic lives once in ``packages/labkit``; this module only
maps transient and deterministic failures onto this lab's own exception hierarchy.
"""

from labkit.http import ResilientHttpTransport as _SharedTransport

from llm_client_lab.models import NonRetryableLLMError, RetryableLLMError


class ResilientHttpTransport(_SharedTransport):
    """Bounded-retry JSON POST transport mapped onto this lab's error types."""

    retryable_error = RetryableLLMError
    non_retryable_error = NonRetryableLLMError
