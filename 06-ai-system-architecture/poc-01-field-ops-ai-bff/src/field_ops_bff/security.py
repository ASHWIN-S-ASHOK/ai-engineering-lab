"""PII redaction and correlation-ID utilities for BFF security boundaries."""

import re
import uuid

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}\b")
_LONG_DIGITS_RE = re.compile(r"\b\d{12,19}\b")


def redact_pii(text: str) -> tuple[str, bool]:
    """Mask common PII patterns (emails, phone numbers, 12-19 digit IDs) before cloud calls."""
    redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    redacted = _PHONE_RE.sub("[REDACTED_PHONE]", redacted)
    redacted = _LONG_DIGITS_RE.sub("[REDACTED_ID]", redacted)
    return redacted, (redacted != text)


def normalize_correlation_id(header_value: str | None) -> str:
    """Return a clean client correlation ID or generate a new trace identifier."""
    cleaned = (header_value or "").strip()
    return cleaned[:64] if cleaned else f"req-{uuid.uuid4().hex[:12]}"
