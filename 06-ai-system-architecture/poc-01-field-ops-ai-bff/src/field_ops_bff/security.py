"""PII redaction and correlation-ID utilities for BFF security boundaries."""

import re
import uuid

from labkit.redaction import RedactionResult, redact, redact_pii

__all__ = ["RedactionResult", "normalize_correlation_id", "redact", "redact_pii"]

# Correlation IDs are echoed into logs and response headers: restrict the charset so a
# client cannot inject newlines (log forging) or header-splitting sequences.
_CID_ALLOWED = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


def normalize_correlation_id(header_value: str | None) -> str:
    """Return a safe client correlation ID, or generate one if absent or malformed."""
    cleaned = (header_value or "").strip()
    if _CID_ALLOWED.fullmatch(cleaned):
        return cleaned
    return f"req-{uuid.uuid4().hex[:12]}"
