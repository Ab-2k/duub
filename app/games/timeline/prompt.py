"""Versioned prompts for the Timeline game plug-in."""

from __future__ import annotations

import json
from typing import Any

from app.games.timeline.schema import TimelineSpec
from app.pipeline.models import InterestProfile, SourcePassage

PROMPT_VERSION = "timeline-v1"


def _format_sources(sources: list[SourcePassage]) -> str:
    blocks = []
    for src in sources:
        blocks.append(f"### SOURCE: {src.title}\nURL: {src.url}\n{src.extract}")
    return "\n\n".join(blocks)


def build_generation_prompts(
    profile: InterestProfile,
    sources: list[SourcePassage],
    feedback: list[str] | None = None,
) -> tuple[str, str]:
    system_prompt = (
        "You are a careful educational game designer creating a chronological Timeline puzzle.\n"
        "You MUST rely ONLY on the provided Wikipedia source text—never invent events or dates.\n"
        "Rules:\n"
        "- Include 5 to 8 distinct events (aim for 6 when enough dated events exist).\n"
        "- Every event MUST have a UNIQUE integer `year` (negative for BCE, e.g. -44 for 44 BCE).\n"
        "- NEVER include the year or exact date inside `label` or `description`—that spoils the puzzle!\n"
        "- Avoid vague labels that could belong to multiple years.\n"
        "- Every `source_title` MUST exactly match one of the provided `### SOURCE:` titles.\n"
        "- Every `evidence_quote` MUST copy a short sentence/fragment from the source confirming the event and year.\n"
        "- Pick events a curious person can reasonably order chronologically (span meaningful milestones).\n"
        "- Return JSON only matching the requested schema. Never output code."
    )

    feedback_block = ""
    if feedback:
        bullets = "\n".join(f"- {item}" for item in feedback)
        feedback_block = (
            "\n\nPREVIOUS ATTEMPT FAILED VERIFICATION. Fix EVERY issue below:\n"
            f"{bullets}\n"
        )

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
    spec: TimelineSpec,
    sources: list[SourcePassage],
) -> tuple[str, str]:
    system_prompt = (
        "You are a strict fact-checker verifying a generated Timeline game against source text.\n"
        "Judge ONLY using the provided Wikipedia sources—do NOT use outside memory to forgive missing facts.\n"
        "For every event, check:\n"
        "1. `supported_by_source`: Is the event clearly supported by the source text?\n"
        "2. `year_matches_source`: Does the stated integer `year` match the source text exactly?\n"
        "   (Remember negative years represent BCE.)\n"
        "Set `overall_pass` to true ONLY if EVERY event has both fields true.\n"
        "Be concise and specific in `reason` when anything fails."
    )
    events_json = json.dumps(
        [e.model_dump() for e in spec.events],
        ensure_ascii=False,
        indent=2,
    )
    user_prompt = (
        f"GAME TITLE: {spec.title}\n\n"
        f"EVENTS TO VERIFY:\n{events_json}\n\n"
        f"SOURCE MATERIAL:\n{_format_sources(sources)}"
    )
    return system_prompt, user_prompt


def build_blind_solve_prompts(public_spec: dict[str, Any]) -> tuple[str, str]:
    system_prompt = (
        "You are a knowledgeable player trying to solve a Timeline puzzle WITHOUT the answers.\n"
        "Order the events from EARLIEST to LATEST using their `id` values.\n"
        "If any pair of events is genuinely ambiguous, impossible to distinguish without dates, "
        "or leaks its year directly in the text, note it in `ambiguous_pairs` and `notes`."
    )
    user_prompt = (
        f"PUZZLE:\n{json.dumps(public_spec, ensure_ascii=False, indent=2)}"
    )
    return system_prompt, user_prompt
