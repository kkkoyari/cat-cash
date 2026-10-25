"""OpenAI-совместимый chat/completions на httpx: Groq, Cerebras, Mistral, OpenRouter, DeepSeek."""

import json
from typing import Any

import httpx

from catcash.llm.client import Audio, LLMError, decode_json
from catcash.llm.providers.base import (
    ProviderError,
    ProviderResult,
    ProviderSpec,
    outcome_for_status,
)

# Ответы, после которых json_schema считается неподдерживаемым для модели (specs 2).
_SCHEMA_REJECTED = {400, 404, 422}


def _clean_schema(node: Any) -> Any:
    """propertyOrdering — расширение Gemini, остальным провайдерам оно не нужно."""
    if isinstance(node, dict):
        return {k: _clean_schema(v) for k, v in node.items() if k != "propertyOrdering"}
    if isinstance(node, list):
        return [_clean_schema(v) for v in node]
    return node


def schema_prompt(system: str, schema: dict[str, Any]) -> str:
    """Режим json_object: схема — в системном промпте."""
    return (
        system
        + "\n\nОтвет — только JSON-объект строго по этой JSON Schema, без пояснений:\n"
        + json.dumps(_clean_schema(schema), ensure_ascii=False)
    )


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return float(response.headers["retry-after"])
    except (KeyError, ValueError):
        return None


class OpenAICompatProvider:
    def __init__(
        self, spec: ProviderSpec, api_key: str, http: httpx.AsyncClient | None = None
    ) -> None:
        assert spec.base_url
        self.spec = spec
        self._key = api_key
        self._http = http or httpx.AsyncClient()
        # Модели, отвергшие json_schema: дальше — json_object (до рестарта).
        self._json_object_models: set[str] = set()

    async def aclose(self) -> None:
        await self._http.aclose()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}"}

    def _body(self, model: str, system: str, user_text: str, schema: dict[str, Any], mode: str):
        if mode == "json_schema":
            response_format: dict[str, Any] = {
                "type": "json_schema",
                "json_schema": {"name": "result", "schema": _clean_schema(schema), "strict": False},
            }
        else:
            response_format = {"type": "json_object"}
            system = schema_prompt(system, schema)
        return {
            "model": model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_text},
            ],
            "response_format": response_format,
        }

    async def _post(self, path: str, timeout_s: float, **kwargs: Any) -> httpx.Response:
        try:
            return await self._http.post(
                f"{self.spec.base_url}{path}",
                headers=self._headers(),
                timeout=timeout_s,
                **kwargs,
            )
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("server_error", type(exc).__name__) from exc

    async def complete(
        self,
        *,
        model: str,
        system: str,
        user_text: str,
        schema: dict[str, Any],
        audio: Audio | None,
        timeout_s: float,
    ) -> ProviderResult:
        if audio is not None:
            raise ProviderError("client_error", "audio not supported")
        mode = self.spec.json_mode
        if model in self._json_object_models:
            mode = "json_object"
        body = self._body(model, system, user_text, schema, mode)
        response = await self._post("/chat/completions", timeout_s, json=body)
        if mode == "json_schema" and response.status_code in _SCHEMA_REJECTED:
            self._json_object_models.add(model)
            body = self._body(model, system, user_text, schema, "json_object")
            response = await self._post("/chat/completions", timeout_s, json=body)
        if response.status_code != 200:
            raise ProviderError(
                outcome_for_status(response.status_code),
                str(response.status_code),
                _retry_after(response),
            )
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
            data = decode_json(content)
        except (ValueError, KeyError, IndexError, TypeError, LLMError) as exc:
            raise ProviderError("invalid_json", type(exc).__name__) from exc
        usage = payload.get("usage") or {}
        return ProviderResult(
            data,
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )

    async def transcribe(self, *, model: str, audio: Audio, timeout_s: float) -> str:
        """Whisper-совместимый /audio/transcriptions (у Groq OGG принимается как есть)."""
        response = await self._post(
            "/audio/transcriptions",
            timeout_s,
            data={"model": model, "language": "ru", "response_format": "json"},
            files={"file": ("voice.ogg", audio.data, audio.mime_type)},
        )
        if response.status_code != 200:
            raise ProviderError(
                outcome_for_status(response.status_code),
                str(response.status_code),
                _retry_after(response),
            )
        try:
            text = str(response.json()["text"]).strip()
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderError("invalid_json", type(exc).__name__) from exc
        if not text:
            raise ProviderError("invalid_json", "empty transcript")
        return text
