import asyncio
import json
import time
from copy import deepcopy
from typing import Any, TypeVar

from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.providers.base import GenerationTelemetry, StructuredGeneration

OutputT = TypeVar("OutputT", bound=BaseModel)


class StructuredOutputError(RuntimeError):
    pass


def _strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = deepcopy(model.model_json_schema())

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            value.pop("default", None)
            if value.get("type") == "object" or "properties" in value:
                value["additionalProperties"] = False
                properties = value.get("properties", {})
                value["required"] = list(properties)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(schema)
    return schema


class OpenAICompatibleProvider:
    def __init__(self, settings: Settings) -> None:
        if settings.llm_api_style != "responses":
            raise ValueError("This provider currently requires the Responses API")
        self.settings = settings
        self.client = AsyncOpenAI(
            api_key=settings.api_key_value,
            base_url=settings.llm_base_url,
            timeout=settings.llm_timeout_seconds,
            max_retries=0,
        )

    async def generate_structured(
        self,
        *,
        messages: list[dict[str, str]],
        output_model: type[OutputT],
        temperature: float | None = None,
    ) -> StructuredGeneration:
        schema = _strict_json_schema(output_model)
        schema_format = {
            "type": "json_schema",
            "name": output_model.__name__,
            "schema": schema,
            "strict": True,
        }
        started = time.perf_counter()
        last_error: Exception | None = None
        fallback_to_json_object = False
        request_messages = list(messages)

        for attempt in range(1, self.settings.llm_max_retries + 2):
            try:
                format_config = (
                    {"type": "json_object"} if fallback_to_json_object else schema_format
                )
                kwargs: dict[str, Any] = {
                    "model": self.settings.llm_model,
                    "input": request_messages,
                    "text": {"format": format_config},
                    "store": False,
                }
                if temperature is not None:
                    kwargs["temperature"] = temperature
                response = await self.client.responses.create(**kwargs)
                raw_text = response.output_text
                if not raw_text:
                    raise StructuredOutputError("Model returned no output text")
                try:
                    value = output_model.model_validate_json(raw_text)
                except ValidationError as exc:
                    raise StructuredOutputError(
                        f"Model output failed {output_model.__name__} validation: {exc}"
                    ) from exc

                usage = response.usage
                latency_ms = int((time.perf_counter() - started) * 1000)
                return StructuredGeneration(
                    value=value,
                    telemetry=GenerationTelemetry(
                        model=response.model or self.settings.llm_model,
                        input_tokens=getattr(usage, "input_tokens", 0) or 0,
                        output_tokens=getattr(usage, "output_tokens", 0) or 0,
                        total_tokens=getattr(usage, "total_tokens", 0) or 0,
                        latency_ms=latency_ms,
                        provider_attempts=attempt,
                    ),
                )
            except StructuredOutputError as exc:
                last_error = exc
                request_messages = [
                    *messages,
                    {
                        "role": "user",
                        "content": (
                            "The previous response failed validation. Return only corrected JSON "
                            "matching this schema: " + json.dumps(schema, ensure_ascii=False)
                        ),
                    },
                ]
            except (APIConnectionError, APITimeoutError) as exc:
                last_error = exc
            except APIStatusError as exc:
                last_error = exc
                if exc.status_code == 400 and not fallback_to_json_object:
                    fallback_to_json_object = True
                    request_messages = [
                        *messages,
                        {
                            "role": "user",
                            "content": (
                                "Return only a JSON object matching this schema: "
                                + json.dumps(schema, ensure_ascii=False)
                            ),
                        },
                    ]
                elif exc.status_code not in {408, 409, 429, 500, 502, 503, 504}:
                    raise
            if attempt <= self.settings.llm_max_retries:
                await asyncio.sleep(min(2 ** (attempt - 1), 4))

        raise StructuredOutputError(
            f"Structured generation failed after retries: {last_error}"
        ) from last_error
