"""Lab-specific binding of the shared ``labkit.http.ResilientHttpTransport``.

The retry/backoff/classification logic lives once in ``packages/labkit``; this module only
maps transient and deterministic failures onto this lab's own exception hierarchy.
"""

from labkit.http import ResilientHttpTransport as _SharedTransport

from embeddings_lab.models import NonRetryableEmbeddingError, RetryableEmbeddingError


class ResilientHttpTransport(_SharedTransport):
    """Bounded-retry JSON POST transport mapped onto this lab's error types."""

    retryable_error = RetryableEmbeddingError
    non_retryable_error = NonRetryableEmbeddingError
