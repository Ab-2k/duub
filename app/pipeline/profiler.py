"""Step 1: Turn a raw visitor interest into a structured profile."""

from __future__ import annotations

from app.llm.base import LLMProvider
from app.pipeline.models import InterestProfile, TokenUsage


def profile_interest(
    interest: str,
    *,
    llm: LLMProvider,
    model: str,
    usage: TokenUsage,
) -> InterestProfile:
    """Ask the LLM to normalize the visitor's topic and suggest Wikipedia queries."""
    system_prompt = (
        "You turn a visitor's raw interest into a clean structured profile for an educational game.\n"
        "Guidelines:\n"
        "- `topic`: concise, canonical name of the subject.\n"
        "- `subtopics`: 3 to 5 concrete facets worth building a game around.\n"
        "- `difficulty`: pick 'easy', 'medium', or 'hard' for a curious general audience (default 'medium').\n"
        "- `search_queries`: 2 to 4 Wikipedia article titles/queries likely to contain rich factual text "
        "(prefer main historical/overview articles when relevant)."
    )
    user_prompt = f"Visitor interest: {interest.strip()}"
    result = llm.generate_json(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        response_schema=InterestProfile,
        model=model,
        temperature=0.2,
    )
    usage.add(
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
        latency_ms=result.latency_ms,
    )
    return result.data
