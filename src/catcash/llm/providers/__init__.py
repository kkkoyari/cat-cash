"""Справочник провайдеров (specs/llm-fallback.md, раздел 2)."""

from catcash.llm.providers.base import Provider, ProviderSpec

PROVIDERS: dict[str, ProviderSpec] = {
    spec.name: spec
    for spec in (
        ProviderSpec("gemini", "gemini", "gemini_api_key", supports_audio=True),
        ProviderSpec("groq", "openai_compat", "groq_api_key", "https://api.groq.com/openai/v1"),
        ProviderSpec("cerebras", "openai_compat", "cerebras_api_key", "https://api.cerebras.ai/v1"),
        ProviderSpec("mistral", "openai_compat", "mistral_api_key", "https://api.mistral.ai/v1"),
        ProviderSpec(
            "openrouter", "openai_compat", "openrouter_api_key", "https://openrouter.ai/api/v1"
        ),
        # DeepSeek не поддерживает json_schema — схема идёт в промпт.
        ProviderSpec(
            "deepseek",
            "openai_compat",
            "deepseek_api_key",
            "https://api.deepseek.com",
            json_mode="json_object",
        ),
    )
}


def create_provider(spec: ProviderSpec, api_key: str) -> Provider:
    if spec.kind == "gemini":
        from catcash.llm.providers.gemini import GeminiProvider

        return GeminiProvider(spec, api_key)
    from catcash.llm.providers.openai_compat import OpenAICompatProvider

    return OpenAICompatProvider(spec, api_key)
