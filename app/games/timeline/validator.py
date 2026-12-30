"""Deterministic rule validator, public projection, and server-side scorer for Timeline."""

from __future__ import annotations

import re
from typing import Any

from app.games.base import ValidationOutcome
from app.games.timeline.schema import (
    TimelineBlindSolveResult,
    TimelineEvent,
    TimelineFactCheckResult,
    TimelineSpec,
    TimelineSubmission,
)
from app.pipeline.models import SourcePassage

MIN_EVENTS = 5
MAX_EVENTS = 8
MIN_EVIDENCE_CHARS = 10


def _contains_year_leak(text: str, year: int) -> bool:
    """Return True if `text` gives away the event's year."""
    abs_year = abs(year)
    if abs_year >= 100:
        # Match standalone 3- or 4-digit year (e.g. "1957", "476")
        pattern = rf"(?<!\d){abs_year}(?!\d)"
        return re.search(pattern, text) is not None

    # For small years (<100), require an era suffix (BCE/BC/CE/AD) to avoid false
    # positives like "Apollo 11" or "World War 2".
    if year < 0:
        pattern = rf"(?<!\d){abs_year}\s*(?:BCE|BC|B\.C\.E\.|B\.C\.)\b"
    else:
        pattern = rf"(?<!\d){abs_year}\s*(?:CE|AD|C\.E\.|A\.D\.)\b"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def _normalize(value: str) -> str:
    return " ".join(value.strip().lower().split())


def validate_timeline_spec(
    spec: TimelineSpec,
    sources: list[SourcePassage],
) -> ValidationOutcome:
    """Enforce deterministic Timeline game rules before spending verifier tokens."""
    errors: list[str] = []

    count = len(spec.events)
    if count < MIN_EVENTS or count > MAX_EVENTS:
        errors.append(
            f"Timeline must have between {MIN_EVENTS} and {MAX_EVENTS} events (got {count})."
        )

    valid_source_titles = {_normalize(src.title) for src in sources}
    seen_ids: set[str] = set()
    seen_labels: set[str] = set()
    seen_years: dict[int, str] = {}

    for event in spec.events:
        norm_id = event.id.strip()
        if not norm_id:
            errors.append("An event has an empty id.")
        elif norm_id in seen_ids:
            errors.append(f"Duplicate event id: {norm_id!r}.")
        seen_ids.add(norm_id)

        norm_label = _normalize(event.label)
        if norm_label in seen_labels:
            errors.append(f"Duplicate event label: {event.label!r}.")
        seen_labels.add(norm_label)

        if event.year == 0:
            errors.append(f"Event {event.id!r} uses invalid astronomical year 0.")
        elif event.year in seen_years:
            errors.append(
                f"Duplicate year {event.year} shared by {seen_years[event.year]!r} and {event.id!r}. All events must have unique years."
            )
        else:
            seen_years[event.year] = event.id

        if _contains_year_leak(event.label, event.year):
            errors.append(
                f"Event {event.id!r} label leaks its year ({event.year}): {event.label!r}."
            )
        if _contains_year_leak(event.description, event.year):
            errors.append(
                f"Event {event.id!r} description leaks its year ({event.year}): {event.description!r}."
            )

        if year_era_mismatch(event):
            errors.append(
                f"Event {event.id!r} has inconsistent year ({event.year}) and date_display ({event.date_display!r})."
            )

        if valid_source_titles and _normalize(event.source_title) not in valid_source_titles:
            errors.append(
                f"Event {event.id!r} cites unknown source_title {event.source_title!r}. "
                f"Must match one of: {[s.title for s in sources]}."
            )

        if len(event.evidence_quote.strip()) < MIN_EVIDENCE_CHARS:
            errors.append(
                f"Event {event.id!r} evidence_quote is too short to support verification."
            )

    return ValidationOutcome(passed=len(errors) == 0, errors=errors)


def year_era_mismatch(event: TimelineEvent) -> bool:
    """Catch obvious sign errors such as year=-44 with date_display='44 CE'."""
    display = event.date_display.upper()
    has_bce = bool(re.search(r"\b(BCE|BC|B\.C\.E\.|B\.C\.)\b", display))
    has_ce = bool(re.search(r"\b(CE|AD|C\.E\.|A\.D\.)\b", display)) and not has_bce
    if event.year < 0 and has_ce:
        return True
    if event.year > 0 and has_bce:
        return True
    return False


def evaluate_fact_check(result: TimelineFactCheckResult) -> ValidationOutcome:
    """Convert structured LLM fact-check verdict into ValidationOutcome."""
    errors: list[str] = []
    for check in result.checks:
        if not check.supported_by_source:
            errors.append(f"Fact-check failed for {check.event_id}: unsupported ({check.reason}).")
        elif not check.year_matches_source:
            errors.append(f"Fact-check failed for {check.event_id}: year mismatch ({check.reason}).")
    if not result.overall_pass and not errors:
        errors.append("Fact-checker marked overall_pass=false.")
    return ValidationOutcome(passed=result.overall_pass and len(errors) == 0, errors=errors)


def correct_order_ids(spec: TimelineSpec) -> list[str]:
    """Return event IDs sorted chronologically from earliest to latest."""
    return [e.id for e in sorted(spec.events, key=lambda e: e.year)]


def evaluate_blind_solve(
    spec: TimelineSpec,
    blind_result: TimelineBlindSolveResult,
) -> ValidationOutcome:
    """Check whether the blind solver reproduced the exact chronological order."""
    expected = correct_order_ids(spec)
    predicted = blind_result.ordered_event_ids
    errors: list[str] = []

    if set(predicted) != set(expected) or len(predicted) != len(expected):
        errors.append(
            f"Blind solver returned invalid event ID set: got {predicted}, expected permutation of {expected}."
        )
        return ValidationOutcome(passed=False, errors=errors)

    if predicted != expected:
        errors.append(
            f"Blind solver order mismatch (likely ambiguous or misleading clues): "
            f"predicted {predicted} vs expected {expected}. Notes: {blind_result.notes}"
        )

    if blind_result.ambiguous_pairs:
        errors.append(
            f"Blind solver flagged ambiguous pairs: {blind_result.ambiguous_pairs}."
        )

    return ValidationOutcome(passed=len(errors) == 0, errors=errors)


def to_public_spec(spec: TimelineSpec) -> dict[str, Any]:
    """Strip dates, evidence, and chronological order before sending to the browser.

    Sorting deterministically by event label hash or ID? Wait—LLMs often generate
    events in chronological order (`e1`, `e2`, ..., `e6`), so returning them in
    original order OR sorted by `e1..e6` would give away the answer! Sorting
    alphabetically by `label` removes order leaks AND stays stable on refresh.
    """
    shuffled_events = sorted(spec.events, key=lambda e: e.label.lower())
    return {
        "title": spec.title,
        "prompt": spec.prompt,
        "events": [
            {
                "id": e.id,
                "label": e.label,
                "description": e.description,
            }
            for e in shuffled_events
        ],
    }


def score_submission(
    spec: TimelineSpec,
    submission: TimelineSubmission,
) -> dict[str, Any]:
    """Score a player's submitted order server-side and return the full reveal."""
    expected_events = sorted(spec.events, key=lambda e: e.year)
    expected_ids = [e.id for e in expected_events]
    submitted_ids = submission.ordered_event_ids

    if len(submitted_ids) != len(expected_ids) or set(submitted_ids) != set(expected_ids):
        raise ValueError("Submission must contain each event ID exactly once.")

    # Exact slot matches (intuitive score displayed to players, e.g. 5 / 6)
    exact_matches = sum(1 for got, want in zip(submitted_ids, expected_ids) if got == want)
    total = len(expected_ids)

    # Pairwise ordering accuracy (extra diagnostic metric logged in details_json)
    pos = {event_id: idx for idx, event_id in enumerate(submitted_ids)}
    correct_pairs = 0
    total_pairs = 0
    for i in range(total):
        for j in range(i + 1, total):
            total_pairs += 1
            if pos[expected_ids[i]] < pos[expected_ids[j]]:
                correct_pairs += 1

    pairwise_accuracy = round(correct_pairs / total_pairs, 3) if total_pairs else 1.0

    event_map = {e.id: e for e in expected_events}
    per_slot = [
        {
            "position": idx + 1,
            "submitted_id": submitted_id,
            "correct_id": expected_ids[idx],
            "is_correct": submitted_id == expected_ids[idx],
            "submitted_label": event_map[submitted_id].label,
            "submitted_date_display": event_map[submitted_id].date_display,
        }
        for idx, submitted_id in enumerate(submitted_ids)
    ]

    return {
        "score": exact_matches,
        "max_score": total,
        "pairwise_accuracy": pairwise_accuracy,
        "is_perfect": exact_matches == total,
        "per_slot": per_slot,
        "correct_order": [
            {
                "id": e.id,
                "label": e.label,
                "description": e.description,
                "year": e.year,
                "date_display": e.date_display,
                "source_title": e.source_title,
                "evidence_quote": e.evidence_quote,
            }
            for e in expected_events
        ],
        "fun_fact": spec.fun_fact,
    }
