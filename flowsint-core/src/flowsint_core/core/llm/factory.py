import logging
import os
from typing import Optional

from .protocol import LLMProvider

logger = logging.getLogger(__name__)

_SUPPORTED_PROVIDERS = ("mistral", "openai", "openrouter", "ollama")

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OLLAMA_BASE_URL = "http://127.0.0.1:11434/v1"

_DEFAULT_API_KEY_ENV = {
    "mistral": "MISTRAL_API_KEY",
    "openai": "OPENAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}

# Providers that run locally and need no API key from the Vault.
_KEYLESS_PROVIDERS = frozenset({"ollama"})


def provider_needs_vault_key(provider: str) -> bool:
    """Return True when the provider authenticates with a Vault API key."""
    return provider not in _KEYLESS_PROVIDERS


def create_llm_provider(
    provider: Optional[str] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
) -> LLMProvider:
    provider = provider or os.environ.get("LLM_PROVIDER", "mistral")

    if provider not in _SUPPORTED_PROVIDERS:
        raise ValueError(
            f"Unknown LLM provider '{provider}'. "
            f"Supported: {', '.join(_SUPPORTED_PROVIDERS)}"
        )

    if provider == "ollama":
        from .providers.openai import OpenAIProvider

        local_model = (model or os.environ.get("LLM_MODEL") or "").strip()
        if not local_model:
            logger.warning("LLM_PROVIDER=ollama but LLM_MODEL is not set")
            raise ValueError("Set LLM_MODEL to an installed Ollama model")
        return OpenAIProvider(
            api_key=api_key or "ollama",
            model=local_model,
            base_url=os.environ.get("OLLAMA_BASE_URL") or OLLAMA_BASE_URL,
            trust_env=False,
        )

    if not api_key:
        env_var = _DEFAULT_API_KEY_ENV[provider]
        api_key = os.environ.get(env_var)
        if not api_key:
            raise ValueError(
                f"API key not configured. Set {env_var} environment variable "
                f"or pass api_key argument."
            )

    model_env = os.environ.get("LLM_MODEL")

    kwargs: dict = {"api_key": api_key}
    if model or model_env:
        kwargs["model"] = model or model_env

    if provider == "mistral":
        from .providers.mistral import MistralProvider

        return MistralProvider(**kwargs)

    if provider == "openai":
        from .providers.openai import OpenAIProvider

        return OpenAIProvider(**kwargs)

    if provider == "openrouter":
        from .providers.openai import OpenAIProvider

        kwargs.setdefault("model", "openai/gpt-4o-mini")
        return OpenAIProvider(base_url=OPENROUTER_BASE_URL, **kwargs)

    # Unreachable due to the check above, but satisfies type checkers
    raise ValueError(f"Unknown provider: {provider}")
