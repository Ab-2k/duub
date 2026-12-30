"""Step 4: Generate a JSON game spec via the active plug-in and LLM provider."""

from __future__ import annotations

from pydantic import BaseModel

from app.games.base import GamePlugin
from app.llm.base import LLMProvider
from app.pipeline.models import InterestProfile, SourcePassage, TokenUsage


def generate_game_spec(
    plugin: GamePlugin,
    profile: InterestProfile,
    sources: list[SourcePassage],
    *,
    llm: LLMProvider,
    model: str,
    usage: TokenUsage,
    feedback: list[str] | None = None,
    avoid_items: list[str] | None = None,
) -> BaseModel:
    """Call the LLM to emit a schema-constrained JSON game spec (never code)."""
    system_prompt, user_prompt = plugin.build_generation_prompts(
        profile,
        sources,
        feedback=feedback,
        avoid_items=avoid_items,
    )
    # Raise temperature slightly on replays/retries so generation explores fresh items
    temperature = 0.25
    if avoid_items:
        temperature = 0.55
    if feedback:
        temperature = max(temperature, 0.5)
    result = llm.generate_json(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        response_schema=plugin.spec_model,
        model=model,
        temperature=temperature,
    )
    usage.add(
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
        latency_ms=result.latency_ms,
    )
    return result.data
