"""Shared contract for game format plug-ins.

Each game format (timeline, grouping, clues) implements GamePlugin with:
- its Pydantic spec schema
- versioned generation + verification prompts
- deterministic rule validator
- public (answer-stripped) projection
- server-side scorer
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Type

from pydantic import BaseModel

from app.pipeline.models import InterestProfile, SourcePassage


@dataclass(frozen=True)
class ValidationOutcome:
    """Result of a deterministic validator or verifier check."""

    passed: bool
    errors: list[str] = field(default_factory=list)


class GamePlugin(ABC):
    """Contract implemented by every game format plug-in."""

    format_name: str
    prompt_version: str
    spec_model: Type[BaseModel]
    fact_check_model: Type[BaseModel]
    blind_solve_model: Type[BaseModel]
    submission_model: Type[BaseModel]

    @abstractmethod
    def build_generation_prompts(
        self,
        profile: InterestProfile,
        sources: list[SourcePassage],
        feedback: list[str] | None = None,
        avoid_items: list[str] | None = None,
    ) -> tuple[str, str]:
        """Return (system_prompt, user_prompt) to generate a game JSON spec."""

    @abstractmethod
    def validate(
        self,
        spec: BaseModel,
        sources: list[SourcePassage],
        profile: InterestProfile | None = None,
        avoid_items: list[str] | None = None,
    ) -> ValidationOutcome:
        """Check schema-adjacent game rules deterministically in code."""

    @abstractmethod
    def build_fact_check_prompts(
        self,
        spec: BaseModel,
        sources: list[SourcePassage],
    ) -> tuple[str, str]:
        """Return (system_prompt, user_prompt) to verify facts against sources."""

    @abstractmethod
    def evaluate_fact_check(self, result: BaseModel) -> ValidationOutcome:
        """Interpret the verifier LLM's structured fact-check output."""

    @abstractmethod
    def build_blind_solve_prompts(self, public_spec: dict[str, Any]) -> tuple[str, str]:
        """Return (system_prompt, user_prompt) to solve the game with NO answers."""

    @abstractmethod
    def evaluate_blind_solve(
        self,
        spec: BaseModel,
        blind_result: BaseModel,
    ) -> ValidationOutcome:
        """Verify the blind solver could uniquely derive the intended answer."""

    @abstractmethod
    def to_public_spec(self, spec: BaseModel) -> dict[str, Any]:
        """Return the browser-safe game payload with answers stripped out."""

    @abstractmethod
    def score_submission(
        self,
        spec: BaseModel,
        submission: BaseModel,
    ) -> dict[str, Any]:
        """Score a player submission server-side and return reveal data."""

    def check_move(
        self,
        spec: BaseModel,  # noqa: ARG002
        payload: dict[str, Any],  # noqa: ARG002
    ) -> dict[str, Any]:
        """Optional incremental server-side check for multi-turn games."""
        raise NotImplementedError(f"{self.format_name} does not use incremental move checks.")
