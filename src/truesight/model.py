from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

from pydantic import SecretStr
from pydantic_ai import ModelSettings
from pydantic_ai.exceptions import UserError
from pydantic_ai.models import Model, infer_model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers import Provider, infer_provider_class
from pydantic_ai.providers.deepseek import DeepSeekProvider
from pydantic_ai.providers.openai import OpenAIProvider

from truesight.settings import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT_SECONDS,
    MODEL_EXAMPLE,
    ConfigError,
    LLMSettings,
    load,
)

DEEPSEEK_HOST = "api.deepseek.com"
EXTRAS = {"bedrock", "groq", "mistral", "cohere"}


def model_from_env(settings: LLMSettings | None = None) -> Model:
    settings = settings or load(LLMSettings)
    model_settings = ModelSettings(
        timeout=settings.timeout_seconds, max_retries=settings.max_retries
    )
    if settings.base_url is not None:
        return _compatible(settings, model_settings)
    return model_from_name(settings.model, settings.api_key, model_settings)


def model_from_name(
    name: str,
    api_key: SecretStr | str | None = None,
    model_settings: ModelSettings | None = None,
) -> Model:
    key = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
    try:
        model = infer_model(name, provider_factory=_provider_factory(key))
    except ImportError as exc:
        raise ConfigError(_install_hint(name, exc)) from exc
    except UserError as exc:
        reason = str(exc).rstrip(".")
        raise ConfigError(
            f"model {name!r}: {reason}. Use provider:model, e.g. {MODEL_EXAMPLE}, or set "
            "TRUESIGHT_LLM_BASE_URL for an OpenAI-compatible endpoint"
        ) from exc
    model._settings = model_settings or default_model_settings()
    return model


def default_model_settings() -> ModelSettings:
    return ModelSettings(timeout=DEFAULT_TIMEOUT_SECONDS, max_retries=DEFAULT_MAX_RETRIES)


def describe_model(model: Model) -> str:
    return f"{model.system}:{model.model_name}"


def _compatible(settings: LLMSettings, model_settings: ModelSettings) -> Model:
    base_url = str(settings.base_url).rstrip("/")
    key = settings.api_key.get_secret_value() if settings.api_key else None
    try:
        provider = (
            DeepSeekProvider(api_key=key, base_url=base_url)
            if urlparse(base_url).hostname == DEEPSEEK_HOST
            else OpenAIProvider(api_key=key, base_url=base_url)
        )
    except UserError as exc:
        raise ConfigError(
            f"TRUESIGHT_LLM_BASE_URL is set but no API key was found: {exc}. "
            "Set TRUESIGHT_LLM_API_KEY"
        ) from exc
    return OpenAIChatModel(settings.model, provider=provider, settings=model_settings)


def _provider_factory(api_key: str | None) -> Callable[[str], Provider[Any]]:
    def factory(provider_name: str) -> Provider[Any]:
        try:
            cls = infer_provider_class(provider_name)
        except ValueError as exc:
            raise UserError(f"unknown provider {provider_name!r}") from exc
        if api_key is None:
            return _create(cls, provider_name)
        try:
            return cls(api_key=api_key)  # type: ignore[call-arg]
        except TypeError as exc:
            raise ConfigError(
                f"provider {provider_name!r} does not take an API key; unset "
                "TRUESIGHT_LLM_API_KEY and use the provider's own credentials"
            ) from exc

    return factory


def _create(cls: type[Provider[Any]], provider_name: str) -> Provider[Any]:
    try:
        return cls()
    except UserError as exc:
        raise ConfigError(
            f"provider {provider_name!r} has no credentials: {exc} (or set TRUESIGHT_LLM_API_KEY)"
        ) from exc


def _install_hint(name: str, exc: ImportError) -> str:
    provider = name.split(":", 1)[0]
    if provider in EXTRAS:
        return (
            f"model {name!r} needs an optional dependency: "
            f"pip install 'truesight-agent[{provider}]'"
        )
    return f"model {name!r} needs a package that is not installed: {exc}"
