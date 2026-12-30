"""Pipeline data models and typed exceptions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field


class InterestProfile(BaseModel):
    """Structured profile produced in pipeline Step 1."""

    topic: str = Field(..., min_length=2, description="Canonical short name of the interest.")
    subtopics: list[str] = Field(
        default_factory=list,
        min_length=1,
        max_length=5,
        description="3-5 concrete subtopics or angles worth covering.",
    )
    difficulty: Literal["easy", "medium", "hard"] = Field(
        default="medium",
        description="Target difficulty suitable for a curious general visitor.",
    )
    search_queries: list[str] = Field(
        default_factory=list,
        min_length=1,
        max_length=4,
        description="Specific Wikipedia article search queries.",
    )


class SourcePassage(BaseModel):
    """Retrieved Wikipedia article extract used for grounding & verification."""

    title: str
    url: str
    extract: str
    page_id: int | None = None

    @property
    def char_count(self) -> int:
        return len(self.extract)

    def to_citation(self) -> dict[str, Any]:
        """Minimal citation object stored with the game and shown in the UI."""
        return {"title": self.title, "url": self.url}


class InsufficientSourceError(Exception):
    """Raised when Wikipedia does not provide enough grounded facts."""


class PipelineError(Exception):
    """Raised when generation fails after exhausting retries or on LLM error."""


@dataclass
class TokenUsage:
    """Mutable accumulator for tokens and LLM latency across pipeline steps."""

    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0

    def add(self, *, tokens_in: int, tokens_out: int, latency_ms: int) -> None:
        self.tokens_in += tokens_in
        self.tokens_out += tokens_out
        self.latency_ms += latency_ms


@dataclass
class PipelineResult:
    """Output returned after a verified game has been saved to SQLite."""

    game_id: str
    interest: str
    profile: InterestProfile
    game_format: str
    planner_mode: str
    prompt_version: str
    title: str
    public_spec: dict[str, Any]
    sources: list[SourcePassage]
    attempt_count: int
    usage: TokenUsage = field(default_factory=TokenUsage)
