"""Typed configuration for the Capstone Field Ops AI BFF."""

from labkit.models import (
    ANTHROPIC_API_VERSION,
    ANTHROPIC_BASE_URL,
    ANTHROPIC_MODEL,
    GEMINI_BASE_URL,
    GEMINI_EMBED_MODEL,
    GEMINI_MODEL,
    OLLAMA_BASE_URL,
    OLLAMA_EMBED_MODEL,
    OLLAMA_MODEL,
    OPENAI_BASE_URL,
    OPENAI_EMBED_MODEL,
    OPENAI_MODEL,
)
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from field_ops_bff.models import (
    ApiError,
    EmbedProviderName,
    LlmProviderName,
    ProviderRuntimeConfig,
)

_REQUIRES_KEY: dict[str, bool] = {
    "gemini": True,
    "openai": True,
    "anthropic": True,
    "ollama": False,
}


class AppSettings(BaseSettings):
    """Validated BFF runtime settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: LlmProviderName = "gemini"
    embedding_provider: EmbedProviderName = "gemini"

    gemini_api_key: SecretStr | None = None
    gemini_model: str = GEMINI_MODEL
    gemini_embed_model: str = GEMINI_EMBED_MODEL
    gemini_base_url: str = GEMINI_BASE_URL

    openai_api_key: SecretStr | None = None
    openai_model: str = OPENAI_MODEL
    openai_embed_model: str = OPENAI_EMBED_MODEL
    openai_base_url: str = OPENAI_BASE_URL

    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = ANTHROPIC_MODEL
    anthropic_base_url: str = ANTHROPIC_BASE_URL
    anthropic_version: str = ANTHROPIC_API_VERSION

    ollama_model: str = OLLAMA_MODEL
    ollama_embed_model: str = OLLAMA_EMBED_MODEL
    ollama_base_url: str = OLLAMA_BASE_URL

    sqlite_db_path: str = ":memory:"
    rrf_k: int = Field(default=60, ge=1, le=500)
    agent_max_steps: int = Field(default=5, ge=1, le=12)
    max_refund_usd: float = Field(default=500.0, gt=0.0, le=10000.0)
    http_timeout_seconds: float = Field(default=30.0, gt=0.0, le=120.0)
    http_max_retries: int = Field(default=2, ge=0, le=5)

    # --- Observability -----------------------------------------------------------------
    otel_traces_exporter: str = Field(default="none", pattern=r"^(none|console|otlp)$")
    otel_service_name: str = "field-ops-bff"

    # --- AuthN/Z (ADR-0005) -------------------------------------------------------------
    # HS256 shared secret for the offline POC. Production: RS256/ES256 via IdP JWKS.
    auth_jwt_secret: SecretStr | None = None
    auth_jwt_algorithm: str = Field(default="HS256", pattern=r"^(HS256|HS384|HS512)$")
    auth_issuer: str = "field-ops-idp"
    auth_audience: str = "field-ops-bff"
    auth_clock_skew_seconds: int = Field(default=30, ge=0, le=300)

    def require_auth_secret(self) -> str:
        """Return the signing secret or fail closed if it is missing or weak."""
        secret = self.auth_jwt_secret.get_secret_value() if self.auth_jwt_secret else ""
        if len(secret) < 32:
            raise ApiError(
                "AUTH_JWT_SECRET must be set (>= 32 chars); the BFF refuses to run open.",
                status_code=503,
            )
        return secret

    def resolve_llm(
        self,
        provider: LlmProviderName | None = None,
        *,
        require_credentials: bool = True,
    ) -> tuple[ProviderRuntimeConfig, SecretStr | None]:
        """Resolve LLM provider config and optional secret key."""
        selected = provider or self.llm_provider
        return self._resolve(
            selected=selected,
            model=getattr(self, f"{selected}_model"),
            require_credentials=require_credentials,
        )

    def resolve_embedder(
        self,
        provider: str | None = None,
        *,
        require_credentials: bool = True,
    ) -> tuple[ProviderRuntimeConfig, SecretStr | None]:
        """Resolve embedding provider config and optional secret key."""
        selected = provider or self.embedding_provider
        if selected not in {"gemini", "openai", "ollama"}:
            raise ApiError(
                f"Unsupported embedding provider '{selected}'. Use gemini, openai, or ollama.",
                status_code=400,
            )
        return self._resolve(
            selected=selected,
            model=getattr(self, f"{selected}_embed_model"),
            require_credentials=require_credentials,
        )

    def _resolve(
        self,
        *,
        selected: str,
        model: str,
        require_credentials: bool,
    ) -> tuple[ProviderRuntimeConfig, SecretStr | None]:
        base_url: str = getattr(self, f"{selected}_base_url").rstrip("/")
        api_key: SecretStr | None = getattr(self, f"{selected}_api_key", None)
        has_key = api_key is not None and bool(api_key.get_secret_value().strip())
        if require_credentials and _REQUIRES_KEY[selected] and not has_key:
            raise ApiError(
                f"Provider '{selected}' requires {selected.upper()}_API_KEY.",
                status_code=503,
            )
        runtime = ProviderRuntimeConfig(
            provider=selected,
            model=model,
            base_url=base_url,
            has_api_key=has_key,
            anthropic_version=self.anthropic_version,
        )
        return runtime, (api_key if has_key else None)
