"""Typed environment configuration for context budgeting and provider comparisons."""

from labkit.models import (
    ANTHROPIC_API_VERSION,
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

from context_compare_lab.models import NonRetryableApiError, ProviderName, ProviderRuntimeConfig

_PROVIDER_REQUIRES_KEY: dict[ProviderName, bool] = {
    "gemini": True,
    "openai": True,
    "anthropic": True,
    "ollama": False,
}


class AppSettings(BaseSettings):
    """Validated runtime settings loaded from environment variables or .env."""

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
    anthropic_version: str = ANTHROPIC_API_VERSION

    ollama_model: str = OLLAMA_MODEL
    ollama_base_url: str = OLLAMA_BASE_URL
    ollama_num_ctx: int = Field(default=4096, ge=512, le=131072)

    context_limit_tokens: int = Field(default=4096, ge=256, le=1048576)
    http_timeout_seconds: float = Field(default=30.0, gt=0.0, le=120.0)
    http_max_retries: int = Field(default=2, ge=0, le=5)

    def resolve_provider(
        self,
        provider: ProviderName | None = None,
        *,
        require_credentials: bool = True,
    ) -> tuple[ProviderRuntimeConfig, SecretStr | None]:
        """Resolve normalized runtime metadata and optional secret for a provider."""
        selected: ProviderName = provider or self.llm_provider
        model: str = getattr(self, f"{selected}_model")
        base_url: str = getattr(self, f"{selected}_base_url").rstrip("/")
        api_key: SecretStr | None = getattr(self, f"{selected}_api_key", None)

        has_key = api_key is not None and bool(api_key.get_secret_value().strip())
        if require_credentials and _PROVIDER_REQUIRES_KEY[selected] and not has_key:
            raise NonRetryableApiError(
                f"Provider '{selected}' requires {selected.upper()}_API_KEY."
            )

        runtime = ProviderRuntimeConfig(
            provider=selected,
            model=model,
            base_url=base_url,
            has_api_key=has_key,
            anthropic_version=self.anthropic_version,
            ollama_num_ctx=self.ollama_num_ctx,
        )
        return runtime, (api_key if has_key else None)
