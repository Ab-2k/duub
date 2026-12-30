"""Versioned prompts for the Grouping puzzle plug-in."""

from __future__ import annotations

import json
from typing import Any

from app.games.grouping.schema import GroupingSpec
from app.pipeline.models import InterestProfile, SourcePassage

PROMPT_VERSION = "grouping-v1"


def _format_sources(sources: list[SourcePassage]) -> str:
    return "\n\n".join(
        f"### SOURCE: {src.title}\nURL: {src.url}\n{src.extract}" for src in sources
    )


def build_generation_prompts(
    profile: InterestProfile,
    sources: list[SourcePassage],
    feedback: list[str] | None = None,
) -> tuple[str, str]:
    system_prompt = (
        "You are a careful puzzle designer creating a Connections-style Grouping game.\n"
        "Use ONLY facts grounded in the provided Wikipedia source text—never invent items.\n"
        "Rules:\n"
        "- Create EXACTLY 4 distinct groups (`g1` to `g4`) with difficulties 1, 2, 3, and 4.\n"
        "- Each group MUST contain EXACTLY 4 concise items (16 UNIQUE items total).\n"
        "- Every item must belong unambiguously to ONLY its own group (no unfair overlaps).\n"
        "- Every `source_title` MUST exactly match one of the provided `### SOURCE:` titles.\n"
        "- Include a short `evidence_quote` from the source for each group.\n"
        "- Keep item labels short (1 to 4 words when possible) so they fit cleanly on phone tiles.\n"
        "- Return JSON only matching the schema. Never output code."
    )
    feedback_block = ""
    if feedback:
        bullets = "\n".join(f"- {item}" for item in feedback)
        feedback_block = f"\n\nPREVIOUS ATTEMPT FAILED VERIFICATION. Fix EVERY issue:\n{bullets}\n"

    user_prompt = (
        f"Interest topic: {profile.topic}\n"
        f"Subtopics: {', '.join(profile.subtopics)}\n"
        f"Difficulty: {profile.difficulty}\n"
        f"{feedback_block}\n"
        "SOURCE MATERIAL:\n"
        f"{_format_sources(sources)}"
    )
    return system_prompt, user_prompt


def build_fact_check_prompts(
    spec: GroupingSpec,
    sources: list[SourcePassage],
) -> tuple[str, str]:
    system_prompt = (
        "You are a strict fact-checker verifying a Grouping puzzle against Wikipedia source text.\n"
        "For each of the 4 groups, check:\n"
        "1. `supported_by_source`: Does the source text support this category?\n"
        "2. `all_items_fit`: Do all 4 items genuinely fit this category and NOT conflict with the source?\n"
        "Set `overall_pass` to true ONLY if every group passes both checks."
    )
    user_prompt = (
        f"GAME TITLE: {spec.title}\n\n"
        f"GROUPS TO VERIFY:\n{json.dumps([g.model_dump() for g in spec.groups], ensure_ascii=False, indent=2)}\n\n"
        f"SOURCE MATERIAL:\n{_format_sources(sources)}"
    )
    return system_prompt, user_prompt


def build_blind_solve_prompts(public_spec: dict[str, Any]) -> tuple[str, str]:
    system_prompt = (
        "You are a sharp player solving a Connections-style Grouping puzzle WITHOUT seeing the group names.\n"
        "Partition the 16 items into 4 groups of 4 items each, using the EXACT item strings provided.\n"
        "Note any unfair ambiguity in `notes`."
    )
    user_prompt = f"ITEMS TO GROUP:\n{json.dumps(public_spec['items'], ensure_ascii=False, indent=2)}"
    return system_prompt, user_prompt
