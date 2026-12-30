"""Grouping plug-in wiring schema, prompts, validator, incremental check, and scorer."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.games.base import GamePlugin, ValidationOutcome
from app.games.grouping import prompt, validator
from app.games.grouping.schema import (
    GroupingBlindSolveResult,
    GroupingFactCheckResult,
    GroupingSpec,
    GroupingSubmission,
)
from app.pipeline.models import InterestProfile, SourcePassage


class GroupingPlugin(GamePlugin):
    format_name = "grouping"
    prompt_version = prompt.PROMPT_VERSION
    spec_model = GroupingSpec
    fact_check_model = GroupingFactCheckResult
    blind_solve_model = GroupingBlindSolveResult
    submission_model = GroupingSubmission

    def build_generation_prompts(
        self,
        profile: InterestProfile,
        sources: list[SourcePassage],
        feedback: list[str] | None = None,
        avoid_items: list[str] | None = None,  # noqa: ARG002
    ) -> tuple[str, str]:
        return prompt.build_generation_prompts(profile, sources, feedback)

    def validate(
        self,
        spec: BaseModel,
        sources: list[SourcePassage],
        profile: InterestProfile | None = None,  # noqa: ARG002
        avoid_items: list[str] | None = None,  # noqa: ARG002
    ) -> ValidationOutcome:
        return validator.validate_grouping_spec(GroupingSpec.model_validate(spec), sources)

    def build_fact_check_prompts(
        self,
        spec: BaseModel,
        sources: list[SourcePassage],
    ) -> tuple[str, str]:
        return prompt.build_fact_check_prompts(GroupingSpec.model_validate(spec), sources)

    def evaluate_fact_check(self, result: BaseModel) -> ValidationOutcome:
        return validator.evaluate_fact_check(GroupingFactCheckResult.model_validate(result))

    def build_blind_solve_prompts(self, public_spec: dict[str, Any]) -> tuple[str, str]:
        return prompt.build_blind_solve_prompts(public_spec)

    def evaluate_blind_solve(
        self,
        spec: BaseModel,
        blind_result: BaseModel,
    ) -> ValidationOutcome:
        return validator.evaluate_blind_solve(
            GroupingSpec.model_validate(spec),
            GroupingBlindSolveResult.model_validate(blind_result),
        )

    def to_public_spec(self, spec: BaseModel) -> dict[str, Any]:
        return validator.to_public_spec(GroupingSpec.model_validate(spec))

    def check_move(
        self,
        spec: BaseModel,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        return validator.check_move(GroupingSpec.model_validate(spec), payload)

    def score_submission(
        self,
        spec: BaseModel,
        submission: BaseModel,
    ) -> dict[str, Any]:
        return validator.score_submission(
            GroupingSpec.model_validate(spec),
            GroupingSubmission.model_validate(submission),
        )
