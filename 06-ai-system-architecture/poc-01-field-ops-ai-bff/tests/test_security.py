"""PII redaction wiring and correlation-ID hardening at the BFF boundary."""

from field_ops_bff.security import normalize_correlation_id, redact, redact_pii


def test_redact_pii_masks_emails_phones_and_long_ids() -> None:
    raw = "Contact ashwin.ops@example.com or +1 415-555-0199 ref 1234567812345678."
    masked, changed = redact_pii(raw)

    assert changed is True
    assert "ashwin.ops@example.com" not in masked
    assert "415-555-0199" not in masked
    assert "1234567812345678" not in masked
    assert "[REDACTED_EMAIL]" in masked
    assert "[REDACTED_PHONE]" in masked
    assert "[REDACTED_ID]" in masked


def test_indian_identifiers_are_masked() -> None:
    result = redact("Driver UPI ravi@ybl, PAN ABCPE1234F, mobile +91 98765 43210")
    assert result.counts == {"UPI": 1, "PAN": 1, "PHONE": 1}


def test_redact_pii_leaves_clean_text_unchanged() -> None:
    clean = "Shipment SHP-1042 delayed 18 hours at BLR-01."
    masked, changed = redact_pii(clean)
    assert changed is False
    assert masked == clean


def test_normalize_correlation_id() -> None:
    assert normalize_correlation_id("  mobile-req-42  ") == "mobile-req-42"
    assert normalize_correlation_id(None).startswith("req-")


def test_correlation_id_rejects_log_injection() -> None:
    hostile = "abc\r\nX-Admin: true"
    cid = normalize_correlation_id(hostile)
    assert cid.startswith("req-")
    assert "\n" not in cid
