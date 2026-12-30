"""Versioned prompts for the Guess-from-Clues plug-in."""

from __future__ import annotations

import json
from typing import Any

from app.games.clues.schema import CluesSpec
from app.pipeline.models import InterestProfile, SourcePassage

PROMPT_VERSION = "clues-v2"


def _format_sources(sources: list[SourcePassage]) -> str:
    return "\n\n".join(
        f"### SOURCE: {src.title}\nURL: {src.url}\n{src.extract}" for src in sources
    )


def build_generation_prompts(
    profile: InterestProfile,
    sources: list[SourcePassage],
    feedback: list[str] | None = None,
    avoid_items: list[str] | None = None,
) -> tuple[str, str]:
    system_prompt = (
        "You are a thoughtful game designer creating a progressive Guess-from-Clues puzzle.\n"
        "Use ONLY facts from the provided Wikipedia source text—never invent clues.\n"
        "Rules:\n"
        "- CRITICAL: The visitor ALREADY sees the topic they typed! NEVER pick the topic itself as `answer`—that makes the puzzle trivially spoiled!\n"
        "  Instead, pick ONE specific, recognizable **person, stadium/place, player, founder, invention, work, trophy, or event** mentioned inside the source text ABOUT the topic.\n"
        "  Example: if topic is 'FC Barcelona', pick a player, manager, or landmark like 'Camp Nou' or 'Johan Cruyff'—NEVER 'FC Barcelona'.\n"
        "  Example: if topic is 'Photosynthesis', pick a specific molecule/structure/scientist like 'Chlorophyll' or 'Chloroplast'—NEVER 'Photosynthesis'.\n"
        "- Write 5 progressive clues (order 1 to 5): Clue 1 is subtle/broad, Clue 5 is very specific.\n"
        "- NEVER mention the `answer` or any alias inside ANY clue!\n"
        "- Include helpful `accepted_answers` (e.g. common short name, surname, or acronym).\n"
        "- Every `source_title` MUST exactly match one of the provided `### SOURCE:` titles.\n"
        "- Every clue needs a short `evidence_quote` from the source confirming it.\n"
        "- Return JSON only matching the schema. Never output code."
    )
    avoid_block = ""
    if avoid_items:
        avoid_list = ", ".join(avoid_items)
        avoid_block = (
            f"\n\nREPLAY VARIETY RULE: The player already played clues about: {avoid_list}.\n"
            "You MUST pick a COMPLETELY DIFFERENT answer from the source material!\n"
        )

    feedback_block = ""
    if feedback:
        bullets = "\n".join(f"- {item}" for item in feedback)
        feedback_block = f"\n\nPREVIOUS ATTEMPT FAILED VERIFICATION. Fix EVERY issue:\n{bullets}\n"

    user_prompt = (
        f"Interest topic: {profile.topic}\n"
        f"Subtopics: {', '.join(profile.subtopics)}\n"
        f"Difficulty: {profile.difficulty}\n"
        f"{avoid_block}"
        f"{feedback_block}\n"
        "SOURCE MATERIAL:\n"
        f"{_format_sources(sources)}"
    )
    return system_prompt, user_prompt


def build_fact_check_prompts(
    spec: CluesSpec,
    sources: list[SourcePassage],
) -> tuple[str, str]:
    system_prompt = (
        "You are a strict fact-checker verifying a Guess-from-Clues puzzle against Wikipedia source text.\n"
        "For every clue, confirm that it is factually true of the stated `answer` according ONLY to the source.\n"
        "Set `overall_pass` to true ONLY if every clue is supported."
    )
    user_prompt = (
        f"TARGET ANSWER: {spec.answer}\n\n"
        f"CLUES TO VERIFY:\n{json.dumps([c.model_dump() for c in spec.clues], ensure_ascii=False, indent=2)}\n\n"
        f"SOURCE MATERIAL:\n{_format_sources(sources)}"
    )
    return system_prompt, user_prompt


def build_blind_solve_prompts(public_spec: dict[str, Any]) -> tuple[str, str]:
    system_prompt = (
        "You are a trivia solver given progressive clues WITHOUT the answer.\n"
        "Use all provided clues to return your best single guess in `guessed_answer`.\n"
        "If the clues are too vague to uniquely identify one subject, explain why in `notes`."
    )
    user_prompt = f"PUZZLE:\n{json.dumps(public_spec, ensure_ascii=False, indent=2)}"
    return system_prompt, user_prompt
