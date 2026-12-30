"""Unit tests for the Timeline deterministic validator, projection, and scorer."""

from __future__ import annotations

import pytest

from app.games.timeline.schema import (
    ClaimCheck,
    TimelineBlindSolveResult,
    TimelineEvent,
    TimelineFactCheckResult,
    TimelineSpec,
    TimelineSubmission,
)
from app.games.timeline.validator import (
    evaluate_blind_solve,
    evaluate_fact_check,
    score_submission,
    to_public_spec,
    validate_timeline_spec,
)
from app.pipeline.models import SourcePassage


def make_sources() -> list[SourcePassage]:
    return [
        SourcePassage(
            title="Space Race",
            url="https://en.wikipedia.org/wiki/Space_Race",
            extract="Sputnik 1 launched in 1957. Yuri Gagarin orbited Earth in 1961. Apollo 11 landed on the Moon in 1969.",
        ),
        SourcePassage(
            title="Space Shuttle program",
            url="https://en.wikipedia.org/wiki/Space_Shuttle_program",
            extract="Columbia flew in 1981. Challenger disaster occurred in 1986. Program ended in 2011.",
        ),
    ]


def make_valid_spec() -> TimelineSpec:
    return TimelineSpec(
        title="Milestones of the Space Race",
        prompt="Put these space milestones in order from earliest to latest.",
        events=[
            TimelineEvent(
                id="e1",
                label="Sputnik 1 launches",
                description="First artificial satellite enters Earth orbit.",
                year=1957,
                date_display="1957",
                source_title="Space Race",
                evidence_quote="Sputnik 1 launched in 1957.",
            ),
            TimelineEvent(
                id="e2",
                label="Yuri Gagarin orbits Earth",
                description="First human reaches outer space aboard Vostok.",
                year=1961,
                date_display="1961",
                source_title="Space Race",
                evidence_quote="Yuri Gagarin orbited Earth in 1961.",
            ),
            TimelineEvent(
                id="e3",
                label="Apollo 11 Moon landing",
                description="First crewed mission touches down on the lunar surface.",
                year=1969,
                date_display="1969",
                source_title="Space Race",
                evidence_quote="Apollo 11 landed on the Moon in 1969.",
            ),
            TimelineEvent(
                id="e4",
                label="First Space Shuttle flight",
                description="Columbia completes the debut orbital flight of a reusable spacecraft.",
                year=1981,
                date_display="1981",
                source_title="Space Shuttle program",
                evidence_quote="Columbia flew in 1981.",
            ),
            TimelineEvent(
                id="e5",
                label="Space Shuttle program ends",
                description="Final shuttle landing closes three decades of orbital flights.",
                year=2011,
                date_display="2011",
                source_title="Space Shuttle program",
                evidence_quote="Program ended in 2011.",
            ),
        ],
        fun_fact="The Space Race spurred rapid advances in computing and telecommunications.",
    )


def test_valid_spec_passes() -> None:
    outcome = validate_timeline_spec(make_valid_spec(), make_sources())
    assert outcome.passed is True
    assert outcome.errors == []


def test_too_few_and_too_many_events_fail() -> None:
    spec_short = make_valid_spec()
    spec_short.events = spec_short.events[:4]
    outcome_short = validate_timeline_spec(spec_short, make_sources())
    assert outcome_short.passed is False
    assert any("between 5 and 8" in e for e in outcome_short.errors)

    spec_long = make_valid_spec()
    for i in range(4):
        spec_long.events.append(
            TimelineEvent(
                id=f"extra{i}",
                label=f"Extra milestone {i}",
                description="Another distinct event without a spoiled date.",
                year=2012 + i,
                date_display=str(2012 + i),
                source_title="Space Race",
                evidence_quote="Additional grounded event text.",
            )
        )
    outcome_long = validate_timeline_spec(spec_long, make_sources())
    assert outcome_long.passed is False
    assert any("between 5 and 8" in e for e in outcome_long.errors)


def test_duplicate_ids_labels_and_years_fail() -> None:
    spec = make_valid_spec()
    spec.events[1].id = "e1"
    spec.events[2].label = "  sputnik 1 launches "
    spec.events[3].year = 1957

    outcome = validate_timeline_spec(spec, make_sources())
    assert outcome.passed is False
    assert any("Duplicate event id" in e for e in outcome.errors)
    assert any("Duplicate event label" in e for e in outcome.errors)
    assert any("Duplicate year 1957" in e for e in outcome.errors)


def test_year_leak_in_label_or_description_fails() -> None:
    spec = make_valid_spec()
    spec.events[0].label = "Sputnik 1 launches in 1957"
    spec.events[1].description = "In 1961, the first human reached orbit."

    outcome = validate_timeline_spec(spec, make_sources())
    assert outcome.passed is False
    assert any("label leaks its year (1957)" in e for e in outcome.errors)
    assert any("description leaks its year (1961)" in e for e in outcome.errors)


def test_small_number_in_title_does_not_false_positive() -> None:
    """'Apollo 11' contains '11', which should NOT be flagged for year 1969 or small CE years."""
    spec = make_valid_spec()
    spec.events[2].label = "Apollo 11 Moon landing"
    outcome = validate_timeline_spec(spec, make_sources())
    assert outcome.passed is True


def test_unknown_source_and_era_mismatch_fail() -> None:
    spec = make_valid_spec()
    spec.events[0].source_title = "Made Up Blog"
    spec.events[1].year = -44
    spec.events[1].date_display = "44 CE"
    spec.events[2].evidence_quote = "tiny"

    outcome = validate_timeline_spec(spec, make_sources())
    assert outcome.passed is False
    assert any("unknown source_title" in e for e in outcome.errors)
    assert any("inconsistent year" in e for e in outcome.errors)
    assert any("too short" in e for e in outcome.errors)


def test_public_spec_strips_answers_and_chronological_order() -> None:
    spec = make_valid_spec()
    public = to_public_spec(spec)
    assert [e["id"] for e in public["events"]] != ["e1", "e2", "e3", "e4", "e5"]
    for event in public["events"]:
        assert "year" not in event
        assert "date_display" not in event
        assert "evidence_quote" not in event


def test_blind_solve_and_fact_check_evaluation() -> None:
    spec = make_valid_spec()
    good_blind = TimelineBlindSolveResult(ordered_event_ids=["e1", "e2", "e3", "e4", "e5"])
    assert evaluate_blind_solve(spec, good_blind).passed is True

    swapped_blind = TimelineBlindSolveResult(
        ordered_event_ids=["e1", "e3", "e2", "e4", "e5"],
        ambiguous_pairs=["e2 vs e3"],
    )
    bad_outcome = evaluate_blind_solve(spec, swapped_blind)
    assert bad_outcome.passed is False
    assert any("order mismatch" in e for e in bad_outcome.errors)
    assert any("ambiguous pairs" in e for e in bad_outcome.errors)

    bad_fc = TimelineFactCheckResult(
        checks=[
            ClaimCheck(event_id="e1", supported_by_source=True, year_matches_source=False, reason="Off by 1 year")
        ],
        overall_pass=False,
    )
    assert evaluate_fact_check(bad_fc).passed is False


def test_server_side_scoring_perfect_partial_and_invalid() -> None:
    spec = make_valid_spec()

    perfect = score_submission(spec, TimelineSubmission(ordered_event_ids=["e1", "e2", "e3", "e4", "e5"]))
    assert perfect["score"] == 5
    assert perfect["max_score"] == 5
    assert perfect["is_perfect"] is True
    assert perfect["pairwise_accuracy"] == 1.0
    assert len(perfect["correct_order"]) == 5

    partial = score_submission(spec, TimelineSubmission(ordered_event_ids=["e1", "e3", "e2", "e4", "e5"]))
    assert partial["score"] == 3
    assert partial["max_score"] == 5
    assert partial["is_perfect"] is False
    assert partial["pairwise_accuracy"] == 0.9

    with pytest.raises(ValueError):
        score_submission(spec, TimelineSubmission(ordered_event_ids=["e1", "e1", "e3", "e4", "e5"]))
