"""Deterministic validator, answer matcher, public projection, and scorer for Guess-from-Clues."""

from __future__ import annotations

import re
from typing import Any

from app.games.base import ValidationOutcome
from app.games.clues.schema import (
    CluesBlindSolveResult,
    CluesFactCheckResult,
    CluesSpec,
    CluesSubmission,
)
from app.pipeline.models import SourcePassage

MIN_CLUES = 4
MAX_CLUES = 5
MIN_EVIDENCE_CHARS = 10
POINTS_PER_CLUE = 100


def _norm_text(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", value.lower())
    cleaned = " ".join(cleaned.split())
    for prefix in ("the ", "a ", "an "):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix):]
    return cleaned.strip()


def _leaks_term(clue_text: str, term: str) -> bool:
    norm_term = _norm_text(term)
    if len(norm_term) < 3:
        return False
    pattern = rf"\b{re.escape(norm_term)}\b"
    return re.search(pattern, _norm_text(clue_text)) is not None


def _matches_answer(spec: CluesSpec, guess: str) -> bool:
    norm_guess = _norm_text(guess)
    if not norm_guess:
        return False
    accepted = {_norm_text(spec.answer), *(_norm_text(a) for a in spec.accepted_answers)}
    accepted.discard("")
    return norm_guess in accepted


def _is_trivial_topic_answer(answer: str, topic: str) -> bool:
    """Reject answers that simply repeat the visitor's own typed interest."""
    norm_ans = _norm_text(answer)
    norm_topic = _norm_text(topic)
    if not norm_ans or not norm_topic:
        return False
    if norm_ans == norm_topic:
        return True
    # Catch trivial wrappers like "FC Barcelona" vs "F.C. Barcelona club"
    ans_tokens = set(norm_ans.split())
    topic_tokens = set(norm_topic.split())
    if len(topic_tokens) >= 2 and topic_tokens.issubset(ans_tokens) and len(ans_tokens - topic_tokens) <= 1:
        return True
    return False


def validate_clues_spec(
    spec: CluesSpec,
    sources: list[SourcePassage],
    topic: str | None = None,
    avoid_items: list[str] | None = None,
) -> ValidationOutcome:
    """Validate clue count, ordering, no topic/answer leaks, uniqueness, and sources."""
    errors: list[str] = []

    if topic and _is_trivial_topic_answer(spec.answer, topic):
        errors.append(
            f"Answer {spec.answer!r} just repeats the visitor's own topic {topic!r}. "
            "Pick a specific person, place, invention, work, or sub-entity FROM the source material instead."
        )

    if avoid_items:
        norm_ans = _norm_text(spec.answer)
        for prev in avoid_items:
            if _norm_text(prev) and norm_ans == _norm_text(prev):
                errors.append(
                    f"Answer {spec.answer!r} was already used in a recent game for this topic. "
                    f"Pick a DIFFERENT answer (avoid: {avoid_items})."
                )
                break

    count = len(spec.clues)
    if count < MIN_CLUES or count > MAX_CLUES:
        errors.append(f"Clues puzzle must have between {MIN_CLUES} and {MAX_CLUES} clues (got {count}).")

    valid_sources = {" ".join(s.title.strip().lower().split()) for s in sources}
    if valid_sources and " ".join(spec.source_title.strip().lower().split()) not in valid_sources:
        errors.append(f"Puzzle source_title {spec.source_title!r} does not match retrieved sources.")

    expected_orders = list(range(1, count + 1))
    actual_orders = [c.order for c in spec.clues]
    if actual_orders != expected_orders:
        errors.append(f"Clue order numbers must be sequential {expected_orders} (got {actual_orders}).")

    forbidden_terms = [spec.answer, *[a for a in spec.accepted_answers if len(a.strip()) >= 4]]
    seen_texts: set[str] = set()

    for clue in spec.clues:
        norm_clue = _norm_text(clue.text)
        if norm_clue in seen_texts:
            errors.append(f"Duplicate clue text at order {clue.order}.")
        seen_texts.add(norm_clue)

        for term in forbidden_terms:
            if _leaks_term(clue.text, term):
                errors.append(f"Clue {clue.order} leaks the answer/alias {term!r}.")
                break

        if valid_sources and " ".join(clue.source_title.strip().lower().split()) not in valid_sources:
            errors.append(f"Clue {clue.order} cites unknown source_title {clue.source_title!r}.")
        if len(clue.evidence_quote.strip()) < MIN_EVIDENCE_CHARS:
            errors.append(f"Clue {clue.order} evidence_quote is too short.")

    return ValidationOutcome(passed=len(errors) == 0, errors=errors)


def evaluate_fact_check(result: CluesFactCheckResult) -> ValidationOutcome:
    errors: list[str] = []
    for check in result.checks:
        if not check.supported_by_source:
            errors.append(f"Fact-check failed for clue {check.order}: unsupported ({check.reason}).")
    if not result.overall_pass and not errors:
        errors.append("Fact-checker marked overall_pass=false.")
    return ValidationOutcome(passed=result.overall_pass and len(errors) == 0, errors=errors)


def evaluate_blind_solve(
    spec: CluesSpec,
    blind_result: CluesBlindSolveResult,
) -> ValidationOutcome:
    """Confirm the blind solver can identify the intended answer from the clues."""
    if _matches_answer(spec, blind_result.guessed_answer):
        return ValidationOutcome(passed=True)
    return ValidationOutcome(
        passed=False,
        errors=[
            f"Blind solver guessed {blind_result.guessed_answer!r} instead of {spec.answer!r}. "
            f"Notes: {blind_result.notes}"
        ],
    )


def to_public_spec(spec: CluesSpec) -> dict[str, Any]:
    """Strip answer, aliases, and evidence quotes before sending to the browser."""
    ordered = sorted(spec.clues, key=lambda c: c.order)
    return {
        "title": spec.title,
        "prompt": spec.prompt,
        "clues": [{"order": c.order, "text": c.text} for c in ordered],
        "max_score": len(ordered) * POINTS_PER_CLUE,
        "points_per_clue": POINTS_PER_CLUE,
    }


def check_move(spec: CluesSpec, payload: dict[str, Any]) -> dict[str, Any]:
    """Check one guess server-side without revealing the answer on a miss."""
    guess = str(payload.get("guess", "")).strip()
    if not guess:
        raise ValueError("Please enter a guess.")
    correct = _matches_answer(spec, guess)
    return {"correct": correct}


def score_submission(
    spec: CluesSpec,
    submission: CluesSubmission,
) -> dict[str, Any]:
    """Progressive scoring: fewer clues used means a higher score."""
    ordered = sorted(spec.clues, key=lambda c: c.order)
    total_clues = len(ordered)
    max_score = total_clues * POINTS_PER_CLUE
    clues_used = min(max(submission.clues_used, 1), total_clues)

    solved = (not submission.gave_up) and _matches_answer(spec, submission.guess)
    score = (total_clues - clues_used + 1) * POINTS_PER_CLUE if solved else 0

    return {
        "score": score,
        "max_score": max_score,
        "clues_used": clues_used,
        "solved": solved,
        "is_perfect": solved and clues_used == 1,
        "answer": spec.answer,
        "summary": spec.summary,
        "clues": [c.model_dump() for c in ordered],
        "fun_fact": spec.fun_fact,
    }
