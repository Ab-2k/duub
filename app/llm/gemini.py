"""Gemini implementation of LLMProvider using the official google-genai SDK.

Includes automatic fallback across configured fast models when a transient
503 UNAVAILABLE / 429 RESOURCE_EXHAUSTED spike occurs.
"""

from __future__ import annotations

import logging
import time
from typing import Type

from google import genai
from google.genai import types
from pydantic import ValidationError

from app.llm.base import LLMError, LLMProvider, LLMResult, SchemaT

logger = logging.getLogger(__name__)


def _is_transient_error(exc: Exception) -> bool:
    """Only fall back on temporary capacity/rate errors, never auth/schema bugs."""
    msg = str(exc).upper()
    return any(code in msg for code in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "DEADLINE_EXCEEDED"))


class GeminiProvider(LLMProvider):
    """Calls Gemini with structured JSON output and records token/latency stats."""

    name = "gemini"

    def __init__(self, api_key: str, fallback_models: list[str] | None = None) -> None:
        if not api_key or api_key == "your-gemini-api-key-here":
            raise LLMError(
                "GEMINI_API_KEY is not configured. Set it in your .env file or host environment."
            )
        self._client = genai.Client(api_key=api_key)
        self._fallback_models = list(fallback_models or [])

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[SchemaT],
        model: str,
        temperature: float = 0.2,
    ) -> LLMResult[SchemaT]:
        candidates = list(dict.fromkeys([model, *self._fallback_models]))
        last_exc: Exception | None = None

        for idx, active_model in enumerate(candidates):
            start = time.perf_counter()
            try:
                config = types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=temperature,
                    response_mime_type="application/json",
                    response_schema=response_schema,
                )
                response = self._client.models.generate_content(
                    model=active_model,
                    contents=user_prompt,
                    config=config,
                )
            except Exception as exc:  # noqa: BLE001
                latency_ms = int((time.perf_counter() - start) * 1000)
                last_exc = exc
                if _is_transient_error(exc) and idx < len(candidates) - 1:
                    logger.warning(
                        "Gemini transient error on model=%s after %dms; falling back to %s (%s)",
                        active_model,
                        latency_ms,
                        candidates[idx + 1],
                        exc,
                    )
                    continue
                logger.exception("Gemini call failed after %dms (model=%s)", latency_ms, active_model)
                raise LLMError(f"Gemini API request failed: {exc}") from exc

            latency_ms = int((time.perf_counter() - start) * 1000)

            usage = getattr(response, "usage_metadata", None)
            tokens_in = int(getattr(usage, "prompt_token_count", 0) or 0)
            tokens_out = int(getattr(usage, "candidates_token_count", 0) or 0)

            raw_text = getattr(response, "text", None)
            if not raw_text:
                raise LLMError("Gemini returned an empty response.")

            try:
                parsed = response_schema.model_validate_json(raw_text)
            except ValidationError as exc:
                logger.warning("Gemini JSON failed Pydantic validation: %s", exc)
                raise LLMError(f"Gemini output did not match schema: {exc}") from exc

            logger.info(
                "llm_call provider=%s model=%s tokens_in=%d tokens_out=%d latency_ms=%d",
                self.name,
                active_model,
                tokens_in,
                tokens_out,
                latency_ms,
            )
            return LLMResult(
                data=parsed,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                latency_ms=latency_ms,
                model=active_model,
                provider=self.name,
            )

        raise LLMError(f"Gemini API request failed across all fallback models: {last_exc}")
