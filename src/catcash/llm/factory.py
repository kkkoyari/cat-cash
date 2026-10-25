"""Сборка LLM-роутера из настроек (specs/llm-fallback.md, раздел 3)."""

from catcash.config import Settings
from catcash.llm.health import HealthTracker
from catcash.llm.providers import PROVIDERS, create_provider
from catcash.llm.providers.base import Provider
from catcash.llm.router import Link, LLMRouter, RouterConfig, parse_chain
from catcash.llm.telemetry import TelemetrySink


def router_config(settings: Settings) -> RouterConfig:
    fast = parse_chain(settings.llm_chain_fast)
    questions = parse_chain(settings.llm_chain_questions)
    if not fast:  # обратная совместимость: прежние GEMINI_MODEL*
        fast = [Link("gemini", settings.gemini_model)]
        fallback = settings.gemini_model_fallback
        if fallback and fallback != settings.gemini_model:
            fast.append(Link("gemini", fallback))
        if not questions:
            questions = [Link("gemini", settings.gemini_model_questions), *fast[1:]]
    transcribe = parse_chain(settings.llm_transcribe)
    links = [*fast, *parse_chain(settings.llm_chain_smart), *questions, *transcribe]
    links += parse_chain(settings.llm_shadow_chain)
    unknown = sorted({link.provider for link in links} - set(PROVIDERS))
    if unknown:
        raise ValueError(f"неизвестные LLM-провайдеры: {', '.join(unknown)}")
    return RouterConfig(
        fast=fast,
        smart=parse_chain(settings.llm_chain_smart),
        questions=questions,
        transcribe=transcribe[0] if transcribe else None,
        shadow=parse_chain(settings.llm_shadow_chain),
        shadow_sample_pct=settings.llm_shadow_sample_pct,
        timeout_seconds=settings.llm_timeout_seconds,
        max_attempts=settings.llm_max_attempts,
        call_budget_seconds=settings.llm_call_budget_seconds,
        max_concurrency=settings.llm_max_concurrency,
    )


def create_providers(settings: Settings) -> dict[str, Provider]:
    """Провайдеры, у которых в .env есть ключ; без ключа звенья роутер пропустит."""
    providers: dict[str, Provider] = {}
    for name, spec in PROVIDERS.items():
        key = getattr(settings, spec.api_key_env).get_secret_value()
        if key:
            providers[name] = create_provider(spec, key)
    return providers


def build_router(settings: Settings, sink: TelemetrySink | None = None) -> LLMRouter:
    return LLMRouter(
        router_config(settings),
        create_providers(settings),
        HealthTracker(
            rate_limit_cooldown=settings.llm_cooldown_rate_limit_seconds,
            server_cooldown=settings.llm_cooldown_server_seconds,
        ),
        sink,
    )
