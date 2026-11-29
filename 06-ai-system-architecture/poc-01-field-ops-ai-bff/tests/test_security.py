"""Unit tests for PII redaction and correlation ID normalization."""

from field_ops_bff.security import normalize_correlation_id, redact_pii


def test_redact_pii_masks_emails_phones_and_long_ids() -> None:
    raw = "Contact ashwin.ops@example.com or +1 415-555-0199 ref 4111222233334444."
    masked, changed = redact_pii(raw)

    assert changed is True
    assert "ashwin.ops@example.com" not in masked
    assert "415-555-0199" not in masked
    assert "4111222233334444" not in masked
    assert "[REDACTED_EMAIL]" in masked
    assert "[REDACTED_PHONE]" in masked
    assert "[REDACTED_ID]" in masked


def test_redact_pii_leaves_clean_text_unchanged() -> None:
    clean = "Shipment SHP-1042 delayed 18 hours at BLR-01."
    masked, changed = redact_pii(clean)
    assert changed is False
    assert masked == clean


def test_normalize_correlation_id() -> None:
    assert normalize_correlation_id("  mobile-req-42  ") == "mobile-req-42"
    generated = normalize_correlation_id(None)
    assert generated.startswith("req-")
