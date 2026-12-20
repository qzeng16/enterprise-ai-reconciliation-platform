"""Small provider interface and bounded OpenAI Responses REST adapter."""

import json
from dataclasses import dataclass
from time import perf_counter
from typing import Protocol

import httpx
from pydantic import BaseModel, ValidationError

from app.core.observability import event
from app.schemas.ai import AIUsage


class AIUnavailable(RuntimeError):
    pass


class AIProviderError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class AIInvalidOutput(ValueError):
    pass


@dataclass(frozen=True)
class StructuredResult[T: BaseModel]:
    output: T
    usage: AIUsage


class LLMProvider(Protocol):
    def generate[T: BaseModel](
        self,
        schema: type[T],
        instructions: str,
        payload: dict,
        prompt_version: str,
        max_output_tokens: int,
    ) -> StructuredResult[T]: ...


class DisabledProvider:
    def generate[T: BaseModel](
        self,
        schema: type[T],
        instructions: str,
        payload: dict,
        prompt_version: str,
        max_output_tokens: int,
    ) -> StructuredResult[T]:
        raise AIUnavailable("AI is disabled or not configured")


class OpenAIProvider:
    def __init__(self, api_key: str, model: str, transport=None):
        self.api_key = api_key
        self.model = model
        self.transport = transport

    def generate[T: BaseModel](
        self,
        schema: type[T],
        instructions: str,
        payload: dict,
        prompt_version: str,
        max_output_tokens: int,
    ) -> StructuredResult[T]:
        started = perf_counter()
        try:
            result = self._generate(
                schema, instructions, payload, prompt_version, max_output_tokens
            )
        except Exception as exc:
            event(
                "llm_call_failed",
                model=self.model,
                error_type=type(exc).__name__,
                duration_ms=round((perf_counter() - started) * 1000, 3),
            )
            raise
        event(
            "llm_call_completed",
            model=result.usage.model,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            duration_ms=result.usage.latency_ms,
        )
        return result

    def _generate[T: BaseModel](
        self,
        schema: type[T],
        instructions: str,
        payload: dict,
        prompt_version: str,
        max_output_tokens: int,
    ) -> StructuredResult[T]:
        request = {
            "model": self.model,
            "store": False,
            "input": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": schema.__name__,
                    "strict": True,
                    "schema": schema.model_json_schema(),
                }
            },
            "max_output_tokens": max_output_tokens,
        }
        started = perf_counter()
        try:
            with httpx.Client(
                timeout=httpx.Timeout(60.0, connect=5.0),
                transport=self.transport,
            ) as client:
                response = client.post(
                    "https://api.openai.com/v1/responses",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=request,
                )
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            raise AIProviderError(
                "AI provider request failed", retryable=code == 429 or 500 <= code < 600
            ) from exc
        except httpx.TransportError as exc:
            raise AIProviderError("AI provider request failed", retryable=True) from exc
        except (httpx.HTTPError, ValueError) as exc:
            # Do not log provider bodies, document content or API credentials.
            raise AIProviderError("AI provider request failed") from exc
        elapsed = max(0, round((perf_counter() - started) * 1000))
        try:
            if data["status"] != "completed":
                raise AIInvalidOutput("AI response did not complete")
            parts = [
                part
                for item in data["output"]
                if item["type"] == "message"
                for part in item["content"]
            ]
            if any(part["type"] == "refusal" for part in parts):
                raise AIInvalidOutput("AI provider refused the request")
            texts = [part["text"] for part in parts if part["type"] == "output_text"]
            if len(texts) != 1 or len(texts[0]) > 200_000:
                raise AIInvalidOutput(
                    "AI response did not contain one bounded JSON result"
                )
            output = schema.model_validate_json(texts[0])
            usage = AIUsage(
                provider="openai",
                model=data["model"],
                prompt_version=prompt_version,
                response_id=data["id"],
                input_tokens=data["usage"]["input_tokens"],
                output_tokens=data["usage"]["output_tokens"],
                latency_ms=elapsed,
            )
            if min(usage.input_tokens, usage.output_tokens) < 0:
                raise AIInvalidOutput("Invalid AI token usage")
        except (KeyError, TypeError, ValidationError) as exc:
            raise AIInvalidOutput(
                "AI response did not match its expected schema"
            ) from exc
        return StructuredResult(output, usage)


def build_provider() -> LLMProvider:
    from app.core.ai_config import ai_settings

    if not ai_settings.ai_enabled or not ai_settings.openai_api_key:
        return DisabledProvider()
    return OpenAIProvider(
        ai_settings.openai_api_key.get_secret_value(), ai_settings.openai_model
    )
