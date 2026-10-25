"""Адаптер openai_compat через httpx.MockTransport (specs/llm-fallback.md, 9)."""

import json
from decimal import Decimal

import httpx
import pytest

from catcash.llm.client import Audio
from catcash.llm.providers import PROVIDERS
from catcash.llm.providers.base import ProviderError
from catcash.llm.providers.openai_compat import OpenAICompatProvider

SCHEMA = {
    "type": "object",
    "properties": {"amount": {"type": "number"}},
    "required": ["amount"],
    "propertyOrdering": ["amount"],
}


def chat_response(content: str, status: int = 200, **headers) -> httpx.Response:
    body = {
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 30},
    }
    return httpx.Response(status, json=body, headers=headers)


def provider(name, handler):
    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(record))
    return OpenAICompatProvider(PROVIDERS[name], "secret", http), requests


def complete(p, model="m", audio=None):
    return p.complete(
        model=model, system="SYS", user_text="такси 1200", schema=SCHEMA, audio=audio, timeout_s=5
    )


async def test_json_schema_request():
    p, requests = provider("groq", lambda r: chat_response('{"amount": 1200.50}'))
    result = await complete(p)
    assert result.data == {"amount": Decimal("1200.50")}
    assert (result.prompt_tokens, result.completion_tokens) == (120, 30)
    request = requests[0]
    assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer secret"
    body = json.loads(request.content)
    assert body["model"] == "m" and body["temperature"] == 0
    assert body["response_format"]["type"] == "json_schema"
    schema = body["response_format"]["json_schema"]["schema"]
    assert "propertyOrdering" not in schema and schema["required"] == ["amount"]
    assert body["messages"] == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "такси 1200"},
    ]


async def test_json_object_mode_puts_schema_in_prompt():
    p, requests = provider("deepseek", lambda r: chat_response('{"amount": 5}'))
    await complete(p)
    body = json.loads(requests[0].content)
    assert body["response_format"] == {"type": "json_object"}
    system = body["messages"][0]["content"]
    assert system.startswith("SYS") and "JSON Schema" in system and '"amount"' in system


async def test_schema_rejected_downgrades_to_json_object():
    def handler(request):
        mode = json.loads(request.content)["response_format"]["type"]
        if mode == "json_schema":
            return httpx.Response(400, json={"error": "response_format not supported"})
        return chat_response('{"amount": 1}')

    p, requests = provider("openrouter", handler)
    await complete(p)
    await complete(p)
    modes = [json.loads(r.content)["response_format"]["type"] for r in requests]
    assert modes == ["json_schema", "json_object", "json_object"]  # запомнил для модели


@pytest.mark.parametrize(
    ("status", "outcome"),
    [(429, "rate_limited"), (503, "server_error"), (500, "server_error"), (401, "client_error")],
)
async def test_http_errors(status, outcome):
    p, _ = provider("cerebras", lambda r: httpx.Response(status, headers={"retry-after": "30"}))
    with pytest.raises(ProviderError) as info:
        await complete(p)
    assert info.value.outcome == outcome and info.value.code == str(status)
    assert info.value.retry_after == 30


async def test_timeout():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    p, _ = provider("mistral", handler)
    with pytest.raises(ProviderError) as info:
        await complete(p)
    assert info.value.outcome == "timeout"


@pytest.mark.parametrize("content", ["не json", "[1, 2]", ""])
async def test_garbage_is_invalid_json(content):
    p, _ = provider("groq", lambda r: chat_response(content))
    with pytest.raises(ProviderError) as info:
        await complete(p)
    assert info.value.outcome == "invalid_json"


async def test_audio_not_supported():
    p, requests = provider("groq", lambda r: chat_response("{}"))
    with pytest.raises(ProviderError):
        await complete(p, audio=Audio(b"x"))
    assert requests == []


async def test_transcribe():
    p, requests = provider("groq", lambda r: httpx.Response(200, json={"text": " такси 1200 "}))
    text = await p.transcribe(model="whisper-large-v3-turbo", audio=Audio(b"OggS"), timeout_s=5)
    assert text == "такси 1200"
    request = requests[0]
    assert str(request.url).endswith("/audio/transcriptions")
    assert b"whisper-large-v3-turbo" in request.content and b"OggS" in request.content
