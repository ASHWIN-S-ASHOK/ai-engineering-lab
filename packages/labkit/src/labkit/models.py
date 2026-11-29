"""Single source of truth for provider defaults.

Every lab's ``AppSettings`` reads its defaults from here, so bumping a model is a one-line
change instead of a grep across nine projects. Values can always be overridden per lab via
environment variables (``GEMINI_MODEL``, ``OPENAI_MODEL``, ...).

Model IDs last verified: 2026-11-29. Before trusting a default, confirm against the
provider's ``/models`` listing endpoint: providers retire IDs on their own schedule.
"""

from typing import Final, Literal

ProviderName = Literal["gemini", "openai", "anthropic", "ollama"]

PROVIDERS: Final[tuple[ProviderName, ...]] = ("gemini", "openai", "anthropic", "ollama")

DEFAULT_CHAT_MODELS: Final[dict[ProviderName, str]] = {
    "gemini": "gemini-3.5-flash",
    "openai": "gpt-5.4-mini",
    "anthropic": "claude-haiku-5-5",
    "ollama": "llama3.1",
}

DEFAULT_EMBED_MODELS: Final[dict[ProviderName, str]] = {
    "gemini": "gemini-embedding-001",
    "openai": "text-embedding-3-small",
    "ollama": "nomic-embed-text",
}

DEFAULT_BASE_URLS: Final[dict[ProviderName, str]] = {
    "gemini": "https://generativelanguage.googleapis.com",
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "ollama": "http://localhost:11434",
}

ANTHROPIC_API_VERSION: Final[str] = "2023-06-01"

REQUIRES_API_KEY: Final[dict[ProviderName, bool]] = {
    "gemini": True,
    "openai": True,
    "anthropic": True,
    "ollama": False,
}

# Convenience aliases used as pydantic field defaults.
GEMINI_MODEL: Final[str] = DEFAULT_CHAT_MODELS["gemini"]
OPENAI_MODEL: Final[str] = DEFAULT_CHAT_MODELS["openai"]
ANTHROPIC_MODEL: Final[str] = DEFAULT_CHAT_MODELS["anthropic"]
OLLAMA_MODEL: Final[str] = DEFAULT_CHAT_MODELS["ollama"]

GEMINI_EMBED_MODEL: Final[str] = DEFAULT_EMBED_MODELS["gemini"]
OPENAI_EMBED_MODEL: Final[str] = DEFAULT_EMBED_MODELS["openai"]
OLLAMA_EMBED_MODEL: Final[str] = DEFAULT_EMBED_MODELS["ollama"]

GEMINI_BASE_URL: Final[str] = DEFAULT_BASE_URLS["gemini"]
OPENAI_BASE_URL: Final[str] = DEFAULT_BASE_URLS["openai"]
ANTHROPIC_BASE_URL: Final[str] = DEFAULT_BASE_URLS["anthropic"]
OLLAMA_BASE_URL: Final[str] = DEFAULT_BASE_URLS["ollama"]
