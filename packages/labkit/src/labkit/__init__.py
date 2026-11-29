"""Shared plumbing reused by every lab in this repository.

Modules:
    http       -- ``ResilientHttpTransport``: bounded-retry async JSON POST with latency telemetry.
    models     -- single source of truth for default model IDs and provider base URLs.
    redaction  -- PII masking (email, India-specific IDs, UPI, phone, card numbers).
    testing    -- pytest plugin (auto-loaded) that scrubs provider env vars for hermetic tests.
"""

__all__ = ["http", "models", "redaction", "testing"]
