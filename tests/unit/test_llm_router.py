"""LLM-роутер: цепочки, breaker, repair, голосовые, shadow (specs/llm-fallback.md, 9)."""

import asyncio
from decimal import Decimal

import pytest
from pydantic import SecretStr

from catcash.config import Settings
from catcash.llm.client import Audio, LLMError
from catcash.llm.factory import router_config
from catcash.llm.health import HealthTracker
from catcash.llm.providers.base import ProviderError, ProviderResult, ProviderSpec
from catcash.llm.router import Link, LLMRouter, RouterConfig, agreement, parse_chain
from catcash.llm.schemas import ParsedMessage
from catcash.llm.telemetry import MemorySink


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class FakeProvider:
    """script: model -> список ответов по очереди (dict, ProviderError или «sleep»)."""

    def __init__(self, name: str, audio: bool = False, **script) -> None:
        self.spec = ProviderSpec(name, "openai_compat", f"{name}_api_key", supports_audio=audio)
        self.script = {model: list(answers) for model, answers in script.items()}
        self.calls: list[dict] = []
        self.transcripts: list[str | Exception] = []

    async def complete(self, *, model, system, user_text, schema, audio, timeout_s):
        self.calls.append({"model": model, "system": system, "text": user_text, "audio": audio})
        answers = self.script.get(model) or [{"intent": "unclear"}]
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if answer == "sleep":
            await asyncio.sleep(timeout_s + 1)
        if isinstance(answer, Exception):
            raise answer
        return ProviderResult(dict(answer), prompt_tokens=10, completion_tokens=5)

    async def transcribe(self, *, model, audio, timeout_s):
        answer = self.transcripts.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


OK = {"intent": "expense", "amount": 1200, "category": "Транспорт"}
BAD = {"intent": "spend", "amount": "много"}


def _validate(data):
    return ParsedMessage.model_validate(data)


def make_router(providers, clock=None, rand=lambda: 0.0, **config):
    clock = clock or Clock()
    health = HealthTracker(rate_limit_cooldown=600, server_cooldown=300, clock=clock)
    sink = MemorySink()
    cfg = RouterConfig(**({"fast": [], "timeout_seconds": 0.2} | config))
    router = LLMRouter(
        cfg, {p.spec.name: p for p in providers}, health, sink, clock=clock, rand=rand
    )
    return router, sink, clock


def call(router, purpose="parse", audio=None, text="такси 1200"):
    return router.generate_json(
        purpose=purpose, system="SYS", user_text=text, schema={}, validate=_validate, audio=audio
    )


def outcomes(sink):
    return [(e.tier, e.provider, e.model, e.outcome) for e in sink.events]


async def test_first_link_answers():
    gemini = FakeProvider("gemini", audio=True, lite=[OK])
    router, sink, _ = make_router([gemini], fast=parse_chain("gemini:lite"))
    response = await call(router)
    assert response.value.amount == Decimal(1200)
    assert response.model == "gemini:lite"
    assert outcomes(sink) == [("fast", "gemini", "lite", "ok")]
    assert sink.events[0].prompt_tokens == 10


async def test_rate_limit_falls_back_and_opens_breaker():
    gemini = FakeProvider("gemini", lite=[ProviderError("rate_limited", "429")])
    groq = FakeProvider("groq", llama=[OK])
    router, sink, clock = make_router([gemini, groq], fast=parse_chain("gemini:lite,groq:llama"))
    assert (await call(router)).model == "groq:llama"
    assert outcomes(sink)[-2:] == [
        ("fast", "gemini", "lite", "rate_limited"),
        ("fast", "groq", "llama", "ok"),
    ]
    # следующие 10 минут Gemini не вызывается
    clock.now += 599
    await call(router)
    assert len(gemini.calls) == 1
    assert outcomes(sink)[2][3] == "skipped_open"
    # после cooldown — одна проба (half_open); 429 снова — cooldown удваивается
    clock.now += 2
    await call(router)
    assert len(gemini.calls) == 2
    clock.now += 1199
    await call(router)
    assert len(gemini.calls) == 2
    clock.now += 2
    gemini.script["lite"] = [OK]
    assert (await call(router)).model == "gemini:lite"
    assert router._health.get("gemini:lite").state == "closed"


async def test_link_without_key_is_skipped():
    groq = FakeProvider("groq", llama=[OK])
    router, _, _ = make_router([groq], fast=parse_chain("gemini:lite,groq:llama"))
    assert [link.key for link in router.fast] == ["groq:llama"]
    assert (await call(router)).model == "groq:llama"


async def test_all_links_fail_raises_llm_error():
    gemini = FakeProvider("gemini", lite=[ProviderError("server_error", "503")])
    groq = FakeProvider("groq", llama=["sleep"])
    router, sink, _ = make_router([gemini, groq], fast=parse_chain("gemini:lite,groq:llama"))
    with pytest.raises(LLMError):
        await call(router)
    assert [e.outcome for e in sink.events] == ["server_error", "timeout"]


async def test_empty_chain_raises():
    router, _, _ = make_router([])
    with pytest.raises(LLMError):
        await call(router)


async def test_max_attempts():
    providers = [FakeProvider(n, m=[ProviderError("server_error")]) for n in ("a", "b", "c")]
    router, sink, _ = make_router(providers, fast=parse_chain("a:m,b:m,c:m"), max_attempts=2)
    with pytest.raises(LLMError):
        await call(router)
    assert len(sink.events) == 2


async def test_call_budget():
    clock = Clock()
    a = FakeProvider("a", m=[ProviderError("server_error")])
    b = FakeProvider("b", m=[OK])
    router, _, _ = make_router([a, b], clock=clock, fast=parse_chain("a:m,b:m"),
                               call_budget_seconds=5)  # fmt: skip

    async def slow(**kwargs):
        clock.now += 6
        raise ProviderError("server_error")

    a.complete = slow
    with pytest.raises(LLMError):
        await call(router)
    assert b.calls == []


async def test_schema_error_repairs_on_smart_chain():
    lite = FakeProvider("gemini", lite=[BAD])
    deepseek = FakeProvider("deepseek", chat=[OK])
    router, sink, _ = make_router(
        [lite, deepseek],
        fast=parse_chain("gemini:lite"),
        smart=parse_chain("deepseek:chat"),
    )
    response = await call(router)
    assert response.model == "deepseek:chat"
    assert outcomes(sink) == [
        ("fast", "gemini", "lite", "schema_error"),
        ("smart", "deepseek", "chat", "ok"),
    ]
    assert sink.events[1].repair is True
    system = deepseek.calls[0]["system"]
    assert system.startswith("SYS") and "не прошёл проверку схемы" in system
    assert "intent: literal_error" in system and "amount: decimal_parsing" in system
    assert "много" not in system and "spend" not in system  # без значений из ответа
    # схема не банит провайдера
    assert router._health.get("gemini:lite").state == "closed"


async def test_repair_only_once_then_rest_of_smart():
    lite = FakeProvider("gemini", lite=[BAD])
    smart = FakeProvider("deepseek", a=[BAD], b=[OK])
    router, _, _ = make_router(
        [lite, smart], fast=parse_chain("gemini:lite"), smart=parse_chain("deepseek:a,deepseek:b")
    )
    assert (await call(router)).model == "deepseek:b"
    assert smart.calls[1]["system"].count("не прошёл проверку схемы") == 1


async def test_repair_without_smart_continues_fast():
    a = FakeProvider("a", m=[BAD])
    b = FakeProvider("b", m=[OK])
    router, _, _ = make_router([a, b], fast=parse_chain("a:m,b:m"))
    assert (await call(router)).model == "b:m"
    assert "не прошёл проверку схемы" in b.calls[0]["system"]


async def test_invalid_json_also_repairs():
    a = FakeProvider("a", m=[ProviderError("invalid_json", "JSONDecodeError")])
    s = FakeProvider("s", m=[OK])
    router, _, _ = make_router([a, s], fast=parse_chain("a:m"), smart=parse_chain("s:m"))
    assert (await call(router)).model == "s:m"


async def test_questions_chain():
    a = FakeProvider("a", fast=[OK], q=[OK])
    router, sink, _ = make_router([a], fast=parse_chain("a:fast"), questions=parse_chain("a:q"))
    assert (await call(router, purpose="questions")).model == "a:q"
    assert sink.events[0].tier == "questions"


async def test_voice_goes_only_to_audio_links():
    groq = FakeProvider("groq", llama=[OK])
    gemini = FakeProvider("gemini", audio=True, lite=[OK])
    router, _, _ = make_router([groq, gemini], fast=parse_chain("groq:llama,gemini:lite"))
    response = await call(router, audio=Audio(b"ogg"))
    assert response.model == "gemini:lite" and groq.calls == []
    assert gemini.calls[0]["audio"] == Audio(b"ogg")


async def test_voice_transcribed_when_gemini_down():
    gemini = FakeProvider("gemini", audio=True, lite=[ProviderError("rate_limited", "429")])
    groq = FakeProvider("groq", llama=[OK])
    groq.transcripts = ["такси 1200"]
    router, sink, _ = make_router(
        [gemini, groq],
        fast=parse_chain("gemini:lite,groq:llama"),
        transcribe=Link("groq", "whisper"),
    )
    response = await call(router, audio=Audio(b"ogg"), text="Голосовое во вложении.")
    assert response.value.transcript == "такси 1200"
    assert response.data["transcript"] == "такси 1200"
    assert response.transcript_by == "groq:whisper" and response.model == "groq:llama"
    assert groq.calls[0]["text"] == "такси 1200" and groq.calls[0]["audio"] is None
    assert "уже расшифровано" in groq.calls[0]["system"]
    assert [e.tier for e in sink.events] == ["fast", "transcribe", "fast"]


class HangingProvider(FakeProvider):
    """Каждый вызов висит весь отведённый таймаут; время идёт по инжектируемым часам."""

    def __init__(self, name: str, clock: Clock, audio: bool = False, **script) -> None:
        super().__init__(name, audio=audio, **script)
        self.clock = clock
        self.timeouts: list[float] = []
        self.transcribe_timeouts: list[float] = []

    async def complete(self, *, model, system, user_text, schema, audio, timeout_s):
        if model in self.script:
            return await super().complete(
                model=model, system=system, user_text=user_text, schema=schema,
                audio=audio, timeout_s=timeout_s,
            )  # fmt: skip
        self.timeouts.append(timeout_s)
        self.clock.now += timeout_s
        raise ProviderError("timeout")

    async def transcribe(self, *, model, audio, timeout_s):
        self.transcribe_timeouts.append(timeout_s)
        if self.transcripts[0] == "hang":
            self.transcripts.pop(0)
            self.clock.now += timeout_s
            raise ProviderError("timeout")
        return await super().transcribe(model=model, audio=audio, timeout_s=timeout_s)


def make_voice_router(transcripts):
    """Оба аудио-звена Gemini висят, расшифровка — по сценарию; таймауты и бюджет как на проде."""
    clock = Clock()
    gemini = HangingProvider("gemini", clock, audio=True)
    groq = HangingProvider("groq", clock, llama=[OK])
    groq.transcripts = list(transcripts)
    router, sink, _ = make_router(
        [gemini, groq],
        clock=clock,
        fast=parse_chain("gemini:lite,groq:llama,gemini:old"),
        transcribe=Link("groq", "whisper"),
        timeout_seconds=15,
    )
    return router, sink, clock, gemini, groq


async def test_hanging_gemini_leaves_time_for_whisper():
    """Прод, 2026-12-12: два таймаута Gemini съедали весь бюджет, Whisper получал 0,1 с."""
    router, sink, clock, gemini, groq = make_voice_router(["такси 1200"])
    response = await call(router, audio=Audio(b"ogg"))
    assert response.value.amount == Decimal(1200)
    assert response.transcript_by == "groq:whisper"
    assert gemini.timeouts == [15]  # вторая модель Gemini не вызывается: её время — у Whisper
    assert groq.transcribe_timeouts == [5]
    assert clock.now == 1015
    assert outcomes(sink) == [
        ("fast", "gemini", "lite", "timeout"),
        ("transcribe", "groq", "whisper", "ok"),
        ("fast", "groq", "llama", "ok"),
    ]


@pytest.mark.parametrize("first", ["hang", ProviderError("server_error", "503")])
async def test_whisper_is_retried_once(first):
    router, sink, *_ = make_voice_router([first, "такси 1200"])
    response = await call(router, audio=Audio(b"ogg"))
    assert response.transcript_by == "groq:whisper"
    assert [e.attempt for e in sink.events if e.tier == "transcribe"] == [1, 2]
    assert router._health.get("groq:whisper").state == "closed"
    assert router._health.get("groq:whisper").timeouts == 0


@pytest.mark.parametrize("outcome", ["rate_limited", "client_error", "invalid_json"])
async def test_whisper_is_not_retried_when_useless(outcome):
    router, _, _, _, groq = make_voice_router([ProviderError(outcome), "такси 1200"])
    with pytest.raises(LLMError):
        await call(router, audio=Audio(b"ogg"))
    assert len(groq.transcribe_timeouts) == 1


async def test_dead_whisper_stops_within_budget_and_opens_breaker():
    router, sink, clock, _, groq = make_voice_router(["hang"] * 10)
    health = router._health.get("groq:whisper")
    for message in range(1, 4):
        started = clock.now
        with pytest.raises(LLMError):
            await call(router, audio=Audio(b"ogg"))
        assert clock.now - started <= 30
        assert len(groq.transcribe_timeouts) == message * 2  # не больше двух попыток
    assert health.state == "open"  # три сообщения подряд — пауза, а не бесконечные повторы
    with pytest.raises(LLMError):
        await call(router, audio=Audio(b"ogg"))
    assert len(groq.transcribe_timeouts) == 6
    assert outcomes(sink)[-1] == ("transcribe", "groq", "whisper", "skipped_open")


async def test_gemini_gets_whole_budget_when_whisper_is_off():
    router, _, _, gemini, _ = make_voice_router([])
    router._health.record("groq:whisper", "rate_limited", None)
    with pytest.raises(LLMError):
        await call(router, audio=Audio(b"ogg"))
    assert gemini.timeouts == [15, 15]


async def test_no_attempt_without_time_left():
    """Остаток меньше секунды: звено не вызывается и таймаут ему не засчитывается."""
    clock = Clock()
    gemini = HangingProvider("gemini", clock)
    router, _, _ = make_router(
        [gemini], clock=clock, fast=parse_chain("gemini:a,gemini:b"),
        timeout_seconds=15, call_budget_seconds=15.5,
    )  # fmt: skip
    with pytest.raises(LLMError):
        await call(router)
    assert gemini.timeouts == [15]
    assert router._health.get("gemini:b").timeouts == 0


async def test_voice_without_transcriber_fails():
    gemini = FakeProvider("gemini", audio=True, lite=[ProviderError("server_error")])
    groq = FakeProvider("groq", llama=[OK])
    router, _, _ = make_router([gemini, groq], fast=parse_chain("gemini:lite,groq:llama"))
    with pytest.raises(LLMError):
        await call(router, audio=Audio(b"ogg"))
    assert groq.calls == []


async def test_shadow_compares_fields():
    main = FakeProvider("gemini", lite=[OK])
    shadow = FakeProvider("groq", llama=[{**OK, "category": "Другое", "amount": "1200.00"}])
    router, sink, _ = make_router(
        [main, shadow],
        fast=parse_chain("gemini:lite"),
        shadow=parse_chain("groq:llama"),
        shadow_sample_pct=100,
    )
    await call(router)
    await router.wait_shadow()
    event = sink.events[-1]
    assert (event.tier, event.outcome) == ("shadow", "ok")
    assert event.agreement == {
        "intent": True, "amount": True, "currency": True,
        "category": False, "date": True, "multiple_records": True,
    }  # fmt: skip
    assert event.call_id == sink.events[0].call_id


async def test_shadow_sampling_and_scope():
    main = FakeProvider("gemini", audio=True, lite=[OK])
    shadow = FakeProvider("groq", llama=[OK])
    links = {"fast": parse_chain("gemini:lite"), "shadow": parse_chain("groq:llama")}
    router, _, _ = make_router([main, shadow], rand=lambda: 0.5, shadow_sample_pct=40, **links)
    await call(router)
    await router.wait_shadow()
    assert shadow.calls == []  # 50 >= 40 — мимо выборки
    router, _, _ = make_router([main, shadow], shadow_sample_pct=100, **links)
    await call(router, purpose="correction")
    await call(router, audio=Audio(b"ogg"))
    await router.wait_shadow()
    assert shadow.calls == []  # только parse и только текст


async def test_shadow_failure_does_not_touch_main():
    main = FakeProvider("gemini", lite=[OK])
    shadow = FakeProvider("gemini2", lite=[ProviderError("rate_limited")])
    router, sink, _ = make_router(
        [main, shadow],
        fast=parse_chain("gemini:lite"),
        shadow=parse_chain("gemini2:lite"),
        shadow_sample_pct=100,
    )
    assert (await call(router)).model == "gemini:lite"
    await router.wait_shadow()
    assert sink.events[-1].outcome == "rate_limited"
    assert router._health.get("shadow:gemini2:lite").state == "open"
    assert router._health.get("gemini2:lite").state == "closed"


def test_agreement_normalization():
    a = ParsedMessage(intent="expense", amount=Decimal("1200"), currency="usd", category="Кафе")
    b = {"intent": "expense", "amount": 1200.004, "currency": "USD ", "category": "кафе"}
    assert all(agreement(a, b).values())


def test_parse_chain_keeps_colons_in_model():
    assert parse_chain(" openrouter:meta/llama:free , groq:x ") == [
        Link("openrouter", "meta/llama:free"),
        Link("groq", "x"),
    ]
    with pytest.raises(ValueError):
        parse_chain("gemini")


def _settings(**kw) -> Settings:
    base = {"bot_token": SecretStr("t"), "database_url": "postgresql+asyncpg://x/y"}
    return Settings(_env_file=None, **(base | kw))  # type: ignore[call-arg]


def test_config_backward_compatible():
    cfg = router_config(
        _settings(gemini_model="lite", gemini_model_fallback="flash", gemini_model_questions="q")
    )
    assert [link.key for link in cfg.fast] == ["gemini:lite", "gemini:flash"]
    assert [link.key for link in cfg.questions] == ["gemini:q", "gemini:flash"]
    assert cfg.smart == [] and cfg.transcribe is None


def test_config_chains():
    cfg = router_config(
        _settings(
            llm_chain_fast="gemini:lite,groq:llama",
            llm_chain_smart="deepseek:deepseek-chat",
            llm_transcribe="groq:whisper-large-v3-turbo",
        )
    )
    assert [link.key for link in cfg.fast] == ["gemini:lite", "groq:llama"]
    assert cfg.questions == []  # роутер возьмёт fast
    assert cfg.transcribe == Link("groq", "whisper-large-v3-turbo")
    with pytest.raises(ValueError):
        router_config(_settings(llm_chain_fast="openai:gpt"))
