"""Abstract LLM provider interface.

Isolating the provider behind this small contract means the pipeline never
imports the Gemini SDK directly—we can swap providers (OpenAI, Anthropic, local
model) or inject a deterministic fake in unit tests.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Type, TypeVar

from pydantic import BaseModel

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class LLMError(RuntimeError):
    """Raised when an LLM call fails or returns invalid structured output."""


@dataclass(frozen=True)
class LLMResult[SchemaT: BaseModel]:
    """Structured output paired with usage telemetry."""

    data: SchemaT
    tokens_in: int
    tokens_out: int
    latency_ms: int
    model: str
    provider: str


class LLMProvider(ABC):
    """Minimal contract every LLM backend must satisfy."""

    name: str

    @abstractmethod
    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[SchemaT],
        model: str,
        temperature: float = 0.2,
    ) -> LLMResult[SchemaT]:
        """Generate structured JSON validated against `response_schema`."""
