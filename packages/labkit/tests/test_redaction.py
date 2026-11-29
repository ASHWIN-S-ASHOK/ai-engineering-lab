"""PII redaction: Indian identifiers, UPI, cards (Luhn), phones, and false-positive guards."""

import pytest

from labkit.redaction import redact, redact_pii


@pytest.mark.parametrize(
    ("raw", "secret", "label"),
    [
        ("Mail ashwin.ops@example.co.in today", "ashwin.ops@example.co.in", "EMAIL"),
        ("Pay to driver.42@okhdfcbank now", "driver.42@okhdfcbank", "UPI"),
        ("UPI 9876543210@ybl received", "9876543210@ybl", "UPI"),
        ("PAN ABCPE1234F on file", "ABCPE1234F", "PAN"),
        ("Aadhaar 2345 6789 0123 verified", "2345 6789 0123", "AADHAAR"),
        ("Aadhaar 234567890123 verified", "234567890123", "AADHAAR"),
        ("Call +91 98765 43210 on arrival", "98765 43210", "PHONE"),
        ("Call 09876543210 on arrival", "09876543210", "PHONE"),
        ("Call 9876543210 on arrival", "9876543210", "PHONE"),
        ("US desk +1 415-555-0199", "415-555-0199", "PHONE"),
        ("Card 4111 1111 1111 1111 declined", "4111 1111 1111 1111", "CARD"),
    ],
)
def test_detects_each_category(raw: str, secret: str, label: str) -> None:
    result = redact(raw)
    assert secret not in result.text
    assert f"[REDACTED_{label}]" in result.text
    assert result.counts.get(label, 0) >= 1


def test_email_is_not_double_counted_as_upi() -> None:
    result = redact("ops@example.com")
    assert result.counts == {"EMAIL": 1}


def test_non_luhn_long_number_is_generic_id_not_card() -> None:
    # 16 digits, fails Luhn, first digit 1 so not Aadhaar -> generic ID.
    result = redact("Ref 1234567812345678")
    assert "CARD" not in result.counts
    assert result.counts.get("ID") == 1


@pytest.mark.parametrize(
    "clean",
    [
        "Shipment SHP-1042 delayed 18 hours at BLR-01.",
        "Order 4500 units of SKU-4812-X, invoice INV-2026-0042.",
        "Temperature 23.5C, pallet 12 of 40, ETA 14:30 IST.",
    ],
)
def test_clean_operational_text_is_untouched(clean: str) -> None:
    masked, changed = redact_pii(clean)
    assert changed is False
    assert masked == clean
