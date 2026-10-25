"""Gemini через google-genai: structured output по JSON Schema, аудио тем же запросом."""

import asyncio
from typing import Any

from google import genai
from google.genai import errors, types

from catcash.llm.client import Audio, LLMError, decode_json
from catcash.llm.providers.base import (
    ProviderError,
    ProviderResult,
    ProviderSpec,
    outcome_for_status,
)


def _contents(user_text: str, audio: Audio | None) -> Any:
    if audio is None:
        return user_text
    return [types.Part.from_bytes(data=audio.data, mime_type=audio.mime_type), user_text]


class GeminiProvider:
    def __init__(self, spec: ProviderSpec, api_key: str) -> None:
        self.spec = spec
        self._client = genai.Client(api_key=api_key)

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
        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema,
            temperature=0,
        )
        try:
            response = await asyncio.wait_for(
                self._client.aio.models.generate_content(
                    model=model, contents=_contents(user_text, audio), config=config
                ),
                timeout=timeout_s,
            )
        except TimeoutError as exc:
            raise ProviderError("timeout") from exc
        except errors.APIError as exc:
            code = " ".join(str(x) for x in (exc.code, exc.status) if x)
            raise ProviderError(outcome_for_status(exc.code or 0), code) from exc
        try:
            data = decode_json(response.text)
        except LLMError as exc:
            raise ProviderError("invalid_json", str(exc)) from exc
        usage = response.usage_metadata
        return ProviderResult(
            data,
            prompt_tokens=usage.prompt_token_count if usage else None,
            completion_tokens=usage.candidates_token_count if usage else None,
        )
