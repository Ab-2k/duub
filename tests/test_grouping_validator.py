"""Unit tests for the Grouping puzzle validator, blind-solve check, and server-side moves."""

from __future__ import annotations

import pytest

from app.games.grouping.schema import (
    GroupCategory,
    GroupingBlindSolveResult,
    GroupingSpec,
    GroupingSubmission,
)
from app.games.grouping.validator import (
    check_move,
    evaluate_blind_solve,
    score_submission,
    to_public_spec,
    validate_grouping_spec,
)
from app.pipeline.models import SourcePassage


def make_sources() -> list[SourcePassage]:
    return [
        SourcePassage(
            title="Solar System",
            url="https://en.wikipedia.org/wiki/Solar_System",
            extract="Mercury, Venus, Earth, Mars are rocky planets. Jupiter, Saturn, Uranus, Neptune are giant planets.",
        ),
        SourcePassage(
            title="Spaceflight",
            url="https://en.wikipedia.org/wiki/Spaceflight",
            extract="Vostok, Mercury, Gemini, Apollo were crewed programs. Hubble, James Webb, Chandra, Spitzer are space telescopes.",
        ),
    ]


def make_valid_grouping() -> GroupingSpec:
    return GroupingSpec(
        title="Space Connections",
        prompt="Sort these 16 space items into 4 hidden groups of 4.",
        groups=[
            GroupCategory(
                id="g1",
                name="Rocky planets",
                difficulty=1,
                items=["Mercury", "Venus", "Earth", "Mars"],
                explanation="Inner terrestrial planets of the Solar System.",
                source_title="Solar System",
                evidence_quote="Mercury, Venus, Earth, Mars are rocky planets.",
            ),
            GroupCategory(
                id="g2",
                name="Giant planets",
                difficulty=2,
                items=["Jupiter", "Saturn", "Uranus", "Neptune"],
                explanation="Outer giant planets of the Solar System.",
                source_title="Solar System",
                evidence_quote="Jupiter, Saturn, Uranus, Neptune are giant planets.",
            ),
            GroupCategory(
                id="g3",
                name="Space telescopes",
                difficulty=3,
                items=["Hubble", "James Webb", "Chandra", "Spitzer"],
                explanation="Major orbital observatories.",
                source_title="Spaceflight",
                evidence_quote="Hubble, James Webb, Chandra, Spitzer are space telescopes.",
            ),
            GroupCategory(
                id="g4",
                name="Crewed programs",
                difficulty=4,
                items=["Vostok", "Gemini", "Apollo", "Soyuz"],
                explanation="Historic human spaceflight programs.",
                source_title="Spaceflight",
                evidence_quote="Vostok, Gemini, Apollo were crewed programs.",
            ),
        ],
    )


def test_valid_grouping_passes() -> None:
    outcome = validate_grouping_spec(make_valid_grouping(), make_sources())
    assert outcome.passed is True


def test_duplicate_item_wrong_size_and_bad_difficulties_fail() -> None:
    spec = make_valid_grouping()
    spec.groups[3].items[0] = "  mercury "  # Duplicate across groups
    spec.groups[2].items = spec.groups[2].items[:3]  # Only 3 items
    spec.groups[1].difficulty = 1  # Duplicate difficulty

    outcome = validate_grouping_spec(spec, make_sources())
    assert outcome.passed is False
    assert any("Duplicate item" in e for e in outcome.errors)
    assert any("exactly 4 items" in e for e in outcome.errors)
    assert any("difficulties must cover" in e for e in outcome.errors)


def test_wrong_group_count_fails() -> None:
    spec = make_valid_grouping()
    spec.groups = spec.groups[:3]
    outcome = validate_grouping_spec(spec, make_sources())
    assert outcome.passed is False
    assert any("exactly 4 groups" in e for e in outcome.errors)


def test_public_spec_strips_group_names_and_mixes_items() -> None:
    spec = make_valid_grouping()
    public = to_public_spec(spec)
    assert len(public["items"]) == 16
    assert "groups" not in public
    assert public["items"][:4] != spec.groups[0].items


def test_blind_solve_order_independent() -> None:
    spec = make_valid_grouping()
    good = GroupingBlindSolveResult(
        predicted_groups=[
            ["Soyuz", "Apollo", "Gemini", "Vostok"],
            ["Mars", "Earth", "Venus", "Mercury"],
            ["Neptune", "Uranus", "Saturn", "Jupiter"],
            ["Spitzer", "Chandra", "James Webb", "Hubble"],
        ]
    )
    assert evaluate_blind_solve(spec, good).passed is True

    bad = GroupingBlindSolveResult(
        predicted_groups=[
            ["Mars", "Apollo", "Gemini", "Vostok"],
            ["Soyuz", "Earth", "Venus", "Mercury"],
            ["Neptune", "Uranus", "Saturn", "Jupiter"],
            ["Spitzer", "Chandra", "James Webb", "Hubble"],
        ]
    )
    assert evaluate_blind_solve(spec, bad).passed is False


def test_check_move_and_one_away_and_scoring() -> None:
    spec = make_valid_grouping()
    hit = check_move(spec, {"items": ["mars", "Earth", "venus", "mercury"]})
    assert hit["correct"] is True
    assert hit["group"]["id"] == "g1"

    one_away = check_move(spec, {"items": ["Mars", "Earth", "Venus", "Jupiter"]})
    assert one_away["correct"] is False
    assert one_away["is_one_away"] is True
    assert "group" not in one_away

    miss = check_move(spec, {"items": ["Mars", "Jupiter", "Hubble", "Apollo"]})
    assert miss["correct"] is False
    assert miss["is_one_away"] is False

    with pytest.raises(ValueError):
        check_move(spec, {"items": ["Mars", "Earth"]})

    scored = score_submission(spec, GroupingSubmission(solved_group_ids=["g1", "g2", "g1"], mistakes=1))
    assert scored["score"] == 2
    assert scored["max_score"] == 4
    assert len(scored["groups"]) == 4
