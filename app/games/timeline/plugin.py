"""Timeline plug-in wiring schema, prompts, validator, and scorer together."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.games.base import GamePlugin, ValidationOutcome
from app.games.timeline import prompt, validator
from app.games.timeline.schema import (
    TimelineBlindSolveResult,
    TimelineFactCheckResult,
    TimelineSpec,
    TimelineSubmission,
)
from app.pipeline.models import InterestProfile, SourcePassage


class TimelinePlugin(GamePlugin):
    format_name = "timeline"
    prompt_version = prompt.PROMPT_VERSION
    spec_model = TimelineSpec
    fact_check_model = TimelineFactCheckResult
    blind_solve_model = TimelineBlindSolveResult
    submission_model = TimelineSubmission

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
        return validator.validate_timeline_spec(TimelineSpec.model_validate(spec), sources)

    def build_fact_check_prompts(
        self,
        spec: BaseModel,
        sources: list[SourcePassage],
    ) -> tuple[str, str]:
        return prompt.build_fact_check_prompts(TimelineSpec.model_validate(spec), sources)

    def evaluate_fact_check(self, result: BaseModel) -> ValidationOutcome:
        return validator.evaluate_fact_check(TimelineFactCheckResult.model_validate(result))

    def build_blind_solve_prompts(self, public_spec: dict[str, Any]) -> tuple[str, str]:
        return prompt.build_blind_solve_prompts(public_spec)

    def evaluate_blind_solve(
        self,
        spec: BaseModel,
        blind_result: BaseModel,
    ) -> ValidationOutcome:
        return validator.evaluate_blind_solve(
            TimelineSpec.model_validate(spec),
            TimelineBlindSolveResult.model_validate(blind_result),
        )

    def to_public_spec(self, spec: BaseModel) -> dict[str, Any]:
        return validator.to_public_spec(TimelineSpec.model_validate(spec))

    def score_submission(
        self,
        spec: BaseModel,
        submission: BaseModel,
    ) -> dict[str, Any]:
        return validator.score_submission(
            TimelineSpec.model_validate(spec),
            TimelineSubmission.model_validate(submission),
        )
