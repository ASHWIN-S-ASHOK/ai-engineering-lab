"""pytest plugin (auto-registered via the ``pytest11`` entry point) for hermetic lab tests.

``pydantic-settings`` reads process environment variables *in addition to* explicit
constructor kwargs, and ``_env_file=None`` only disables the ``.env`` file. A developer
shell (or CI runner) exporting ``ANTHROPIC_BASE_URL`` or ``OPENAI_API_KEY`` would therefore
silently change test outcomes. This plugin removes every variable a lab's settings could
read before each test.
"""

import os
from collections.abc import Iterator

import pytest

SCRUBBED_PREFIXES: tuple[str, ...] = (
    "GEMINI_",
    "GOOGLE_API_KEY",
    "OPENAI_",
    "ANTHROPIC_",
    "OLLAMA_",
    "LLM_",
    "EMBEDDING_",
    "HTTP_TIMEOUT",
    "HTTP_MAX_RETRIES",
    "AGENT_",
    "ROUTER_",
    "MAX_REFUND",
    "CONTEXT_LIMIT",
    "RRF_",
    "SQLITE_",
    "BFF_",
    "AUTH_",
    "OTEL_",
)


def scrubbed_keys(environ: dict[str, str] | os._Environ[str]) -> list[str]:
    """Return env var names the plugin would remove (case-insensitive prefix match)."""
    return [k for k in environ if k.upper().startswith(SCRUBBED_PREFIXES)]


@pytest.fixture(autouse=True)
def _labkit_hermetic_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for key in scrubbed_keys(os.environ):
        monkeypatch.delenv(key, raising=False)
    yield
