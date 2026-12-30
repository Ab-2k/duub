"""Step 5: Verify generated game specs in three layers.

1. Deterministic code validator (fast, free, catches rule violations immediately).
2. Independent LLM fact-checker grounded strictly in retrieved Wikipedia text.
3. Independent LLM blind solver given ONLY the answer-stripped public spec.

Layers 2 and 3 are independent once Layer 1 passes, so they run concurrently
to cut verification latency roughly in half at zero extra token cost.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from pydantic import BaseModel

from app.games.base import GamePlugin
from app.llm.base import LLMProvider
from app.pipeline.models import InterestProfile, SourcePassage, TokenUsage


@dataclass
class VerificationReport:
    passed: bool
    stage_failed: str | None = None  # "rules" | "fact_check" | "blind_solve" | None
    errors: list[str] = field(default_factory=list)


def verify_game_spec(
    plugin: GamePlugin,
    spec: BaseModel,
    sources: list[SourcePassage],
    *,
    llm: LLMProvider,
    model: str,
    usage: TokenUsage,
    profile: InterestProfile | None = None,
    avoid_items: list[str] | None = None,
) -> VerificationReport:
    """Run deterministic checks, then concurrent LLM fact-check and blind solve."""
    # Layer 1: Deterministic game rules (0 tokens!)
    rule_outcome = plugin.validate(spec, sources, profile=profile, avoid_items=avoid_items)
    if not rule_outcome.passed:
        return VerificationReport(
            passed=False,
            stage_failed="rules",
            errors=rule_outcome.errors,
        )

    fc_sys, fc_user = plugin.build_fact_check_prompts(spec, sources)
    public_spec = plugin.to_public_spec(spec)
    bs_sys, bs_user = plugin.build_blind_solve_prompts(public_spec)

    # Layers 2 & 3 in parallel (note: usage is updated on the main thread after futures finish)
    with ThreadPoolExecutor(max_workers=2) as pool:
        fc_future = pool.submit(
            llm.generate_json,
            system_prompt=fc_sys,
            user_prompt=fc_user,
            response_schema=plugin.fact_check_model,
            model=model,
            temperature=0.0,
        )
        bs_future = pool.submit(
            llm.generate_json,
            system_prompt=bs_sys,
            user_prompt=bs_user,
            response_schema=plugin.blind_solve_model,
            model=model,
            temperature=0.0,
        )
        fc_result = fc_future.result()
        bs_result = bs_future.result()

    usage.add(
        tokens_in=fc_result.tokens_in,
        tokens_out=fc_result.tokens_out,
        latency_ms=fc_result.latency_ms,
    )
    usage.add(
        tokens_in=bs_result.tokens_in,
        tokens_out=bs_result.tokens_out,
        latency_ms=bs_result.latency_ms,
    )

    fc_outcome = plugin.evaluate_fact_check(fc_result.data)
    bs_outcome = plugin.evaluate_blind_solve(spec, bs_result.data)

    if not fc_outcome.passed and not bs_outcome.passed:
        return VerificationReport(
            passed=False,
            stage_failed="fact_check+blind_solve",
            errors=fc_outcome.errors + bs_outcome.errors,
        )
    if not fc_outcome.passed:
        return VerificationReport(
            passed=False,
            stage_failed="fact_check",
            errors=fc_outcome.errors,
        )
    if not bs_outcome.passed:
        return VerificationReport(
            passed=False,
            stage_failed="blind_solve",
            errors=bs_outcome.errors,
        )

    return VerificationReport(passed=True)
