"""Guess-from-Clues plug-in wiring schema, prompts, validator, incremental check, and scorer."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.games.base import GamePlugin, ValidationOutcome
from app.games.clues import prompt, validator
from app.games.clues.schema import (
    CluesBlindSolveResult,
    CluesFactCheckResult,
    CluesSpec,
    CluesSubmission,
)
from app.pipeline.models import InterestProfile, SourcePassage


class CluesPlugin(GamePlugin):
    format_name = "clues"
    prompt_version = prompt.PROMPT_VERSION
    spec_model = CluesSpec
    fact_check_model = CluesFactCheckResult
    blind_solve_model = CluesBlindSolveResult
    submission_model = CluesSubmission

    def build_generation_prompts(
        self,
        profile: InterestProfile,
        sources: list[SourcePassage],
        feedback: list[str] | None = None,
        avoid_items: list[str] | None = None,
    ) -> tuple[str, str]:
        return prompt.build_generation_prompts(
            profile,
            sources,
            feedback=feedback,
            avoid_items=avoid_items,
        )

    def validate(
        self,
        spec: BaseModel,
        sources: list[SourcePassage],
        profile: InterestProfile | None = None,
        avoid_items: list[str] | None = None,
    ) -> ValidationOutcome:
        return validator.validate_clues_spec(
            CluesSpec.model_validate(spec),
            sources,
            topic=profile.topic if profile else None,
            avoid_items=avoid_items,
        )

    def build_fact_check_prompts(
        self,
        spec: BaseModel,
        sources: list[SourcePassage],
    ) -> tuple[str, str]:
        return prompt.build_fact_check_prompts(CluesSpec.model_validate(spec), sources)

    def evaluate_fact_check(self, result: BaseModel) -> ValidationOutcome:
        return validator.evaluate_fact_check(CluesFactCheckResult.model_validate(result))

    def build_blind_solve_prompts(self, public_spec: dict[str, Any]) -> tuple[str, str]:
        return prompt.build_blind_solve_prompts(public_spec)

    def evaluate_blind_solve(
        self,
        spec: BaseModel,
        blind_result: BaseModel,
    ) -> ValidationOutcome:
        return validator.evaluate_blind_solve(
            CluesSpec.model_validate(spec),
            CluesBlindSolveResult.model_validate(blind_result),
        )

    def to_public_spec(self, spec: BaseModel) -> dict[str, Any]:
        return validator.to_public_spec(CluesSpec.model_validate(spec))

    def check_move(
        self,
        spec: BaseModel,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        return validator.check_move(CluesSpec.model_validate(spec), payload)

    def score_submission(
        self,
        spec: BaseModel,
        submission: BaseModel,
    ) -> dict[str, Any]:
        return validator.score_submission(
            CluesSpec.model_validate(spec),
            CluesSubmission.model_validate(submission),
        )
