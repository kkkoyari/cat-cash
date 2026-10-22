import asyncio

import pytest

from catcash.bot.ratelimit import RateLimiter, Verdict
from catcash.llm.client import GeminiClient, LLMError


def test_rate_limiter_window():
    limiter = RateLimiter(max_messages=2, window_seconds=60)
    assert [limiter.check(1, now=t) for t in (0, 1, 2, 3)] == [
        Verdict.ALLOW, Verdict.ALLOW, Verdict.WARN, Verdict.DROP,
    ]  # fmt: skip
    assert limiter.check(2, now=3) is Verdict.ALLOW  # у другого человека свой счётчик
    assert limiter.check(1, now=60.5) is Verdict.ALLOW  # первое сообщение вышло из окна
    assert limiter.check(1, now=61.5) is Verdict.ALLOW
    assert limiter.check(1, now=62) is Verdict.WARN  # новое окно — снова одно предупреждение
    assert RateLimiter(0, 60).check(1, now=0) is Verdict.ALLOW  # 0 — без лимита


def _client(fallback: str) -> tuple[GeminiClient, list[str]]:
    client = GeminiClient("test-key", timeout_seconds=1, max_concurrency=1, fallback_model=fallback)
    used: list[str] = []

    async def call_once(model, system, user_text, schema, audio=None):
        used.append(model)
        if model == "lite":
            raise TimeoutError
        return {"ok": True}

    client._call_once = call_once  # type: ignore[method-assign]
    return client, used


def test_retry_goes_to_fallback_model():
    client, used = _client("flash")
    response = asyncio.run(
        client.generate_json(
            model="lite", system="", user_text="x", schema={}, validate=lambda d: d
        )
    )
    assert used == ["lite", "flash"] and response.model == "flash"


def test_without_fallback_retries_same_model():
    client, used = _client("")
    with pytest.raises(LLMError):
        asyncio.run(
            client.generate_json(
                model="lite", system="", user_text="x", schema={}, validate=lambda d: d
            )
        )
    assert used == ["lite", "lite"]
