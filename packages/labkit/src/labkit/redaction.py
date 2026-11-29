"""Regex PII redaction tuned for Indian and international field-ops text.

Ordered most-specific first so a token is claimed by the narrowest matching category
(e.g. an Aadhaar number is not reported as a generic long ID, and an email is not
mistaken for a UPI VPA).

This is a deterministic first line of defence before text leaves the trust boundary.
It is NOT a substitute for an NER-based DLP service in production: free-text names and
street addresses are not caught.
"""

import re
from dataclasses import dataclass, field
from typing import Final

# Email must run before UPI: both contain '@', but an email has a dotted domain.
_EMAIL: Final = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")

# UPI VPA: handle@psp, where the PSP handle has no dot (okhdfcbank, ybl, paytm, upi, ...).
_UPI: Final = re.compile(r"(?<![\w.@])[A-Za-z0-9][A-Za-z0-9._-]{1,255}@[A-Za-z]{2,64}(?![\w.@])")

# PAN: 5 letters, 4 digits, 1 letter; 4th letter encodes holder type (P, C, H, F, ...).
_PAN: Final = re.compile(r"\b[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z]\b")

# Aadhaar: 12 digits, first digit 2-9, optionally grouped 4-4-4 by space or hyphen.
_AADHAAR: Final = re.compile(r"(?<![\d-])[2-9]\d{3}([\s-]?)\d{4}\1\d{4}(?![\d-])")

# Card numbers: 13-19 digits, optionally grouped in 4s. Luhn-checked below to cut
# false positives on shipment / order numbers.
_CARD: Final = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")

# Indian mobile: optional +91 / 91 / 0 prefix, 10 digits starting 6-9 (5-5 grouping allowed).
_IN_MOBILE: Final = re.compile(r"(?<![\w+])(?:(?:\+|00)?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")

# Generic international / NANP phone numbers.
_INTL_PHONE: Final = re.compile(
    r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)"
)

# Any remaining long digit run (account numbers, IMEIs, ...).
_LONG_DIGITS: Final = re.compile(r"\b\d{12,19}\b")


def _luhn_ok(candidate: str) -> bool:
    digits = [int(c) for c in candidate if c.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    checksum = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


@dataclass(frozen=True)
class RedactionResult:
    """Redacted text plus per-category hit counts (useful for audit logs and metrics)."""

    text: str
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def changed(self) -> bool:
        return bool(self.counts)


def redact(text: str) -> RedactionResult:
    """Mask PII and report which categories were found."""
    counts: dict[str, int] = {}

    def _sub(pattern: re.Pattern[str], label: str, value: str, *, luhn: bool = False) -> str:
        def repl(m: re.Match[str]) -> str:
            if luhn and not _luhn_ok(m.group(0)):
                return m.group(0)
            counts[label] = counts.get(label, 0) + 1
            return f"[REDACTED_{label}]"

        return pattern.sub(repl, value)

    out = _sub(_EMAIL, "EMAIL", text)
    out = _sub(_UPI, "UPI", out)
    out = _sub(_PAN, "PAN", out)
    out = _sub(_CARD, "CARD", out, luhn=True)
    out = _sub(_AADHAAR, "AADHAAR", out)
    out = _sub(_IN_MOBILE, "PHONE", out)
    out = _sub(_INTL_PHONE, "PHONE", out)
    out = _sub(_LONG_DIGITS, "ID", out)
    return RedactionResult(text=out, counts=counts)


def redact_pii(text: str) -> tuple[str, bool]:
    """Backward-compatible wrapper returning ``(redacted_text, changed)``."""
    result = redact(text)
    return result.text, result.changed
