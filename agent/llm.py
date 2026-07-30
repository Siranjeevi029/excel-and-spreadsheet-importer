from __future__ import annotations

import json
from typing import Any

from groq import Groq, RateLimitError

from agent.config import Settings
from agent.tracing import Tracer


class GroqLLM:
    """Thin wrapper around the Groq SDK. Calls the API directly (not via
    LangChain) so raw request/response, reasoning content, and token usage
    are captured verbatim in the trace. Rotates across GROQ_API_KEYS on
    rate-limit errors."""

    def __init__(self, settings: Settings, tracer: Tracer):
        self.settings = settings
        self.tracer = tracer
        self._key_idx = 0
        self._client = Groq(api_key=settings.groq_api_keys[0], base_url=_base_url(settings))

    def _rotate_key(self) -> None:
        self._key_idx = (self._key_idx + 1) % len(self.settings.groq_api_keys)
        self._client = Groq(
            api_key=self.settings.groq_api_keys[self._key_idx],
            base_url=_base_url(self.settings),
        )

    def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        span_name: str = "llm_call",
        response_format: dict | None = None,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.settings.groq_model,
            "messages": messages,
            "temperature": self.settings.llm_temperature,
            "max_tokens": self.settings.llm_max_tokens,
            "reasoning_effort": self.settings.llm_reasoning_effort,
            "include_reasoning": self.settings.llm_include_reasoning,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if response_format:
            kwargs["response_format"] = response_format

        with self.tracer.span(
            "llm_call", span_name, input={"messages": messages, "tools_offered": [t["function"]["name"] for t in (tools or [])]}
        ) as span:
            attempts_left = len(self.settings.groq_api_keys)
            last_exc: Exception | None = None
            while attempts_left > 0:
                try:
                    resp = self._client.chat.completions.create(**kwargs)
                    break
                except RateLimitError as exc:  # noqa: PERF203
                    last_exc = exc
                    self.tracer.event("retry", span_name, reason="rate_limit", key_index=self._key_idx)
                    self._rotate_key()
                    attempts_left -= 1
            else:
                raise RuntimeError(f"All Groq API keys rate-limited: {last_exc}")

            choice = resp.choices[0]
            message = choice.message
            tool_calls = [
                {
                    "id": tc.id,
                    "name": tc.function.name,
                    "arguments": _safe_json(tc.function.arguments),
                }
                for tc in (message.tool_calls or [])
            ]
            reasoning = getattr(message, "reasoning", None)

            output = {
                "content": message.content,
                "reasoning": reasoning,
                "tool_calls": tool_calls,
                "finish_reason": choice.finish_reason,
            }
            span.output = output
            usage = resp.usage
            reasoning_tokens = 0
            details = getattr(usage, "completion_tokens_details", None)
            if details is not None:
                reasoning_tokens = getattr(details, "reasoning_tokens", 0) or 0
            span.usage = {
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "reasoning_tokens": reasoning_tokens,
                "total_tokens": usage.total_tokens,
            }
            self.tracer.add_usage(span.usage)
            return output


def _base_url(settings: Settings) -> str:
    # The SDK itself appends /openai/v1 to whatever base_url is given, so a
    # value copied from the public docs (which include /openai/v1) would
    # otherwise be duplicated into /openai/v1/openai/v1.
    url = settings.groq_base_url.rstrip("/")
    if url.endswith("/openai/v1"):
        url = url[: -len("/openai/v1")]
    return url


def _safe_json(raw: str) -> dict:
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
