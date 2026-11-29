"""Typed environment configuration supporting switchable LLM providers."""

from labkit.models import (
    ANTHROPIC_BASE_URL,
    ANTHROPIC_MODEL,
    GEMINI_BASE_URL,
    GEMINI_MODEL,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
    OPENAI_BASE_URL,
    OPENAI_MODEL,
)
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from async_api_lab.models import ProviderName, ResolvedProviderConfig

# Maps each provider name to the corresponding settings attribute suffix.
_PROVIDER_CREDENTIAL_REQUIRED: dict[ProviderName, bool] = {
    "gemini": True,
    "openai": True,
    "anthropic": True,
    "ollama": False,
}


class AppSettings(BaseSettings):
    """Validated runtime settings loaded from environment variables or a local .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: ProviderName = "gemini"

    gemini_api_key: SecretStr | None = None
    gemini_model: str = GEMINI_MODEL
    gemini_base_url: str = GEMINI_BASE_URL

    openai_api_key: SecretStr | None = None
    openai_model: str = OPENAI_MODEL
    openai_base_url: str = OPENAI_BASE_URL

    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = ANTHROPIC_MODEL
    anthropic_base_url: str = ANTHROPIC_BASE_URL

    ollama_model: str = OLLAMA_MODEL
    ollama_base_url: str = OLLAMA_BASE_URL

    http_timeout_seconds: float = Field(default=10.0, gt=0.0, le=120.0)
    http_max_retries: int = Field(default=2, ge=0, le=5)

    def resolve_provider(
        self,
        provider: ProviderName | None = None,
        *,
        require_credentials: bool = True,
    ) -> tuple[ResolvedProviderConfig, SecretStr | None]:
        """Return normalized config and optional secret for the selected provider.

        Args:
            provider: Optional override; defaults to ``self.llm_provider``.
            require_credentials: When True, fail fast if a cloud provider lacks an API key.
        """
        selected: ProviderName = provider or self.llm_provider
        model: str = getattr(self, f"{selected}_model")
        base_url: str = getattr(self, f"{selected}_base_url").rstrip("/")
        api_key: SecretStr | None = getattr(self, f"{selected}_api_key", None)

        has_key = api_key is not None and bool(api_key.get_secret_value().strip())
        if require_credentials and _PROVIDER_CREDENTIAL_REQUIRED[selected] and not has_key:
            raise ValueError(
                f"Provider '{selected}' requires an API key ({selected.upper()}_API_KEY)."
            )

        resolved = ResolvedProviderConfig(
            provider=selected,
            model=model,
            base_url=base_url,
            has_api_key=has_key,
        )
        return resolved, (api_key if has_key else None)
