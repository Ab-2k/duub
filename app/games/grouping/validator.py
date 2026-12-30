"""Deterministic validator, public projection, incremental check, and scorer for Grouping."""

from __future__ import annotations

import hashlib
from typing import Any

from app.games.base import ValidationOutcome
from app.games.grouping.schema import (
    GroupingBlindSolveResult,
    GroupingFactCheckResult,
    GroupingSpec,
    GroupingSubmission,
)
from app.pipeline.models import SourcePassage

EXPECTED_GROUPS = 4
ITEMS_PER_GROUP = 4
MIN_EVIDENCE_CHARS = 10
MAX_ITEM_CHARS = 60


def _norm(value: str) -> str:
    return " ".join(value.strip().lower().split())


def validate_grouping_spec(
    spec: GroupingSpec,
    sources: list[SourcePassage],
) -> ValidationOutcome:
    """Enforce exact 4x4 grid, uniqueness, distinct difficulties, and source matching."""
    errors: list[str] = []

    if len(spec.groups) != EXPECTED_GROUPS:
        errors.append(f"Grouping puzzle must have exactly {EXPECTED_GROUPS} groups (got {len(spec.groups)}).")

    valid_sources = {_norm(s.title) for s in sources}
    seen_group_ids: set[str] = set()
    seen_group_names: set[str] = set()
    seen_items: dict[str, str] = {}
    seen_difficulties: set[int] = set()

    for group in spec.groups:
        gid = group.id.strip()
        if not gid or gid in seen_group_ids:
            errors.append(f"Invalid or duplicate group id: {gid!r}.")
        seen_group_ids.add(gid)

        gname = _norm(group.name)
        if gname in seen_group_names:
            errors.append(f"Duplicate group name: {group.name!r}.")
        seen_group_names.add(gname)

        seen_difficulties.add(group.difficulty)

        if len(group.items) != ITEMS_PER_GROUP:
            errors.append(
                f"Group {group.id!r} must have exactly {ITEMS_PER_GROUP} items (got {len(group.items)})."
            )

        for raw_item in group.items:
            item = raw_item.strip()
            if not item:
                errors.append(f"Group {group.id!r} contains an empty item.")
                continue
            if len(item) > MAX_ITEM_CHARS:
                errors.append(f"Item {item!r} in {group.id!r} exceeds {MAX_ITEM_CHARS} characters.")
            key = _norm(item)
            if key in seen_items:
                errors.append(
                    f"Duplicate item {item!r} found in both {seen_items[key]!r} and {group.id!r}."
                )
            else:
                seen_items[key] = group.id

        if valid_sources and _norm(group.source_title) not in valid_sources:
            errors.append(
                f"Group {group.id!r} cites unknown source_title {group.source_title!r}."
            )
        if len(group.evidence_quote.strip()) < MIN_EVIDENCE_CHARS:
            errors.append(f"Group {group.id!r} evidence_quote is too short.")

    if len(spec.groups) == EXPECTED_GROUPS and len(seen_items) != EXPECTED_GROUPS * ITEMS_PER_GROUP:
        errors.append(
            f"Grouping puzzle must have {EXPECTED_GROUPS * ITEMS_PER_GROUP} unique items (got {len(seen_items)})."
        )

    if len(spec.groups) == EXPECTED_GROUPS and seen_difficulties != {1, 2, 3, 4}:
        errors.append(
            f"Group difficulties must cover 1, 2, 3, and 4 once each (got {sorted(seen_difficulties)})."
        )

    return ValidationOutcome(passed=len(errors) == 0, errors=errors)


def evaluate_fact_check(result: GroupingFactCheckResult) -> ValidationOutcome:
    errors: list[str] = []
    for check in result.checks:
        if not check.supported_by_source:
            errors.append(f"Fact-check failed for {check.group_id}: unsupported ({check.reason}).")
        elif not check.all_items_fit:
            errors.append(f"Fact-check failed for {check.group_id}: item mismatch ({check.reason}).")
    if not result.overall_pass and not errors:
        errors.append("Fact-checker marked overall_pass=false.")
    return ValidationOutcome(passed=result.overall_pass and len(errors) == 0, errors=errors)


def evaluate_blind_solve(
    spec: GroupingSpec,
    blind_result: GroupingBlindSolveResult,
) -> ValidationOutcome:
    """Order-independent comparison of the 4 predicted 4-item sets."""
    expected_sets = {frozenset(_norm(item) for item in g.items) for g in spec.groups}
    predicted_sets = {frozenset(_norm(item) for item in grp) for grp in blind_result.predicted_groups}

    if len(blind_result.predicted_groups) != EXPECTED_GROUPS or any(
        len(grp) != ITEMS_PER_GROUP for grp in blind_result.predicted_groups
    ):
        return ValidationOutcome(
            passed=False,
            errors=[f"Blind solver must return 4 groups of 4 items (got {blind_result.predicted_groups})."],
        )

    if predicted_sets != expected_sets:
        return ValidationOutcome(
            passed=False,
            errors=[
                f"Blind solver grouping mismatch (likely ambiguous overlap). Notes: {blind_result.notes}"
            ],
        )
    return ValidationOutcome(passed=True)


def to_public_spec(spec: GroupingSpec) -> dict[str, Any]:
    """Flatten & deterministically scramble all 16 items with zero group hints."""
    all_items = [item for group in spec.groups for item in group.items]
    # Deterministic hash sort mixes groups cleanly while staying stable on refresh
    scrambled = sorted(
        all_items,
        key=lambda item: hashlib.sha256(f"{spec.title}:{_norm(item)}".encode("utf-8")).hexdigest(),
    )
    return {
        "title": spec.title,
        "prompt": spec.prompt,
        "items": scrambled,
        "max_mistakes": 4,
    }


def check_move(spec: GroupingSpec, payload: dict[str, Any]) -> dict[str, Any]:
    """Check one 4-item guess server-side without revealing remaining groups."""
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or len(raw_items) != ITEMS_PER_GROUP:
        raise ValueError("Please select exactly 4 items to check.")
    guess_set = {_norm(str(i)) for i in raw_items}
    if len(guess_set) != ITEMS_PER_GROUP:
        raise ValueError("Selected items must be 4 distinct items.")

    best_overlap = 0
    for group in spec.groups:
        target_set = {_norm(i) for i in group.items}
        overlap = len(guess_set & target_set)
        if overlap == ITEMS_PER_GROUP:
            return {
                "correct": True,
                "is_one_away": False,
                "group": group.model_dump(),
            }
        best_overlap = max(best_overlap, overlap)

    return {
        "correct": False,
        "is_one_away": best_overlap == 3,
    }


def score_submission(
    spec: GroupingSpec,
    submission: GroupingSubmission,
) -> dict[str, Any]:
    """Compute final score (groups solved out of 4) and return full reveal."""
    valid_ids = {g.id for g in spec.groups}
    solved = [gid for gid in dict.fromkeys(submission.solved_group_ids) if gid in valid_ids]
    score = len(solved)
    ordered_groups = sorted(spec.groups, key=lambda g: g.difficulty)

    return {
        "score": score,
        "max_score": EXPECTED_GROUPS,
        "mistakes": submission.mistakes,
        "is_perfect": score == EXPECTED_GROUPS and submission.mistakes == 0,
        "groups": [g.model_dump() for g in ordered_groups],
        "fun_fact": spec.fun_fact,
    }
